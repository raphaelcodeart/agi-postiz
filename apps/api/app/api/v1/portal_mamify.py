"""
Le due rotte di "Accedi con Mamify", chiamate dal BFF del portale.

Il flusso sta in services/mamify_sso.py. Qui ci sono solo HTTP, limite di
frequenza e sessione. Tutto viaggia nel corpo di un POST e mai nell'URL: cosi' il
codice di autorizzazione non entra nei log di accesso.
"""
import redis
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import TOKEN_TYPE_PORTAL_USER, SecurityService
from app.db.session import get_db
from app.services import ip_throttle, mamify_sso, portal_emails

router = APIRouter()

CALLBACKS_PER_IP = 20
# Piu' largo: aprire la pagina di Mamify non costa niente a nessuno, e dietro un
# operatore mobile molte persone condividono lo stesso indirizzo.
STARTS_PER_IP = 60
WINDOW_SECONDS = 5 * 60


class StartRequest(BaseModel):
    next: str | None = Field(default=None, max_length=2000)


class StartResponse(BaseModel):
    attempt_id: str
    authorize_url: str


class CompleteRequest(BaseModel):
    attempt_id: str | None = Field(default=None, max_length=200)
    code: str | None = Field(default=None, max_length=4000)
    state: str | None = Field(default=None, max_length=500)
    error: str | None = Field(default=None, max_length=500)


class CompleteResponse(BaseModel):
    access_token: str
    next: str


def get_redis():
    return ip_throttle.redis_client()


def _failure(code: str) -> HTTPException:
    status_code = {mamify_sso.THROTTLED: 429, mamify_sso.UNAVAILABLE: 502}.get(code, 400)
    return HTTPException(status_code=status_code, detail=code)


def _throttle(r, request: Request, bucket: str, limit: int) -> None:
    if not ip_throttle.allow(
        r, bucket, ip_throttle.client_ip(request), limit=limit, window_seconds=WINDOW_SECONDS
    ):
        raise _failure(mamify_sso.THROTTLED)


@router.post("/start", response_model=StartResponse)
def start(payload: StartRequest, request: Request, r=Depends(get_redis)):
    try:
        _throttle(r, request, "mamify-start", STARTS_PER_IP)
        attempt_id, url = mamify_sso.start_attempt(r, payload.next)
    except redis.RedisError as exc:
        mamify_sso.logger.error("Mamify start: Redis %s", exc.__class__.__name__)
        raise _failure(mamify_sso.UNAVAILABLE) from None
    return StartResponse(attempt_id=attempt_id, authorize_url=url)


@router.post("/complete", response_model=CompleteResponse)
def complete(
    payload: CompleteRequest, request: Request, db: Session = Depends(get_db), r=Depends(get_redis)
):
    try:
        _throttle(r, request, "mamify-callback", CALLBACKS_PER_IP)
        verifier, destination = mamify_sso.consume_attempt(
            r,
            attempt_id=payload.attempt_id,
            code=payload.code,
            state=payload.state,
            error=payload.error,
        )
        profile = mamify_sso.fetch_profile(payload.code or "", verifier)
        user, created = mamify_sso.sign_in(db, profile)
    except mamify_sso.MamifyLoginError as exc:
        raise _failure(exc.code) from None
    except redis.RedisError as exc:
        mamify_sso.logger.error("Mamify callback: Redis %s", exc.__class__.__name__)
        raise _failure(mamify_sso.UNAVAILABLE) from None

    # Di solito l'indirizzo lo conferma Mamify. Se no, resta la conferma via email
    # che il portale gia' chiede: il messaggio parte subito, come alla registrazione.
    if created and user.email_verified_at is None:
        portal_emails.send_welcome_verification(db, user)

    return CompleteResponse(
        access_token=SecurityService.create_access_token(
            subject=user.id, token_type=TOKEN_TYPE_PORTAL_USER
        ),
        next=destination,
    )
