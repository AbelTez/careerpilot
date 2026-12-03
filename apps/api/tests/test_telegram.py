"""Telegram bot: webhook security and callback handling (doc 05)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.core.config import settings
from app.notifications.telegram import (
    TelegramClient,
    TelegramError,
    approval_card,
    approve_callback,
    match_alert,
    parse_callback,
    prepare_callback,
    short_hash,
    verify_webhook_secret,
)

FULL_HASH = "a" * 64


# -- the webhook secret ----------------------------------------------------

def test_the_webhook_rejects_a_wrong_or_missing_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Doc 05: rejected unless the header equals TELEGRAM_WEBHOOK_SECRET."""
    monkeypatch.setattr(settings, "telegram_webhook_secret", "the-real-secret")
    assert verify_webhook_secret("the-real-secret")
    assert not verify_webhook_secret("wrong")
    assert not verify_webhook_secret("")
    assert not verify_webhook_secret(None)
    # A prefix must not pass: the comparison is whole-value.
    assert not verify_webhook_secret("the-real-secre")


def test_an_unset_secret_rejects_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    """Misconfiguration must fail closed, not accept all callers."""
    monkeypatch.setattr(settings, "telegram_webhook_secret", "")
    assert not verify_webhook_secret("")
    assert not verify_webhook_secret(None)
    assert not verify_webhook_secret("anything")


# -- callback data ---------------------------------------------------------

def test_callback_data_round_trips() -> None:
    data = approve_callback("11111111-1111-1111-1111-111111111111", FULL_HASH)
    action, target, provided = parse_callback(data)
    assert action == "approve"
    assert target == "11111111-1111-1111-1111-111111111111"
    assert provided == short_hash(FULL_HASH)


def test_prepare_callback_has_no_hash() -> None:
    action, target, provided = parse_callback(prepare_callback("abc"))
    assert (action, target, provided) == ("prepare", "abc", None)


def test_callback_data_fits_telegrams_64_byte_limit() -> None:
    """A uuid plus the full 64-char hash would not fit, hence the truncation."""
    data = approve_callback("11111111-1111-1111-1111-111111111111", FULL_HASH)
    assert len(data.encode("utf-8")) <= 64


def test_malformed_callback_data_is_rejected() -> None:
    for bad in ("", "approve", "a:b:c:d"):
        with pytest.raises(ValueError):
            parse_callback(bad)


def test_the_short_hash_still_detects_an_edit() -> None:
    assert short_hash("a" * 64) != short_hash("b" * 64)
    assert len(short_hash(FULL_HASH)) == 12


# -- card contents ---------------------------------------------------------

def test_a_clean_application_gets_an_approve_button() -> None:
    text, buttons = approval_card(
        job_title="Backend Engineer",
        company="Acme",
        application_id="app-1",
        documents_hash=FULL_HASH,
        unsupported=0,
    )
    flat = [b for row in buttons for b in row]
    assert any(b.get("callback_data", "").startswith("approve:") for b in flat)
    assert "supported" in text


def test_a_flagged_application_offers_review_instead_of_approve() -> None:
    """Doc 06: unresolved claims must be dealt with before approval."""
    text, buttons = approval_card(
        job_title="Backend Engineer",
        company="Acme",
        application_id="app-1",
        documents_hash=FULL_HASH,
        unsupported=2,
    )
    flat = [b for row in buttons for b in row]
    assert not any("callback_data" in b for b in flat)
    assert all("url" in b for b in flat)
    assert "2 claim" in text


def test_a_match_alert_carries_the_score_and_a_prepare_button() -> None:
    text, buttons = match_alert(
        job_title="Backend Engineer",
        company="Acme",
        score=88,
        band="excellent",
        explanation=["You match 5 of 6 skills.", "Kubernetes is the gap."],
        match_id="m-1",
    )
    assert "88/100" in text
    assert "excellent" in text
    assert "5 of 6 skills" in text
    assert buttons[0][0]["callback_data"] == "prepare:m-1"


def test_an_alert_with_no_explanation_still_renders() -> None:
    text, _ = match_alert(
        job_title="Backend Engineer",
        company=None,
        score=None,
        band=None,
        explanation=[],
        match_id="m-1",
    )
    assert "Backend Engineer" in text


# -- the client ------------------------------------------------------------

async def test_the_client_posts_to_the_bot_api() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    client = TelegramClient("test-token", transport=httpx.MockTransport(handler))
    result = await client.send_message(
        123, "hello", buttons=[[{"text": "Go", "callback_data": "x:y"}]]
    )
    await client.aclose()

    assert seen["url"].endswith("/bottest-token/sendMessage")
    assert seen["body"]["chat_id"] == 123
    assert seen["body"]["reply_markup"]["inline_keyboard"][0][0]["text"] == "Go"
    assert result["message_id"] == 7


async def test_a_rejected_call_raises_with_the_api_description() -> None:
    client = TelegramClient(
        "t",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"ok": False, "description": "chat not found"})
        ),
    )
    with pytest.raises(TelegramError, match="chat not found"):
        await client.send_message(1, "hi")
    await client.aclose()


async def test_a_missing_token_raises_rather_than_calling_out() -> None:
    client = TelegramClient("")
    with pytest.raises(TelegramError, match="not configured"):
        await client.send_message(1, "hi")
    await client.aclose()


async def test_setting_the_webhook_sends_the_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "telegram_webhook_secret", "s3cret")
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": True})

    client = TelegramClient("t", transport=httpx.MockTransport(handler))
    await client.set_webhook("https://example.com/api/v1/webhooks/telegram")
    await client.aclose()

    assert seen["body"]["secret_token"] == "s3cret"
    # Only the update types we handle, so Telegram sends nothing else.
    assert set(seen["body"]["allowed_updates"]) == {"message", "callback_query"}


def test_an_explicitly_empty_token_does_not_fall_back_to_the_real_bot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: `token or settings...` turned "" into the configured token.

    The first version of this test reached the live Telegram API, which is
    exactly what passing an empty token is supposed to prevent.
    """
    monkeypatch.setattr(settings, "telegram_bot_token", "configured-token")
    assert TelegramClient("").token == ""
    assert TelegramClient(None).token == "configured-token"
    assert TelegramClient("explicit").token == "explicit"
