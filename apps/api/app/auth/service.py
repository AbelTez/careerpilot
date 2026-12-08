"""Registration and email verification, with the codes and the mail both ours.

The flow: create the Supabase account unconfirmed, issue a one-time code,
email it over our own SMTP, and only mark the address confirmed once the code
comes back. Until then signInWithPassword is refused by Supabase, so an
unverified address cannot be used to get in.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import supabase_admin
from app.auth.models import EmailVerification
from app.core.config import settings
from app.notifications import email as mailer

logger = logging.getLogger("careerpilot.auth")


class RegistrationError(RuntimeError):
    """Something the caller should turn into a 4xx."""


class EmailTaken(RegistrationError):
    """A confirmed account already owns this address."""


class ResendTooSoon(RegistrationError):
    """A code was sent recently; the cooldown has not elapsed."""

    def __init__(self, seconds_remaining: int) -> None:
        super().__init__(f"wait {seconds_remaining}s")
        self.seconds_remaining = seconds_remaining


class NoPendingVerification(RegistrationError):
    """No live code exists for this address."""


class CodeRejected(RegistrationError):
    """Wrong, expired, or out of attempts -- deliberately not distinguished."""


def normalise_email(email: str) -> str:
    return email.strip().lower()


def generate_code(length: int | None = None) -> str:
    """A cryptographically random decimal code of the configured length.

    secrets rather than random: this is a credential. Leading zeros are kept,
    which is why it is built digit by digit rather than from an integer.
    """
    size = length or settings.otp_length
    return "".join(secrets.choice("0123456789") for _ in range(size))


def hash_code(code: str) -> str:
    """Peppered digest. Only this is stored, never the code."""
    return hmac.new(
        settings.otp_hash_key.encode("utf-8"), code.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def code_matches(code: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_code(code), stored_hash)


@dataclass(frozen=True)
class IssuedCode:
    email: str
    user_id: UUID
    expires_at: datetime


def _subject() -> str:
    return "Your CareerPilot verification code"


def _body(code: str) -> tuple[str, str]:
    minutes = settings.otp_ttl_minutes
    text = (
        "Enter this code in CareerPilot to finish creating your account:\n\n"
        f"    {code}\n\n"
        f"It expires in {minutes} minutes. If you did not request it, ignore "
        "this email.\n"
    )
    html = (
        '<div style="font-family:system-ui,-apple-system,Segoe UI,sans-serif">'
        "<h2 style='margin:0 0 8px'>Confirm your email</h2>"
        "<p style='margin:0 0 16px;color:#475569'>Enter this code in CareerPilot "
        "to finish creating your account:</p>"
        f'<p style="font-size:30px;letter-spacing:8px;font-weight:700;margin:0 0 16px">{code}</p>'
        f"<p style='color:#64748b;font-size:13px'>It expires in {minutes} minutes. "
        "If you did not request it, ignore this email.</p></div>"
    )
    return text, html


async def _newest_row(db: AsyncSession, email: str) -> EmailVerification | None:
    return await db.scalar(
        select(EmailVerification)
        .where(EmailVerification.email == email)
        .order_by(EmailVerification.created_at.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


async def _issue_and_send(db: AsyncSession, email: str, user_id: UUID) -> IssuedCode:
    """Invalidate any earlier code, store a new one, and email it.

    The email is sent before committing: a code the person never received is
    worse than no code at all, because the resend cooldown would then be
    counting down against a message that does not exist.
    """
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.otp_ttl_minutes)

    await db.execute(
        update(EmailVerification)
        .where(
            EmailVerification.email == email,
            EmailVerification.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )

    code = generate_code()
    db.add(
        EmailVerification(
            email=email,
            user_id=user_id,
            code_hash=hash_code(code),
            expires_at=expires_at,
            # Set rather than left to the server default: until the row is
            # refreshed the Python-side value would be None, and the attempt
            # budget is compared numerically.
            attempts=0,
        )
    )
    await db.flush()

    text, html = _body(code)
    await mailer.send(to=email, subject=_subject(), text=text, html=html)
    await db.commit()
    logger.info("verification code issued for %s", email)
    return IssuedCode(email=email, user_id=user_id, expires_at=expires_at)


async def start_registration(db: AsyncSession, *, email: str, password: str) -> IssuedCode:
    """Create the account if needed, then send a code.

    An address with an unconfirmed account is not treated as taken: someone who
    abandoned registration halfway should be able to start again, with the new
    password winning. Only a confirmed account blocks the address.
    """
    address = normalise_email(email)
    existing = await supabase_admin.find_user_by_email(address)

    if existing and existing.get("email_confirmed_at"):
        raise EmailTaken(address)

    if existing:
        user_id = UUID(str(existing["id"]))
        await supabase_admin.set_password(user_id, password)
    else:
        created = await supabase_admin.create_unconfirmed_user(address, password)
        user_id = UUID(str(created["id"]))

    try:
        return await _issue_and_send(db, address, user_id)
    except mailer.EmailError:
        await db.rollback()
        # Leaving an account behind that no one can confirm would make the
        # address look taken on the next attempt.
        if not existing:
            await supabase_admin.delete_user(user_id)
        raise


async def resend_code(db: AsyncSession, *, email: str) -> IssuedCode:
    address = normalise_email(email)
    row = await _newest_row(db, address)
    if row is None:
        raise NoPendingVerification(address)

    waited = (datetime.now(UTC) - row.created_at).total_seconds()
    if waited < settings.otp_resend_seconds:
        raise ResendTooSoon(int(settings.otp_resend_seconds - waited))

    user = await supabase_admin.find_user_by_email(address)
    if user is None:
        raise NoPendingVerification(address)
    if user.get("email_confirmed_at"):
        raise EmailTaken(address)

    return await _issue_and_send(db, address, UUID(str(user["id"])))


async def verify_code(db: AsyncSession, *, email: str, code: str) -> UUID:
    """Confirm the address, or raise. Returns the confirmed user's id.

    A wrong code, an expired one and an exhausted one are all the same
    CodeRejected: distinguishing them tells an attacker which addresses have a
    live code and how many guesses are left.
    """
    address = normalise_email(email)
    row = await db.scalar(
        select(EmailVerification)
        .where(
            EmailVerification.email == address,
            EmailVerification.consumed_at.is_(None),
        )
        .order_by(EmailVerification.created_at.desc())
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NoPendingVerification(address)

    now = datetime.now(UTC)
    if row.expires_at <= now or row.attempts >= settings.otp_max_attempts:
        row.consumed_at = now
        await db.commit()
        raise CodeRejected(address)

    if not code_matches(code.strip(), row.code_hash):
        row.attempts += 1
        # Burn the row once the budget is gone rather than leaving it to be
        # guessed at until it expires.
        if row.attempts >= settings.otp_max_attempts:
            row.consumed_at = now
        await db.commit()
        raise CodeRejected(address)

    row.consumed_at = now
    user_id = row.user_id
    if user_id is None:
        user = await supabase_admin.find_user_by_email(address)
        if user is None:
            raise NoPendingVerification(address)
        user_id = UUID(str(user["id"]))

    await supabase_admin.confirm_email(user_id)
    await db.commit()
    logger.info("email confirmed for %s", address)
    return user_id
