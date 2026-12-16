"""
"Accedi con Mamify" con Mamify simulato: il flusso intero passa dall'HTTP nostro,
solo le due chiamate verso Mamify sono finte.
"""
import base64
import hashlib
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.api.v1 import portal_mamify
from app.core.config import settings
from app.core.security import SecurityService
from app.models.administrator import Administrator
from app.models.user import User
from app.services import mamify_sso

BASE = "/api/v1/portal/auth/mamify"
REAL_CLIENT = httpx.Client


class FakeMamify:
    def __init__(self):
        self.claims = {
            "sub": "100234",
            "email": f"anna-{uuid.uuid4().hex[:8]}@example.com",
            "email_verified": True,
            "given_name": "Anna",
            "family_name": "Verdi",
            "name": "Anna Verdi",
            "phone_number": "+393331234567",
            "country": "IT",
            "invite_code": "ANNA10",
        }
        self.token_replies = []
        self.userinfo_status = 200
        self.requests = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if str(request.url) == settings.MAMIFY_TOKEN_URL:
            if self.token_replies:
                return self.token_replies.pop(0)
            return httpx.Response(200, json={"access_token": "tok-segreto", "token_type": "Bearer"})
        assert str(request.url) == settings.MAMIFY_USERINFO_URL
        assert request.headers["authorization"] == "Bearer tok-segreto"
        return httpx.Response(self.userinfo_status, json=self.claims)


@pytest.fixture()
def mamify(client, fake_redis, monkeypatch):
    from app.main import app

    fake = FakeMamify()
    monkeypatch.setattr(settings, "PORTAL_PUBLIC_BASE_URL", "https://portale.test")
    monkeypatch.setattr(settings, "MAMIFY_CLIENT_ID", "")
    monkeypatch.setattr(settings, "CLIENT_PASSWORD_LOGIN", False)
    monkeypatch.setattr(portal_mamify.portal_emails, "send_welcome_verification", lambda *a: True)
    monkeypatch.setattr(
        mamify_sso.httpx,
        "Client",
        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(fake.handle), **kw),
    )
    app.dependency_overrides[portal_mamify.get_redis] = lambda: fake_redis
    yield fake
    app.dependency_overrides.pop(portal_mamify.get_redis, None)


def _start(client, destination=None):
    body = client.post(f"{BASE}/start", json={"next": destination}).json()
    query = {k: v[0] for k, v in parse_qs(urlsplit(body["authorize_url"]).query).items()}
    return body["attempt_id"], query


def _login(client, destination=None):
    attempt_id, query = _start(client, destination)
    return client.post(
        f"{BASE}/complete",
        json={"attempt_id": attempt_id, "code": "codice-segreto", "state": query["state"]},
    )


def _user(db, email, **extra):
    values = {
        "name": "Anna V.",
        "status": "active",
        "password_hash": "x",
        "email_verified_at": datetime.now(timezone.utc),
        **extra,
    }
    user = User(email=email, **values)
    db.add(user)
    db.commit()
    return user


def test_the_authorize_request_and_the_exchange_carry_the_same_identity(client, mamify):
    attempt_id, query = _start(client)
    assert query["response_type"] == "code"
    assert query["client_id"] == "https://portale.test/"
    assert query["redirect_uri"] == "https://portale.test/auth/mamify/callback"
    assert query["code_challenge_method"] == "S256"
    assert query["app"] == "agipost"
    assert len(query["state"]) >= 32

    client.post(
        f"{BASE}/complete", json={"attempt_id": attempt_id, "code": "c", "state": query["state"]}
    )
    form = {k: v[0] for k, v in parse_qs(mamify.requests[0].content.decode()).items()}
    assert form["client_id"] == query["client_id"]
    assert form["redirect_uri"] == query["redirect_uri"]
    assert form["grant_type"] == "authorization_code"
    assert 43 <= len(form["code_verifier"]) <= 128
    digest = hashlib.sha256(form["code_verifier"].encode()).digest()
    assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == query["code_challenge"]


def test_a_new_person_gets_an_account_and_accepts_privacy_inside_the_portal(client, db, mamify):
    response = _login(client, "/portal/channels")
    assert response.status_code == 200, response.text
    assert response.json()["next"] == "/portal/channels"

    user = db.query(User).filter(User.mamify_id == "100234").one()
    assert (user.name, user.email) == ("Anna Verdi", mamify.claims["email"])
    assert (user.phone, user.mamify_invite_code) == ("+393331234567", "ANNA10")
    assert user.password_hash is None
    assert user.email_verified_at is not None
    assert user.privacy_accepted_at is None  # il consenso non si presume

    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert client.get("/api/v1/portal/groups", headers=headers).status_code == 403
    accepted = client.post("/api/v1/portal/privacy/accept", headers=headers)
    assert accepted.json()["privacy_accepted"] is True
    assert client.get("/api/v1/portal/groups", headers=headers).status_code == 200


def test_a_returning_person_is_recognised_by_sub_even_with_another_email(client, db, mamify):
    _login(client)
    original = mamify.claims["email"]
    mamify.claims["email"] = "indirizzo-nuovo@example.com"
    assert _login(client).status_code == 200
    user = db.query(User).filter(User.mamify_id == "100234").one()
    assert user.email == original


def test_a_confirmed_email_links_the_existing_account_ignoring_case(client, db, mamify):
    user = _user(db, "Anna.Esistente@Example.com")
    mamify.claims["email"] = "anna.esistente@example.com"
    assert _login(client).status_code == 200
    db.refresh(user)
    assert user.mamify_id == "100234"
    assert user.name == "Anna V."
    assert user.password_hash == "x"


def test_linking_an_address_nobody_had_confirmed_drops_the_old_password(client, db, mamify):
    user = _user(db, mamify.claims["email"], email_verified_at=None)
    assert _login(client).status_code == 200
    db.refresh(user)
    assert user.email_verified_at is not None
    assert user.password_hash is None


@pytest.mark.parametrize("verified", [False, "false", 0, None, "si", []])
def test_an_unconfirmed_email_never_links(client, db, mamify, verified):
    user = _user(db, mamify.claims["email"])
    mamify.claims["email_verified"] = verified
    response = _login(client)
    assert (response.status_code, response.json()["detail"]) == (400, "email_non_confermata")
    db.refresh(user)
    assert user.mamify_id is None


@pytest.mark.parametrize("verified", [True, "true", 1, "1"])
def test_the_accepted_spellings_of_confirmed(verified):
    assert mamify_sso.parse_profile({"sub": 7, "email_verified": verified}).email_verified is True


def test_an_account_linked_to_someone_else_is_refused(client, db, mamify):
    _user(db, mamify.claims["email"], mamify_id="altro")
    assert _login(client).json()["detail"] == "gia_collegato"


def test_a_staff_email_is_refused_and_creates_nothing(client, db, mamify):
    db.add(
        Administrator(
            email=mamify.claims["email"].upper(), password_hash="x", full_name="Staff", is_active=True
        )
    )
    db.commit()
    assert _login(client).json()["detail"] == "account_staff"
    assert db.query(User).filter(User.mamify_id == "100234").count() == 0


@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize(
    "state", [{"status": "suspended"}, {"deleted_at": datetime.now(timezone.utc)}]
)
def test_a_disabled_account_cannot_come_back_through_mamify(client, db, mamify, state, linked):
    _user(db, mamify.claims["email"], mamify_id="100234" if linked else None, **state)
    assert _login(client).json()["detail"] == "disattivato"


@pytest.mark.parametrize("field", ["email", "given_name", "family_name"])
def test_missing_details_are_asked_for_on_mamify(client, mamify, field):
    mamify.claims[field] = ""
    assert _login(client).json()["detail"] == "dati_mancanti"


def test_a_profile_without_sub_is_refused(client, mamify):
    del mamify.claims["sub"]
    assert _login(client).json()["detail"] == "non_disponibile"


def test_a_wrong_state_is_refused_and_burns_the_attempt(client, mamify):
    attempt_id, query = _start(client)
    wrong = {"attempt_id": attempt_id, "code": "c", "state": "sbagliato"}
    assert client.post(f"{BASE}/complete", json=wrong).json()["detail"] == "scaduto"
    right = {**wrong, "state": query["state"]}
    assert client.post(f"{BASE}/complete", json=right).json()["detail"] == "scaduto"
    assert mamify.requests == []


def test_an_attempt_older_than_fifteen_minutes_is_refused(client, mamify, fake_redis):
    attempt_id, query = _start(client)
    key = next(k for k in fake_redis.data if k.startswith("mamify:attempt:"))
    attempt = json.loads(fake_redis.data[key])
    attempt["started_at"] = time.time() - 15 * 60 - 1
    fake_redis.data[key] = json.dumps(attempt)
    body = {"attempt_id": attempt_id, "code": "c", "state": query["state"]}
    assert client.post(f"{BASE}/complete", json=body).json()["detail"] == "scaduto"


def test_giving_up_on_mamify(client, mamify):
    attempt_id, _ = _start(client)
    body = {"attempt_id": attempt_id, "error": "access_denied"}
    assert client.post(f"{BASE}/complete", json=body).json()["detail"] == "annullato"


def test_the_exchange_is_retried_once_in_json(client, mamify):
    mamify.token_replies = [httpx.Response(415, json={"error": "unsupported"})]
    assert _login(client).status_code == 200
    assert mamify.requests[0].headers["content-type"] == "application/x-www-form-urlencoded"
    assert mamify.requests[1].headers["content-type"] == "application/json"


def test_an_invalid_grant_is_not_retried(client, mamify):
    mamify.token_replies = [httpx.Response(400, json={"error": "invalid_grant"})]
    assert _login(client).json()["detail"] == "scaduto"
    assert len(mamify.requests) == 1


def test_token_and_userinfo_failures(client, mamify):
    mamify.token_replies = [httpx.Response(500, text="boom")]
    response = _login(client)
    assert (response.status_code, response.json()["detail"]) == (502, "non_disponibile")
    mamify.userinfo_status = 401
    assert _login(client).json()["detail"] == "non_disponibile"


def test_the_callback_is_limited_per_address(client, mamify):
    codes = [
        client.post(f"{BASE}/complete", json={}, headers={"X-Real-IP": "203.0.113.9"}).status_code
        for _ in range(21)
    ]
    assert codes[:20] == [400] * 20
    assert codes[20] == 429
    other = client.post(f"{BASE}/complete", json={}, headers={"X-Real-IP": "203.0.113.10"})
    assert other.status_code == 400


@pytest.mark.parametrize(
    "raw",
    [None, "", "https://male.example", "//male.example", "/\\male.example", "/portal//x",
     "/portal.male", "/campaigns", "/portal\n", "/portal/../../x\\"],
)
def test_only_portal_paths_are_followed(raw):
    assert mamify_sso.safe_destination(raw) == "/portal"


def test_logs_never_contain_secrets_or_personal_data(client, mamify, caplog):
    with caplog.at_level(logging.DEBUG):
        _login(client)
        mamify.token_replies = [httpx.Response(400, json={"error": "invalid_grant"})]
        _login(client)
    assert "userinfo: HTTP 200" in caplog.text
    assert "token: HTTP 400" in caplog.text
    for secret in ("codice-segreto", "tok-segreto", mamify.claims["email"], "Verdi", "+39333"):
        assert secret not in caplog.text


@pytest.mark.parametrize(
    "path,body",
    [
        ("register", {"name": "Anna", "email": "a@example.com", "password": "password-lunga"}),
        ("login", {"email": "a@example.com", "password": "password-lunga"}),
        ("forgot-password", {"email": "a@example.com"}),
        ("reset-password", {"token": "x" * 20, "password": "password-lunga"}),
    ],
)
def test_the_old_client_login_is_really_off(client, mamify, path, body):
    assert client.post(f"/api/v1/portal/auth/{path}", json=body).status_code == 403


def test_administrators_still_sign_in_with_their_password(client, db, mamify):
    email = f"admin-{uuid.uuid4().hex[:6]}@example.com"
    db.add(
        Administrator(
            email=email,
            password_hash=SecurityService.hash_password("password-admin"),
            full_name="Admin",
            is_active=True,
        )
    )
    db.commit()
    response = client.post("/api/v1/auth/login", json={"email": email, "password": "password-admin"})
    assert response.status_code == 200


def test_two_simultaneous_first_logins_create_one_account(db_engine):
    """Due connessioni vere: il savepoint e il vincolo di unicita' sono il punto."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy.orm import Session

    sub = f"gara-{uuid.uuid4().hex}"
    profile = mamify_sso.MamifyProfile(
        sub=sub, email=f"{sub}@example.com", email_verified=True,
        given_name="Due", family_name="Volte", phone=None, invite_code=None,
    )
    barrier = Barrier(4)

    def attempt(_):
        with Session(db_engine) as session:
            barrier.wait()
            return mamify_sso.sign_in(session, profile)[0].id

    try:
        with ThreadPoolExecutor(4) as pool:
            ids = set(pool.map(attempt, range(4)))
        assert len(ids) == 1
    finally:
        with Session(db_engine) as session:
            session.query(User).filter(User.mamify_id == sub).delete()
            session.commit()
