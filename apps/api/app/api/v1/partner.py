"""
API per le altre nostre applicazioni: quali social ha collegato una persona.

Si chiama da server a server con una chiave (``X-API-Key``), non e' un endpoint
aperto: l'elenco dei profili social di una persona a partire dalla sua email e'
un dato personale, e senza chiave chiunque potrebbe interrogarlo a tappeto. Per
lo stesso motivo non c'e' nessuna intestazione CORS: la chiave non deve mai
arrivare in un browser.

L'email viaggia nel corpo di un POST, cosi' non finisce nei log di accesso.

Nella configurazione ci sono solo le impronte SHA-256 delle chiavi
(``PARTNER_API_KEYS=nome:impronta,nome2:impronta2``), una per applicazione, cosi'
si puo' revocare una senza toccare le altre.
"""
import hashlib
import hmac
import logging
from datetime import datetime
from typing import Optional

import redis
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, model_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models.buffer import BufferConnection, BufferOrganization, SocialChannel
from app.models.user import User
from app.services import ip_throttle

logger = logging.getLogger("uvicorn.error.partner_api")

router = APIRouter()

REQUESTS_PER_MINUTE = 120
BAD_KEYS_PER_IP = 20


class SocialAccountsRequest(BaseModel):
    email: Optional[EmailStr] = None
    mamify_id: Optional[str] = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def _one_identifier(self):
        if not self.email and not self.mamify_id:
            raise ValueError("Indica email o mamify_id.")
        return self


class SocialAccount(BaseModel):
    id: str
    platform: str
    name: str
    username: Optional[str]
    avatar_url: Optional[str]
    profile_url: Optional[str]
    connected_at: datetime


class SocialAccountsResponse(BaseModel):
    found: bool
    mamify_linked: bool
    total: int
    accounts: list[SocialAccount]


def get_redis():
    return ip_throttle.redis_client()


def _partner_for(key: str) -> Optional[str]:
    digest = hashlib.sha256(key.encode()).hexdigest()
    match = None
    for entry in settings.PARTNER_API_KEYS.split(","):
        name, _, expected = entry.strip().partition(":")
        if name and len(expected) == 64 and hmac.compare_digest(digest, expected.lower()):
            match = name
    return match


def require_partner(
    request: Request, x_api_key: Optional[str] = Header(default=None), r=Depends(get_redis)
) -> str:
    partner = _partner_for(x_api_key) if x_api_key else None
    try:
        if partner is None:
            allowed = ip_throttle.allow(
                r, "partner-bad-key", ip_throttle.client_ip(request),
                limit=BAD_KEYS_PER_IP, window_seconds=300,
            )
        else:
            allowed = ip_throttle.allow(
                r, "partner", partner, limit=REQUESTS_PER_MINUTE, window_seconds=60
            )
    except redis.RedisError as exc:
        logger.error("API partner: Redis %s", exc.__class__.__name__)
        raise HTTPException(status_code=503, detail="Servizio momentaneamente non disponibile.") from None
    if not allowed:
        raise HTTPException(
            status_code=429, detail="Troppe richieste. Riprova fra poco.", headers={"Retry-After": "60"}
        )
    if partner is None:
        raise HTTPException(status_code=401, detail="Chiave API mancante o non valida.")
    return partner


def _find_user(db: Session, payload: SocialAccountsRequest) -> Optional[User]:
    active = db.query(User).filter(User.deleted_at.is_(None), User.status != "suspended")
    if payload.mamify_id:
        user = active.filter(User.mamify_id == payload.mamify_id.strip()).first()
        if user:
            return user
    if payload.email:
        # Solo indirizzi confermati: chiunque puo' essersi registrato scrivendo
        # l'email di un altro, e i suoi social comparirebbero sotto quel nome.
        user = active.filter(
            func.lower(User.email) == payload.email.lower(), User.email_verified_at.is_not(None)
        ).first()
        # Stessa email ma profilo Mamify diverso da quello chiesto: e' un'altra persona.
        if user and payload.mamify_id and user.mamify_id not in (None, payload.mamify_id.strip()):
            return None
        return user
    return None


@router.post("/social-accounts", response_model=SocialAccountsResponse)
def social_accounts(
    payload: SocialAccountsRequest,
    response: Response,
    db: Session = Depends(get_db),
    partner: str = Depends(require_partner),
):
    """I social attualmente collegati dalla persona. Persona sconosciuta = ``found: false``."""
    response.headers["Cache-Control"] = "no-store"
    user = _find_user(db, payload)
    channels = []
    if user:
        channels = (
            db.query(SocialChannel)
            .join(BufferOrganization, SocialChannel.buffer_organization_id == BufferOrganization.id)
            .join(BufferConnection, BufferOrganization.buffer_connection_id == BufferConnection.id)
            .filter(
                BufferConnection.user_id == user.id,
                BufferConnection.status == "connected",
                # Un canale scollegato o doppione e' is_active=False (tasks/sync.py).
                SocialChannel.is_active.is_(True),
                SocialChannel.deleted_at.is_(None),
            )
            .order_by(SocialChannel.platform, SocialChannel.name)
            .all()
        )
    logger.info("API partner %s: trovato=%s canali=%s", partner, user is not None, len(channels))
    return SocialAccountsResponse(
        found=user is not None,
        mamify_linked=bool(user and user.mamify_id),
        total=len(channels),
        accounts=[
            SocialAccount(
                id=str(c.id),
                platform=c.platform,
                name=c.name,
                username=c.username,
                avatar_url=c.avatar_url,
                profile_url=c.external_link,
                connected_at=c.created_at,
            )
            for c in channels
        ],
    )
