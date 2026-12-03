"""Telegram bot (doc 05 webhooks, doc 08 mobile moments).

Two safety properties matter here and are enforced server-side:

  * The webhook is rejected unless X-Telegram-Bot-Api-Secret-Token matches
    TELEGRAM_WEBHOOK_SECRET (doc 05).
  * Callback data carries the application id and a short document hash, and
    every callback re-checks ownership and status before acting (doc 05). A
    tapped button is a request, not an authorisation: the same approval rules
    run as for the web path, so a stale card cannot approve edited documents.
"""

from __future__ import annotations

import hmac
import logging
import secrets
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger("careerpilot.telegram")

API_BASE = "https://api.telegram.org"
LINK_CODE_BYTES = 16
SHORT_HASH_LENGTH = 12


class TelegramError(RuntimeError):
    """A Telegram API call failed."""


def is_configured() -> bool:
    return bool(settings.telegram_bot_token)


def verify_webhook_secret(provided: str | None) -> bool:
    """Constant-time comparison of the webhook secret header (doc 05)."""
    expected = settings.telegram_webhook_secret or ""
    if not expected:
        return False
    return hmac.compare_digest(provided or "", expected)


def new_link_code() -> str:
    return secrets.token_urlsafe(LINK_CODE_BYTES)


def short_hash(documents_hash: str) -> str:
    """Telegram callback data is capped at 64 bytes, so the hash is truncated.

    It is only a staleness check: the full hash is re-read from the database
    before approving, so a truncated value cannot be used to approve anything
    the server has not verified.
    """
    return (documents_hash or "")[:SHORT_HASH_LENGTH]


def approve_callback(application_id: Any, documents_hash: str) -> str:
    return f"approve:{application_id}:{short_hash(documents_hash)}"


def prepare_callback(match_id: Any) -> str:
    return f"prepare:{match_id}"


def parse_callback(data: str) -> tuple[str, str, str | None]:
    """Split callback data into (action, id, short_hash)."""
    parts = (data or "").split(":")
    if len(parts) == 2:
        return parts[0], parts[1], None
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    raise ValueError(f"unrecognised callback data: {data!r}")


class TelegramClient:
    """Thin wrapper over the Bot API."""

    def __init__(
        self,
        token: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        # `token is None` means "use the configured one"; an explicitly empty
        # string means "no token", and must not silently fall back to the real
        # bot. Using `token or settings...` made an empty token reach the live
        # Telegram API.
        self.token = settings.telegram_bot_token if token is None else token
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.token:
            raise TelegramError("TELEGRAM_BOT_TOKEN is not configured")
        try:
            response = await self._client.post(
                f"{API_BASE}/bot{self.token}/{method}", json=payload
            )
            body: dict[str, Any] = response.json()
        except httpx.HTTPError as exc:
            raise TelegramError(f"{method} failed: {exc}") from exc
        except ValueError as exc:
            raise TelegramError(f"{method} returned a non-JSON body: {exc}") from exc
        if not body.get("ok"):
            raise TelegramError(f"{method} rejected: {body.get('description')}")
        result: dict[str, Any] = body.get("result") or {}
        return result

    async def get_me(self) -> dict[str, Any]:
        return await self._call("getMe", {})

    async def send_message(
        self,
        chat_id: str | int,
        text: str,
        *,
        buttons: list[list[dict[str, str]]] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if buttons:
            payload["reply_markup"] = {"inline_keyboard": buttons}
        return await self._call("sendMessage", payload)

    async def answer_callback(
        self, callback_id: str, text: str, *, alert: bool = False
    ) -> None:
        await self._call(
            "answerCallbackQuery",
            {"callback_query_id": callback_id, "text": text[:200], "show_alert": alert},
        )

    async def set_webhook(self, url: str) -> dict[str, Any]:
        return await self._call(
            "setWebhook",
            {
                "url": url,
                "secret_token": settings.telegram_webhook_secret,
                "allowed_updates": ["message", "callback_query"],
            },
        )

    async def delete_webhook(self) -> dict[str, Any]:
        return await self._call("deleteWebhook", {"drop_pending_updates": False})


# ----------------------------------------------------------------- messages

def match_alert(
    *,
    job_title: str,
    company: str | None,
    score: int | None,
    band: str | None,
    explanation: list[str],
    match_id: Any,
) -> tuple[str, list[list[dict[str, str]]]]:
    """Doc 06: only Excellent and Strong matches trigger a notification."""
    head = f"<b>{job_title}</b>"
    if company:
        head += f"\n{company}"
    if score is not None:
        head += f"\n{score}/100 · {band or ''}".rstrip()
    bullets = "\n".join(f"• {b}" for b in explanation[:3])
    text = f"{head}\n\n{bullets}" if bullets else head
    buttons = [[{"text": "Prepare application", "callback_data": prepare_callback(match_id)}]]
    return text, buttons


def approval_card(
    *,
    job_title: str,
    company: str | None,
    application_id: Any,
    documents_hash: str,
    unsupported: int,
) -> tuple[str, list[list[dict[str, str]]]]:
    """The card doc 08 describes: review, then one tap to approve."""
    text = f"<b>Ready for your approval</b>\n{job_title}"
    if company:
        text += f"\n{company}"
    if unsupported:
        text += (
            f"\n\n⚠️ {unsupported} claim(s) are unverified. "
            "Open the review screen to resolve them before approving."
        )
        review_url = f"{settings.app_base_url}/applications/{application_id}"
        buttons = [[{"text": "Open review screen", "url": review_url}]]
        return text, buttons

    text += "\n\nEvery claim is supported by your profile."
    review_url = f"{settings.app_base_url}/applications/{application_id}"
    buttons = [
        [
            {
                "text": "✅ Approve",
                "callback_data": approve_callback(application_id, documents_hash),
            }
        ],
        [{"text": "Review first", "url": review_url}],
    ]
    return text, buttons
