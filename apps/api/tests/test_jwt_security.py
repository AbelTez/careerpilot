"""Negative tests for Supabase JWT verification.

decode_supabase_jwt is the only thing standing between a request and another
user's data, so each way a token can be invalid gets its own assertion. No
database is needed: authentication fails before the endpoint body runs.
"""

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

GOOD_SECRET = "test-jwt-secret-at-least-32-bytes-long!"
SUPABASE_URL = "https://demo.supabase.co"
ISSUER = f"{SUPABASE_URL}/auth/v1"


@pytest.fixture(autouse=True)
def configured_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "supabase_jwt_secret", GOOD_SECRET)
    monkeypatch.setattr(settings, "supabase_url", SUPABASE_URL)


def _token(secret: str = GOOD_SECRET, **overrides: Any) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(uuid.uuid4()),
        "email": "selam@example.com",
        "aud": "authenticated",
        "role": "authenticated",
        "iss": ISSUER,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
    }
    payload.update(overrides)
    for key, value in list(payload.items()):
        if value is None:
            del payload[key]
    return jwt.encode(payload, secret, algorithm="HS256")


def _get(token: str) -> Any:
    client = TestClient(app)
    return client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})


def _b64(data: dict[str, Any]) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def test_rejects_token_signed_with_the_wrong_secret() -> None:
    res = _get(_token(secret="an-attacker-controlled-secret-value!!"))
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_token"


def test_rejects_unsigned_alg_none_token() -> None:
    """The classic bypass: drop the signature and claim alg=none."""
    header = _b64({"alg": "none", "typ": "JWT"})
    now = datetime.now(UTC)
    payload = _b64(
        {
            "sub": str(uuid.uuid4()),
            "email": "attacker@example.com",
            "aud": "authenticated",
            "iss": ISSUER,
            "exp": int((now + timedelta(minutes=15)).timestamp()),
        }
    )
    res = _get(f"{header}.{payload}.")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "unsupported_alg"


def test_rejects_unsupported_algorithm() -> None:
    """Only HS256 and the Supabase asymmetric algorithms are accepted."""
    header = _b64({"alg": "HS512", "typ": "JWT"})
    payload = _b64({"sub": str(uuid.uuid4()), "email": "a@b.c", "exp": 9999999999})
    # A well-formed (if bogus) signature segment, so the token is rejected for
    # its algorithm rather than for bad base64 padding.
    signature = base64.urlsafe_b64encode(b"not-a-real-signature").decode().rstrip("=")
    res = _get(f"{header}.{payload}.{signature}")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "unsupported_alg"


def test_rejects_wrong_audience() -> None:
    res = _get(_token(aud="anon"))
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_token"


def test_rejects_wrong_issuer() -> None:
    res = _get(_token(iss="https://attacker.supabase.co/auth/v1"))
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_token"


def test_rejects_token_without_exp() -> None:
    res = _get(_token(exp=None))
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_token"


def test_rejects_token_without_subject() -> None:
    res = _get(_token(sub=None))
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_token"


def test_rejects_token_without_email() -> None:
    res = _get(_token(email=None))
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_claims"


def test_rejects_non_uuid_subject() -> None:
    res = _get(_token(sub="not-a-uuid"))
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_claims"


def test_rejects_malformed_token() -> None:
    res = _get("this-is-not-a-jwt")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_token"


def test_hs256_without_configured_secret_is_a_server_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing secret is misconfiguration, not a client error."""
    token = _token()
    monkeypatch.setattr(settings, "supabase_jwt_secret", "")
    res = _get(token)
    assert res.status_code == 500
    assert res.json()["error"]["code"] == "auth_misconfigured"


def test_errors_use_the_documented_envelope() -> None:
    res = _get("garbage")
    body = res.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert res.headers.get("WWW-Authenticate") == "Bearer"
