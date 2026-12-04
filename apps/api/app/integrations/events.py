"""Signed outbound events to n8n (doc 15).

The contract: CareerPilot POSTs to N8N_WEBHOOK_URL with an
X-CareerPilot-Signature HMAC header so the receiver can prove the payload came
from us and was not altered. n8n verifies it in a Code node.

Delivery is best effort by design. n8n handles side integrations -- digests,
logs, reports -- so a webhook that fails must never break the request that
triggered it. Doc 15: "The app works fully even if n8n is stopped."
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger("careerpilot.integrations.events")

SIGNATURE_HEADER = "X-CareerPilot-Signature"
EVENT_HEADER = "X-CareerPilot-Event"
TIMEOUT_SECONDS = 8.0


class EventName(StrEnum):
    """The events doc 15 names. Nothing else is emitted."""

    DISCOVERY_COMPLETED = "discovery.completed"
    DISCOVERY_FAILED = "discovery.failed"
    APPLICATION_APPROVED = "application.approved"
    APPLICATION_SUBMITTED = "application.submitted"
    OUTCOME_RECORDED = "outcome.recorded"


def canonical_payload(event: EventName, data: dict[str, Any]) -> str:
    """The exact bytes that get signed and sent.

    Keys are sorted and separators fixed so the receiver recomputes the same
    digest from the body it was given, byte for byte.
    """
    return json.dumps(
        {
            "event": event.value,
            "sent_at": data.pop("sent_at", None) or datetime.now(UTC).isoformat(),
            "data": data,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def sign(body: str, secret: str | None = None) -> str:
    """HMAC-SHA256 of the body, hex, prefixed with the algorithm."""
    key = (secret if secret is not None else settings.n8n_webhook_hmac_secret) or ""
    digest = hmac.new(key.encode("utf-8"), body.encode("utf-8"), hashlib.sha256)
    return f"sha256={digest.hexdigest()}"


def verify(body: str, signature: str | None, secret: str | None = None) -> bool:
    """Constant-time check. Used by our own tests and by the n8n Code node."""
    if not signature:
        return False
    expected = sign(body, secret)
    return hmac.compare_digest(expected, signature)


async def emit(
    event: EventName,
    data: dict[str, Any],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """Send one signed event. Returns whether it was delivered."""
    url = settings.n8n_webhook_url.strip()
    if not url:
        logger.debug("no N8N_WEBHOOK_URL configured, skipping %s", event.value)
        return False
    if not settings.n8n_webhook_hmac_secret:
        # Sending unsigned would let anything POST to the same endpoint.
        logger.warning("N8N_WEBHOOK_HMAC_SECRET is unset, not sending %s", event.value)
        return False

    body = canonical_payload(event, dict(data))
    headers = {
        "Content-Type": "application/json",
        SIGNATURE_HEADER: sign(body),
        EVENT_HEADER: event.value,
    }
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT_SECONDS, transport=transport
        ) as client:
            response = await client.post(url, content=body, headers=headers)
            if response.status_code >= 400:
                logger.info(
                    "n8n rejected %s with %s", event.value, response.status_code
                )
                return False
            return True
    except httpx.HTTPError as exc:
        # n8n being down is normal in development and during a pitch.
        logger.info("could not deliver %s to n8n: %s", event.value, exc)
        return False
