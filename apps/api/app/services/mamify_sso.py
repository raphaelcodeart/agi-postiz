"""
"Accedi con Mamify": OAuth 2.0 Authorization Code con PKCE (S256).

Qui c'e' tutto tranne i cookie, che sono del BFF (apps/dashboard/app/accedi-mamify
e app/auth/mamify/callback). Il browser riceve solo un identificativo opaco del
tentativo: ``state`` e ``code_verifier`` restano in Redis e vengono consumati con
GETDEL, quindi un tentativo vale una volta sola anche se il callback arriva due
volte insieme.

Non esiste un client_secret: la prova che siamo noi ad aver iniziato il flusso e'
il ``code_verifier``.

Nei log finiscono solo il passaggio fallito, il codice HTTP e i NOMI dei campi
ricevuti. Mai code, verifier, token o dati della persona (AGENTS.md regola 10).
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional, Tuple
from urllib.parse import urlencode

import httpx
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.administrator import Administrator
from app.models.user import User
from app.services import user_activation

# Figlio del logger di uvicorn: e' l'unico che in produzione ha un handler a
# livello INFO, e l'esito degli accessi deve potersi leggere con `docker logs`.
logger = logging.getLogger("uvicorn.error.mamify_sso")

ATTEMPT_MAX_AGE_SECONDS = 15 * 60
# Un po' piu' lunga della validita': un ritorno tardivo deve essere riconosciuto
# come scaduto dal controllo esplicito, non dipendere dalla pulizia di Redis.
ATTEMPT_TTL_SECONDS = 20 * 60
HTTP_TIMEOUT_SECONDS = 10
DEFAULT_DESTINATION = "/portal"

# Codici di errore. Viaggiano nell'URL di ritorno alla pagina di accesso, che li
# traduce in un messaggio (lib/portal/mamify-errors.ts): nell'URL va il codice e
# mai il testo, altrimenti chiunque potrebbe farci dire qualsiasi cosa.
CANCELLED = "annullato"
EXPIRED = "scaduto"
THROTTLED = "troppi_tentativi"
UNAVAILABLE = "non_disponibile"
EMAIL_UNVERIFIED = "email_non_confermata"
STAFF_EMAIL = "account_staff"
ALREADY_LINKED = "gia_collegato"
INCOMPLETE = "dati_mancanti"
DISABLED = "disattivato"

_email = TypeAdapter(EmailStr)


class MamifyLoginError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class MamifyProfile:
    sub: str
    email: Optional[str]
    email_verified: bool
    given_name: str
    family_name: str
    phone: Optional[str]
    invite_code: Optional[str]


# --------------------------------------------------------------------------
# Passo 1: inizio
# --------------------------------------------------------------------------

def safe_destination(raw: Optional[str]) -> str:
    """Solo un percorso interno del portale; qualsiasi altra cosa diventa /portal."""
    if not raw or len(raw) > 500:
        return DEFAULT_DESTINATION
    # La barra rovesciata vale come barra per i browser, i caratteri di controllo
    # vengono ignorati: entrambi servono a travestire "//altrosito".
    if "\\" in raw or any(ord(c) < 33 or ord(c) == 127 for c in raw):
        return DEFAULT_DESTINATION
    if not re.match(r"^/portal(?:[/?#]|$)", raw) or "//" in raw.split("?", 1)[0]:
        return DEFAULT_DESTINATION
    return raw


def _attempt_key(attempt_id: str) -> str:
    return f"mamify:attempt:{hashlib.sha256(attempt_id.encode()).hexdigest()}"


def start_attempt(r, destination: Optional[str]) -> Tuple[str, str]:
    """Apre un tentativo. Restituisce (id per il cookie, URL di autorizzazione)."""
    attempt_id = secrets.token_urlsafe(32)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)  # 86 caratteri URL-safe
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    r.set(
        _attempt_key(attempt_id),
        json.dumps(
            {
                "state": state,
                "verifier": verifier,
                "started_at": time.time(),
                "next": safe_destination(destination),
            }
        ),
        ex=ATTEMPT_TTL_SECONDS,
    )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": settings.mamify_client_id,
            "redirect_uri": settings.mamify_redirect_uri,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "app": settings.MAMIFY_APP_NAME,
        }
    )
    return attempt_id, f"{settings.MAMIFY_AUTHORIZE_URL}?{query}"


# --------------------------------------------------------------------------
# Passo 2: ritorno
# --------------------------------------------------------------------------

def consume_attempt(
    r,
    *,
    attempt_id: Optional[str],
    code: Optional[str],
    state: Optional[str],
    error: Optional[str],
) -> Tuple[str, str]:
    """
    Brucia il tentativo e ne verifica il ritorno. Restituisce (verifier, next).

    Il tentativo si cancella prima di qualsiasi controllo, anche quando poi il
    ritorno viene rifiutato: un tentativo fallito non si puo' ritentare.
    """
    raw = r.getdel(_attempt_key(attempt_id)) if attempt_id else None

    if error:
        # Arriva dall'URL, quindi da chiunque: nei log solo se ha la forma di un
        # codice OAuth.
        shown = error if re.fullmatch(r"[a-z_]{1,40}", error) else "altro"
        logger.warning("Mamify authorize: errore %s", shown)
        raise MamifyLoginError(CANCELLED if error == "access_denied" else UNAVAILABLE)

    if not raw or not code or not state:
        logger.warning("Mamify callback: tentativo assente o parametri mancanti")
        raise MamifyLoginError(EXPIRED)

    attempt = json.loads(raw)
    if not hmac.compare_digest(attempt["state"].encode(), state.encode()):
        logger.warning("Mamify callback: state non corrispondente")
        raise MamifyLoginError(EXPIRED)
    if time.time() - attempt["started_at"] > ATTEMPT_MAX_AGE_SECONDS:
        logger.warning("Mamify callback: tentativo scaduto")
        raise MamifyLoginError(EXPIRED)
    return attempt["verifier"], attempt["next"]


# --------------------------------------------------------------------------
# Passi 3 e 4: token e dati della persona
# --------------------------------------------------------------------------

def _json_object(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def fetch_profile(code: str, verifier: str) -> MamifyProfile:
    """Scambia il codice e legge il profilo. Il token non esce da qui."""
    fields = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.mamify_redirect_uri,
        "client_id": settings.mamify_client_id,
        "code_verifier": verifier,
    }
    json_only = {"Accept": "application/json"}

    step = "token"
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False) as http:
            response = http.post(settings.MAMIFY_TOKEN_URL, data=fields, headers=json_only)
            if response.status_code in (400, 415, 422) and "invalid_grant" not in response.text:
                logger.warning("Mamify token: HTTP %s, riprovo in JSON", response.status_code)
                response = http.post(settings.MAMIFY_TOKEN_URL, json=fields, headers=json_only)

            access_token = _json_object(response).get("access_token")
            if response.status_code != 200 or not isinstance(access_token, str) or not access_token:
                expired = "invalid_grant" in response.text
                logger.warning(
                    "Mamify token: HTTP %s%s", response.status_code, " invalid_grant" if expired else ""
                )
                raise MamifyLoginError(EXPIRED if expired else UNAVAILABLE)

            step = "userinfo"
            response = http.get(
                settings.MAMIFY_USERINFO_URL,
                headers={**json_only, "Authorization": f"Bearer {access_token}"},
            )
            claims = _json_object(response)
            if response.status_code != 200 or not claims:
                logger.warning("Mamify userinfo: HTTP %s", response.status_code)
                raise MamifyLoginError(UNAVAILABLE)
    except httpx.HTTPError as exc:
        # Solo il tipo: il testo dell'eccezione puo' contenere la richiesta.
        logger.warning("Mamify %s: %s", step, exc.__class__.__name__)
        raise MamifyLoginError(UNAVAILABLE) from None

    logger.info("Mamify userinfo: HTTP 200, campi %s", sorted(str(k)[:40] for k in claims))
    return parse_profile(claims)


def _text(value: Any, limit: int) -> str:
    if value is None or isinstance(value, (bool, dict, list)):
        return ""
    return str(value).strip()[:limit]


def parse_profile(claims: dict) -> MamifyProfile:
    # Niente troncamento su sub: due identificativi lunghi diventerebbero uguali.
    sub = _text(claims.get("sub"), 10_000)
    if not sub or len(sub) > 255:
        logger.warning("Mamify userinfo: sub mancante o non valido")
        raise MamifyLoginError(UNAVAILABLE)

    email: Optional[str] = None
    try:
        email = str(_email.validate_python(_text(claims.get("email"), 255))).lower()
    except ValidationError:
        pass

    verified = claims.get("email_verified")
    return MamifyProfile(
        sub=sub,
        email=email,
        email_verified=verified is True or (not isinstance(verified, bool) and verified in ("true", 1, "1")),
        given_name=_text(claims.get("given_name"), 120),
        family_name=_text(claims.get("family_name"), 120),
        phone=_text(claims.get("phone_number"), 40) or None,
        invite_code=_text(claims.get("invite_code"), 100) or None,
    )


# --------------------------------------------------------------------------
# Passo 5: trovare o creare l'utente
# --------------------------------------------------------------------------

def _apply_profile(user: User, profile: MamifyProfile) -> None:
    """Aggiorna cio' che Mamify sa meglio di noi, senza toccare nome ed email."""
    if profile.invite_code:
        user.mamify_invite_code = profile.invite_code
    if profile.phone and not user.phone:
        user.phone = profile.phone
    same_email = profile.email is not None and profile.email == user.email.lower()
    user.mamify_email_verified = profile.email_verified
    # Vale come conferma solo per l'indirizzo che abbiamo in archivio: se su
    # Mamify nel frattempo e' cambiato, la loro conferma riguarda un altro.
    if profile.email_verified and same_email and user.email_verified_at is None:
        user.email_verified_at = datetime.now(timezone.utc)


def _ensure_enabled(user: User) -> None:
    if user.deleted_at is not None or user.status == "suspended":
        logger.warning("Mamify: accesso rifiutato, account disattivato")
        raise MamifyLoginError(DISABLED)


def _resolve(db: Session, profile: MamifyProfile) -> Tuple[User, str]:
    user = db.query(User).filter(User.mamify_id == profile.sub).first()
    if user:
        _ensure_enabled(user)
        _apply_profile(user, profile)
        return user, "ritorno"

    if not profile.email:
        logger.warning("Mamify: profilo senza email valida")
        raise MamifyLoginError(INCOMPLETE)

    if db.query(Administrator.id).filter(func.lower(Administrator.email) == profile.email).first():
        logger.warning("Mamify: rifiutata l'email di un amministratore")
        raise MamifyLoginError(STAFF_EMAIL)

    # FOR UPDATE: due accessi simultanei collegano lo stesso account uno alla
    # volta. populate_existing perche', dopo l'attesa del lock, servono i valori
    # scritti dall'altro e non quelli gia' in sessione.
    user = (
        db.query(User)
        .filter(func.lower(User.email) == profile.email)
        .order_by(User.deleted_at.is_not(None), User.created_at)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if user:
        if user.mamify_id is not None and user.mamify_id != profile.sub:
            logger.warning("Mamify: account gia' collegato a un altro profilo")
            raise MamifyLoginError(ALREADY_LINKED)
        if not profile.email_verified:
            logger.warning("Mamify: collegamento rifiutato, email non confermata")
            raise MamifyLoginError(EMAIL_UNVERIFIED)
        _ensure_enabled(user)
        if user.email_verified_at is None:
            # Nessuno ha mai dimostrato che quell'indirizzo fosse suo: la
            # password puo' averla scelta un estraneo, registrandosi con l'email
            # di un altro in attesa che il vero titolare arrivasse. Si spegne.
            user.password_hash = None
        user.mamify_id = profile.sub
        _apply_profile(user, profile)
        db.flush()
        return user, "collegato"

    if not profile.given_name or not profile.family_name:
        logger.warning("Mamify: profilo senza nome o cognome")
        raise MamifyLoginError(INCOMPLETE)

    user = User(
        name=f"{profile.given_name} {profile.family_name}",
        email=profile.email,
        status=user_activation.status_for_new_registration(db),
        self_registered_at=datetime.now(timezone.utc),
        mamify_id=profile.sub,
    )
    _apply_profile(user, profile)
    db.add(user)
    db.flush()
    return user, "creato"


def sign_in(db: Session, profile: MamifyProfile) -> Tuple[User, bool]:
    """
    Restituisce (utente, appena creato), gia' salvato.

    Se due accessi simultanei creano lo stesso utente, il vincolo di unicita' ne
    ferma uno: il savepoint annulla solo quel tentativo e il secondo giro trova
    la riga scritta dall'altro.
    """
    for last_try in (False, True):
        try:
            with db.begin_nested():
                user, outcome = _resolve(db, profile)
                user.last_login_at = datetime.now(timezone.utc)
                db.flush()
            break
        except IntegrityError:
            if last_try:
                logger.warning("Mamify: conflitto di unicita' non risolto")
                raise MamifyLoginError(UNAVAILABLE) from None
    db.commit()
    logger.info("Mamify: accesso riuscito (%s), utente %s", outcome, user.id)
    return user, outcome == "creato"
