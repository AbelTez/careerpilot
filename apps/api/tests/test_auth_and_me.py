import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.db import get_db
from app.main import app
from app.profiles.schemas import MeResponse, OrganizationSummary, UserSummary


def _make_hs256_token(
    secret: str,
    user_id: uuid.UUID,
    email: str = "selam@example.com",
    expired: bool = False,
    issuer: str | None = None,
) -> str:
    now = datetime.now(UTC)
    exp = now - timedelta(minutes=5) if expired else now + timedelta(minutes=15)
    payload: dict[str, object] = {
        "sub": str(user_id),
        "email": email,
        "aud": "authenticated",
        "role": "authenticated",
        "user_metadata": {"full_name": "Selam Tadesse"},
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    if issuer:
        payload["iss"] = issuer
    return jwt.encode(payload, secret, algorithm="HS256")


def test_me_requires_bearer_token() -> None:
    client = TestClient(app)
    res = client.get("/api/v1/me")
    assert res.status_code == 401
    body = res.json()
    assert body["error"]["code"] == "missing_token"


def test_me_rejects_expired_token(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    secret = "test-jwt-secret-at-least-32-bytes-long!"
    monkeypatch.setattr(settings, "supabase_jwt_secret", secret)
    monkeypatch.setattr(settings, "supabase_url", "https://demo.supabase.co")

    token = _make_hs256_token(
        secret,
        uuid.uuid4(),
        expired=True,
        issuer="https://demo.supabase.co/auth/v1",
    )
    client = TestClient(app)
    res = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "token_expired"


def test_me_returns_user_and_orgs_with_valid_jwt(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    secret = "test-jwt-secret-at-least-32-bytes-long!"
    monkeypatch.setattr(settings, "supabase_jwt_secret", secret)
    monkeypatch.setattr(settings, "supabase_url", "https://demo.supabase.co")

    user_id = uuid.uuid4()
    org_id = uuid.uuid4()
    token = _make_hs256_token(
        secret,
        user_id,
        issuer="https://demo.supabase.co/auth/v1",
    )

    async def fake_provision(_db, auth_user):  # type: ignore[no-untyped-def]
        return MeResponse(
            user=UserSummary(
                id=auth_user.id,
                email=auth_user.email,
                full_name=auth_user.full_name,
                telegram_linked=False,
                created_at=datetime.now(UTC),
            ),
            organizations=[
                OrganizationSummary(
                    id=org_id,
                    name="Selam Tadesse's Workspace",
                    kind="personal",
                    role="owner",
                )
            ],
            active_organization_id=org_id,
        )

    async def override_get_db():  # type: ignore[no-untyped-def]
        yield None

    monkeypatch.setattr("app.profiles.router.get_or_provision_me", fake_provision)
    app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(app)
        res = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 200
        data = res.json()
        assert data["user"]["id"] == str(user_id)
        assert data["user"]["email"] == "selam@example.com"
        assert data["user"]["telegram_linked"] is False
        assert len(data["organizations"]) == 1
        assert data["organizations"][0]["kind"] == "personal"
        assert data["active_organization_id"] == str(org_id)
    finally:
        app.dependency_overrides.clear()
