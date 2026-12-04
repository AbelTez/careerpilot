"""Signed events and the scoped integration token (doc 15).

Doc 15 draws a hard line: n8n handles side integrations and may never approve
an application, change its status, or start the apply assistant. That line is
enforced by what the router exposes, and asserted here.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.integrations.events import (
    EVENT_HEADER,
    SIGNATURE_HEADER,
    EventName,
    canonical_payload,
    emit,
    sign,
    verify,
)
from app.main import app

SECRET = "test-hmac-secret"


# -- signing ---------------------------------------------------------------

def test_the_signed_body_is_byte_stable() -> None:
    """The receiver recomputes the digest from the bytes it was given, so key
    order must not vary between two calls with the same data."""
    a = canonical_payload(
        EventName.DISCOVERY_COMPLETED,
        {"fetched": 140, "new": 12, "sent_at": "2026-12-01T00:00:00Z"},
    )
    b = canonical_payload(
        EventName.DISCOVERY_COMPLETED,
        {"new": 12, "fetched": 140, "sent_at": "2026-12-01T00:00:00Z"},
    )
    assert a == b
    assert json.loads(a)["event"] == "discovery.completed"


def test_a_tampered_payload_fails_verification() -> None:
    body = canonical_payload(EventName.DISCOVERY_COMPLETED, {"fetched": 140})
    signature = sign(body, SECRET)
    assert verify(body, signature, SECRET)
    assert not verify(body.replace("140", "999"), signature, SECRET)


def test_a_wrong_or_missing_signature_fails() -> None:
    body = canonical_payload(EventName.DISCOVERY_COMPLETED, {"fetched": 1})
    assert not verify(body, sign(body, "other-secret"), SECRET)
    assert not verify(body, None, SECRET)
    assert not verify(body, "", SECRET)
    assert not verify(body, "sha256=deadbeef", SECRET)


def test_the_signature_names_its_algorithm() -> None:
    body = canonical_payload(EventName.DISCOVERY_FAILED, {})
    assert sign(body, SECRET).startswith("sha256=")


def test_only_the_five_documented_events_exist() -> None:
    assert {e.value for e in EventName} == {
        "discovery.completed",
        "discovery.failed",
        "application.approved",
        "application.submitted",
        "outcome.recorded",
    }


# -- delivery --------------------------------------------------------------

async def test_an_event_is_posted_with_its_signature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "n8n_webhook_url", "https://n8n.test/hook")
    monkeypatch.setattr(settings, "n8n_webhook_hmac_secret", SECRET)
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content.decode()
        seen["sig"] = request.headers.get(SIGNATURE_HEADER)
        seen["event"] = request.headers.get(EVENT_HEADER)
        return httpx.Response(200, json={"ok": True})

    delivered = await emit(
        EventName.DISCOVERY_COMPLETED,
        {"fetched": 10},
        transport=httpx.MockTransport(handler),
    )
    assert delivered
    assert seen["event"] == "discovery.completed"
    # The receiver must be able to verify exactly what it was sent.
    assert verify(seen["body"], seen["sig"], SECRET)


async def test_n8n_being_down_does_not_raise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Doc 15: the app works fully even if n8n is stopped."""
    monkeypatch.setattr(settings, "n8n_webhook_url", "https://n8n.test/hook")
    monkeypatch.setattr(settings, "n8n_webhook_hmac_secret", SECRET)

    def refuse(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    assert not await emit(
        EventName.DISCOVERY_COMPLETED, {}, transport=httpx.MockTransport(refuse)
    )


async def test_an_error_response_is_reported_not_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "n8n_webhook_url", "https://n8n.test/hook")
    monkeypatch.setattr(settings, "n8n_webhook_hmac_secret", SECRET)
    assert not await emit(
        EventName.DISCOVERY_FAILED,
        {},
        transport=httpx.MockTransport(lambda _: httpx.Response(500)),
    )


async def test_nothing_is_sent_without_a_url_or_a_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sending unsigned would let anything POST to the same endpoint."""
    monkeypatch.setattr(settings, "n8n_webhook_url", "")
    monkeypatch.setattr(settings, "n8n_webhook_hmac_secret", SECRET)
    assert not await emit(EventName.DISCOVERY_COMPLETED, {})

    monkeypatch.setattr(settings, "n8n_webhook_url", "https://n8n.test/hook")
    monkeypatch.setattr(settings, "n8n_webhook_hmac_secret", "")
    called = False

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200)

    assert not await emit(
        EventName.DISCOVERY_COMPLETED, {}, transport=httpx.MockTransport(handler)
    )
    assert not called, "an unsigned event must not be sent at all"


# -- the scoped token -----------------------------------------------------

def client() -> TestClient:
    return TestClient(app)


def test_integration_endpoints_reject_a_missing_or_wrong_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "n8n_api_token", "the-real-token")
    c = client()
    for path in (
        "/api/v1/integrations/health",
        "/api/v1/integrations/digest",
        "/api/v1/integrations/pipeline",
    ):
        assert c.get(path).status_code == 403, path
        assert c.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 403
        # A user JWT is not an integration token.
        assert c.get(path, headers={"Authorization": "Bearer eyJhbGci"}).status_code == 403


def test_a_prefix_of_the_token_is_not_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "n8n_api_token", "the-real-token")
    response = client().get(
        "/api/v1/integrations/health",
        headers={"Authorization": "Bearer the-real-toke"},
    )
    assert response.status_code == 403


def test_integrations_are_disabled_when_no_token_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fail closed: an unset token must not mean "allow everyone"."""
    monkeypatch.setattr(settings, "n8n_api_token", "")
    response = client().get(
        "/api/v1/integrations/health", headers={"Authorization": "Bearer anything"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "integrations_disabled"


def test_the_error_envelope_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "n8n_api_token", "t")
    body = client().get("/api/v1/integrations/health").json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "forbidden"


# -- the hard line --------------------------------------------------------

def test_n8n_cannot_approve_or_change_status_or_start_the_assistant() -> None:
    """Doc 15's rule, asserted against the exposed surface.

    The capability is absent rather than merely guarded: there is no route
    under /integrations that could approve an application, move it, or launch
    a browser session.
    """
    paths = [p for p in app.openapi()["paths"] if "/integrations" in p]
    assert paths, "the integration router should be mounted"

    joined = " ".join(paths).lower()
    for forbidden in ("approve", "status", "assist", "submit", "prepare"):
        assert forbidden not in joined, forbidden

    # Exactly one write, and it only logs a notification.
    writes = [
        p
        for p in paths
        if {"post", "put", "patch", "delete"} & set(app.openapi()["paths"][p])
    ]
    assert writes == ["/api/v1/integrations/notifications"]


def test_the_digest_exposes_no_document_text() -> None:
    """Doc 15: aggregates and progress, never the content of a CV."""
    from app.integrations.router import DigestMatch, UserDigest

    fields = set(UserDigest.model_fields) | set(DigestMatch.model_fields)
    for leak in ("content_md", "cv", "cover_letter", "documents", "fact_check"):
        assert leak not in fields, leak


# -- behaviour against a real database ------------------------------------

async def test_health_and_pipeline_answer_with_a_valid_token(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.db import get_db

    monkeypatch.setattr(settings, "n8n_api_token", "tok")
    app.dependency_overrides[get_db] = lambda: db
    try:
        c = client()
        headers = {"Authorization": "Bearer tok"}
        health = c.get("/api/v1/integrations/health", headers=headers)
        assert health.status_code == 200
        assert health.json()["ok"] is True

        pipeline = c.get("/api/v1/integrations/pipeline", headers=headers)
        assert pipeline.status_code == 200
        assert "runs" in pipeline.json()
    finally:
        app.dependency_overrides.clear()


async def test_logging_a_notification_requires_a_known_user(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select

    from app.core.db import get_db
    from app.core.security import AuthUser
    from app.notifications.models import Notification
    from app.profiles.service import get_or_provision_me

    monkeypatch.setattr(settings, "n8n_api_token", "tok")
    auth = AuthUser(id=uuid.uuid4(), email=f"n-{uuid.uuid4().hex[:6]}@example.com")
    await get_or_provision_me(db, auth)

    app.dependency_overrides[get_db] = lambda: db
    try:
        c = client()
        headers = {"Authorization": "Bearer tok"}
        missing = c.post(
            "/api/v1/integrations/notifications",
            headers=headers,
            json={"user_email": "nobody@example.com", "channel": "email"},
        )
        assert missing.status_code == 404

        ok = c.post(
            "/api/v1/integrations/notifications",
            headers=headers,
            json={"user_email": auth.email, "channel": "email", "subject": "Digest"},
        )
        assert ok.status_code == 201
        rows = (await db.scalars(select(Notification))).all()
        assert any(r.channel == "email" for r in rows)
    finally:
        app.dependency_overrides.clear()
