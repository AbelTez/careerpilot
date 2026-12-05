"""Registration endpoints. Public by design -- these are what create an account.

Supabase still owns passwords and sessions; the browser signs in against it
directly once the address is confirmed. What lives here is the part Supabase's
mailer was doing badly: our template, our SMTP, our code, our send rate.
"""

from __future__ import annotations

import logging
import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import service, supabase_admin
from app.core.config import settings
from app.core.db import get_db
from app.notifications import email as mailer

logger = logging.getLogger("careerpilot.auth.router")

router = APIRouter(prefix="/auth", tags=["auth"])

Db = Annotated[AsyncSession, Depends(get_db)]

# Supabase's own minimum is 6; 8 is asked for here and in the UI.
MIN_PASSWORD = 8


# A deliberately loose check rather than pulling in email-validator: Supabase
# is the authoritative validator, and an address that is syntactically fine but
# does not exist fails at the SMTP send either way.
_EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean_email(value: str) -> str:
    address = value.strip().lower()
    if not _EMAIL_SHAPE.match(address):
        raise ValueError("not a valid email address")
    return address


class _WithEmail(BaseModel):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def _check_email(cls, value: str) -> str:
        return _clean_email(value)


class RegisterIn(_WithEmail):
    password: str = Field(min_length=MIN_PASSWORD, max_length=128)


class ResendIn(_WithEmail):
    pass


class VerifyIn(_WithEmail):
    code: str = Field(min_length=4, max_length=12)


class PendingOut(BaseModel):
    """What the client needs to render the code step. No code, obviously."""

    email: str
    expires_in_seconds: int
    resend_after_seconds: int


class VerifiedOut(BaseModel):
    email: str
    verified: bool


def _fail(code: str, message: str, http_status: int) -> HTTPException:
    return HTTPException(status_code=http_status, detail={"code": code, "message": message})


def _require_dependencies() -> None:
    if not supabase_admin.is_configured():
        raise _fail(
            "registration_unavailable",
            "Registration is not configured on this server.",
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    if not mailer.is_configured():
        raise _fail(
            "registration_unavailable",
            "Registration is not configured on this server.",
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )


def _pending(email: str) -> PendingOut:
    return PendingOut(
        email=email,
        expires_in_seconds=settings.otp_ttl_minutes * 60,
        resend_after_seconds=settings.otp_resend_seconds,
    )


@router.post("/register", response_model=PendingOut, status_code=status.HTTP_202_ACCEPTED)
async def register(payload: RegisterIn, db: Db) -> PendingOut:
    _require_dependencies()
    try:
        issued = await service.start_registration(
            db, email=str(payload.email), password=payload.password
        )
    except service.EmailTaken as exc:
        raise _fail(
            "email_taken",
            "There is already an account with this email. Sign in instead.",
            status.HTTP_409_CONFLICT,
        ) from exc
    except mailer.EmailError as exc:
        # The address may simply not exist. Either way nothing was delivered,
        # so saying "check your inbox" would be a lie.
        logger.warning("could not send verification mail: %s", exc)
        raise _fail(
            "email_send_failed",
            "We could not send the code. Check the address and try again.",
            status.HTTP_502_BAD_GATEWAY,
        ) from exc
    except supabase_admin.AdminError as exc:
        logger.warning("registration failed: %s", exc)
        raise _fail(
            "registration_failed",
            "Could not create the account. Try again.",
            status.HTTP_502_BAD_GATEWAY,
        ) from exc
    return _pending(issued.email)


@router.post("/resend", response_model=PendingOut, status_code=status.HTTP_202_ACCEPTED)
async def resend(payload: ResendIn, db: Db) -> PendingOut:
    _require_dependencies()
    try:
        issued = await service.resend_code(db, email=str(payload.email))
    except service.ResendTooSoon as exc:
        raise _fail(
            "resend_too_soon",
            f"Wait {exc.seconds_remaining} seconds before asking for another code.",
            status.HTTP_429_TOO_MANY_REQUESTS,
        ) from exc
    except service.EmailTaken as exc:
        raise _fail(
            "already_verified",
            "This email is already verified. Sign in instead.",
            status.HTTP_409_CONFLICT,
        ) from exc
    except service.NoPendingVerification as exc:
        raise _fail(
            "no_pending_verification",
            "Nothing to resend for this email. Create your account again.",
            status.HTTP_404_NOT_FOUND,
        ) from exc
    except mailer.EmailError as exc:
        logger.warning("could not resend verification mail: %s", exc)
        raise _fail(
            "email_send_failed",
            "We could not send the code. Try again shortly.",
            status.HTTP_502_BAD_GATEWAY,
        ) from exc
    return _pending(issued.email)


@router.post("/verify", response_model=VerifiedOut)
async def verify(payload: VerifyIn, db: Db) -> VerifiedOut:
    _require_dependencies()
    try:
        await service.verify_code(db, email=str(payload.email), code=payload.code)
    except service.NoPendingVerification as exc:
        raise _fail(
            "no_pending_verification",
            "No code is waiting for this email. Request a new one.",
            status.HTTP_404_NOT_FOUND,
        ) from exc
    except service.CodeRejected as exc:
        # One message for wrong, expired and exhausted: telling them apart
        # reveals which addresses have a live code and how many tries remain.
        raise _fail(
            "code_rejected",
            "That code is not valid. Request a new one.",
            status.HTTP_400_BAD_REQUEST,
        ) from exc
    except supabase_admin.AdminError as exc:
        logger.warning("could not confirm email: %s", exc)
        raise _fail(
            "verification_failed",
            "Could not confirm the account. Try again.",
            status.HTTP_502_BAD_GATEWAY,
        ) from exc
    return VerifiedOut(email=service.normalise_email(str(payload.email)), verified=True)
