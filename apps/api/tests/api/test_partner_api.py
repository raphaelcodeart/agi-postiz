"""API partner: chi puo' chiedere, e cosa vede."""
import hashlib
import uuid
from datetime import datetime, timezone

import pytest

from app.api.v1 import partner
from app.core.config import settings
from app.models.buffer import BufferConnection, BufferOrganization, SocialChannel
from app.models.user import User

URL = "/api/v1/partner/social-accounts"
KEY = {"X-API-Key": "chiave-di-prova"}


@pytest.fixture()
def api(client, fake_redis, monkeypatch):
    from app.main import app

    digest = hashlib.sha256(b"chiave-di-prova").hexdigest()
    monkeypatch.setattr(settings, "PARTNER_API_KEYS", f"altra:{'0' * 64}, sito:{digest}")
    app.dependency_overrides[partner.get_redis] = lambda: fake_redis
    yield client
    app.dependency_overrides.pop(partner.get_redis, None)


def _person(db, **extra):
    values = {"email_verified_at": datetime.now(timezone.utc), "status": "active", **extra}
    user = User(name="Anna", email=f"anna-{uuid.uuid4().hex[:8]}@example.com", **values)
    db.add(user)
    db.flush()
    return user


def _channel(db, user, platform, *, connection_status="connected", **extra):
    # Un utente ha una sola connessione per fornitore.
    provider = "bundle_social" if connection_status == "connected" else "buffer"
    connection = db.query(BufferConnection).filter_by(user_id=user.id, provider=provider).first()
    if connection is None:
        connection = BufferConnection(user_id=user.id, status=connection_status, provider=provider)
        db.add(connection)
        db.flush()
    organization = BufferOrganization(
        buffer_connection_id=connection.id, external_organization_id=uuid.uuid4().hex, name="o"
    )
    db.add(organization)
    db.flush()
    db.add(
        SocialChannel(
            buffer_organization_id=organization.id, external_channel_id=uuid.uuid4().hex,
            platform=platform, name=f"{platform} di {user.name}", username="anna", **extra,
        )
    )
    db.commit()


def test_only_the_connected_accounts_of_that_person(api, db):
    user, other = _person(db, mamify_id="55"), _person(db)
    _channel(db, user, "instagram")
    _channel(db, user, "tiktok", is_active=False)
    _channel(db, user, "youtube", deleted_at=datetime.now(timezone.utc))
    _channel(db, user, "linkedin", connection_status="disconnected")
    _channel(db, other, "facebook")

    response = api.post(URL, json={"email": user.email.upper()}, headers=KEY)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["found"], body["mamify_linked"], body["total"]) == (True, True, 1)
    assert body["accounts"][0]["platform"] == "instagram"
    assert set(body["accounts"][0]) == {
        "id", "platform", "name", "username", "avatar_url", "profile_url", "connected_at",
    }
    assert response.headers["cache-control"] == "no-store"
    assert api.post(URL, json={"mamify_id": "55"}, headers=KEY).json() == body


@pytest.mark.parametrize(
    "state",
    [{"email_verified_at": None}, {"status": "suspended"}, {"deleted_at": datetime.now(timezone.utc)}],
)
def test_unconfirmed_or_disabled_people_look_unknown(api, db, state):
    user = _person(db, **state)
    _channel(db, user, "instagram")
    body = api.post(URL, json={"email": user.email}, headers=KEY).json()
    assert body == {"found": False, "mamify_linked": False, "total": 0, "accounts": []}


def test_an_email_belonging_to_another_mamify_profile_is_not_returned(api, db):
    user = _person(db, mamify_id="77")
    body = api.post(URL, json={"email": user.email, "mamify_id": "88"}, headers=KEY).json()
    assert body["found"] is False


def test_without_a_valid_key_nothing_comes_out(api, monkeypatch):
    payload = {"email": "a@example.com"}
    assert api.post(URL, json=payload).status_code == 401
    assert api.post(URL, json=payload, headers={"X-API-Key": "sbagliata"}).status_code == 401
    assert api.post(URL, json=payload, headers=KEY).status_code == 200
    monkeypatch.setattr(settings, "PARTNER_API_KEYS", "")
    assert api.post(URL, json=payload, headers=KEY).status_code == 401


def test_an_identifier_is_required(api):
    assert api.post(URL, json={}, headers=KEY).status_code == 422


def test_requests_are_limited(api):
    payload = {"email": "a@example.com"}
    codes = [api.post(URL, json=payload, headers=KEY).status_code for _ in range(121)]
    assert codes[119] == 200
    assert codes[120] == 429
