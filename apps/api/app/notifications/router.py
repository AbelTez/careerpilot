"""Telegram linking and the webhook (doc 05).

The webhook is the one endpoint without a Supabase JWT, so it carries its own
checks: the shared secret header, then ownership and status re-verified from
the database for every callback. A tapped button is a request, not an
authorisation.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import Application
from app.applications.service import approve
from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import AuthUser, get_current_user
from app.documents.service import application_hash, unsupported_count
from app.notifications.models import Notification
from app.notifications.telegram import (
    TelegramClient,
    TelegramError,
    is_configured,
    new_link_code,
    parse_callback,
    short_hash,
    verify_webhook_secret,
)
from app.profiles.models import User

logger = logging.getLogger("careerpilot.notifications.router")

router = APIRouter(tags=["notifications"])

CurrentUser = Annotated[AuthUser, Depends(get_current_user)]
Db = Annotated[AsyncSession, Depends(get_db)]


class TelegramLinkOut(BaseModel):
    deep_link: str
    code: str
    bot_username: str | None = None
    linked: bool = False


class TelegramStatusOut(BaseModel):
    configured: bool
    linked: bool
    bot_username: str | None = None


@router.get("/profile/telegram", response_model=TelegramStatusOut)
async def telegram_status(current_user: CurrentUser, db: Db) -> TelegramStatusOut:
    user = await db.get(User, current_user.id)
    username: str | None = None
    if is_configured():
        client = TelegramClient()
        try:
            username = (await client.get_me()).get("username")
        except TelegramError:
            username = None
        finally:
            await client.aclose()
    return TelegramStatusOut(
        configured=is_configured(),
        linked=bool(user and user.telegram_chat_id),
        bot_username=username,
    )


@router.post("/profile/telegram/link", response_model=TelegramLinkOut)
async def link_telegram(current_user: CurrentUser, db: Db) -> TelegramLinkOut:
    """Return a one-time deep link t.me/<bot>?start=<code> (doc 05)."""
    if not is_configured():
        raise AppError(
            "telegram_not_configured", "TELEGRAM_BOT_TOKEN is not set.", 503
        )
    user = await db.get(User, current_user.id)
    if user is None:
        raise AppError("not_found", "User not found.", 404)

    code = new_link_code()
    # The pending code is parked on the notifications log rather than a new
    # table: it is short-lived and only has to survive until /start arrives.
    db.add(
        Notification(
            user_id=user.id,
            channel="telegram_link",
            payload={"code": code, "issued_at": datetime.now(UTC).isoformat()},
            status="pending",
        )
    )
    await db.commit()

    client = TelegramClient()
    try:
        username = (await client.get_me()).get("username")
    except TelegramError as exc:
        raise AppError("telegram_unavailable", str(exc), 502) from exc
    finally:
        await client.aclose()

    return TelegramLinkOut(
        deep_link=f"https://t.me/{username}?start={code}",
        code=code,
        bot_username=username,
        linked=bool(user.telegram_chat_id),
    )


async def _claim_link_code(db: AsyncSession, code: str, chat_id: str) -> User | None:
    """Attach a chat id to whoever issued this code, once."""
    rows = (
        await db.scalars(
            select(Notification)
            .where(Notification.channel == "telegram_link", Notification.status == "pending")
            .order_by(Notification.id.desc())
            .limit(200)
        )
    ).all()
    for row in rows:
        if (row.payload or {}).get("code") != code:
            continue
        user = await db.get(User, row.user_id)
        if user is None:
            return None
        user.telegram_chat_id = chat_id
        row.status = "claimed"
        row.sent_at = datetime.now(UTC)
        await db.commit()
        return user
    return None


@router.post("/webhooks/telegram", status_code=status.HTTP_200_OK)
async def telegram_webhook(
    request: Request,
    db: Db,
    secret_token: Annotated[
        str | None, Header(alias="X-Telegram-Bot-Api-Secret-Token")
    ] = None,
) -> dict[str, Any]:
    """Telegram updates.

    Rejected unless the secret header matches (doc 05). Returns 200 for
    anything it chooses to ignore, because a non-200 makes Telegram retry the
    same update indefinitely.
    """
    if not verify_webhook_secret(secret_token):
        raise AppError("forbidden", "Invalid webhook secret.", 403)

    update = await request.json()
    client = TelegramClient()
    try:
        message = update.get("message") or {}
        callback = update.get("callback_query") or {}

        if message:
            await _handle_message(db, client, message)
        elif callback:
            await _handle_callback(db, client, callback)
        return {"ok": True}
    except TelegramError as exc:
        # Telegram being unreachable is not the caller's fault; swallow it so
        # the update is not retried forever.
        logger.warning("telegram call failed while handling an update: %s", exc)
        return {"ok": True}
    finally:
        await client.aclose()


async def _handle_message(
    db: AsyncSession, client: TelegramClient, message: dict[str, Any]
) -> None:
    chat_id = str((message.get("chat") or {}).get("id") or "")
    text = (message.get("text") or "").strip()
    if not chat_id:
        return

    if text.startswith("/start"):
        parts = text.split(maxsplit=1)
        code = parts[1].strip() if len(parts) > 1 else ""
        if not code:
            await client.send_message(
                chat_id,
                "Welcome to CareerPilot. Open Settings in the web app and press "
                "<b>Connect Telegram</b> to link this chat.",
            )
            return
        user = await _claim_link_code(db, code, chat_id)
        if user is None:
            await client.send_message(
                chat_id, "That link has expired. Generate a new one in the web app."
            )
            return
        await client.send_message(
            chat_id,
            f"Linked to <b>{user.email}</b>. You will get a card here when an "
            "application is ready for your approval.",
        )
        return

    await client.send_message(
        chat_id, "I only handle approval cards. Use the web app to browse matches."
    )


async def _handle_callback(
    db: AsyncSession, client: TelegramClient, callback: dict[str, Any]
) -> None:
    callback_id = str(callback.get("id") or "")
    chat_id = str(((callback.get("message") or {}).get("chat") or {}).get("id") or "")
    data = str(callback.get("data") or "")

    try:
        action, target_id, provided_hash = parse_callback(data)
    except ValueError:
        if callback_id:
            await client.answer_callback(callback_id, "Unrecognised button.")
        return

    # Ownership comes from the chat id, never from the callback payload.
    user = await db.scalar(select(User).where(User.telegram_chat_id == chat_id))
    if user is None:
        if callback_id:
            await client.answer_callback(
                callback_id, "This chat is not linked to an account.", alert=True
            )
        return

    if action == "approve":
        await _approve_from_telegram(
            db, client, callback_id, chat_id, user, target_id, provided_hash
        )
        return

    if action == "prepare":
        # Preparation is slow and needs the web session, so point there rather
        # than starting a multi-minute job from a button tap.
        await client.answer_callback(callback_id, "Opening the web app.")
        await client.send_message(
            chat_id,
            "Open this match in the web app to prepare the application:\n"
            f"{_app_url()}/matches/{target_id}",
        )
        return

    await client.answer_callback(callback_id, "Unknown action.")


def _app_url() -> str:
    from app.core.config import settings

    return settings.app_base_url.rstrip("/")


async def _approve_from_telegram(
    db: AsyncSession,
    client: TelegramClient,
    callback_id: str,
    chat_id: str,
    user: User,
    application_id: str,
    provided_hash: str | None,
) -> None:
    """One-tap approve, with every web-path rule re-checked server-side."""
    application = await db.scalar(
        select(Application).where(
            Application.id == application_id, Application.user_id == user.id
        )
    )
    if application is None:
        await client.answer_callback(callback_id, "Application not found.", alert=True)
        return

    current = await application_hash(db, application.id)
    if provided_hash and provided_hash != short_hash(current):
        # The card is stale: the documents changed after it was sent.
        await client.answer_callback(
            callback_id, "These documents changed. Review them again.", alert=True
        )
        await client.send_message(
            chat_id,
            "The documents changed after that card was sent, so it was not "
            f"approved.\nReview the current version: {_app_url()}/applications/{application.id}",
        )
        return

    flagged = await unsupported_count(db, application.id)
    if flagged:
        await client.answer_callback(
            callback_id, f"{flagged} claim(s) still unverified.", alert=True
        )
        return

    try:
        await approve(
            db,
            application,
            user_id=user.id,
            documents_hash=current,
            channel="telegram",
        )
        await db.commit()
    except AppError as exc:
        await client.answer_callback(callback_id, exc.message, alert=True)
        return

    await client.answer_callback(callback_id, "Approved.")
    await client.send_message(
        chat_id,
        "✅ Approved. You still submit it yourself on the employer's site:\n"
        f"{_app_url()}/applications/{application.id}",
    )
