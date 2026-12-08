"""Storage for the one-time codes registration sends out."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Identity, Index, Integer, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class EmailVerification(Base):
    """A pending email verification.

    The code itself is never stored -- only a salted digest -- so a leak of
    this table does not hand anyone a working code. Rows are keyed by email
    rather than user id because the account exists in Supabase, not here, and
    an address can be re-registered after an abandoned attempt.
    """

    __tablename__ = "email_verifications"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # No separate index on email: the composite below already covers
    # lookups by address alone.
    email: Mapped[str] = mapped_column(Text, nullable=False)
    # The Supabase user this code confirms, so verification does not have to
    # look the account up by address a second time.
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        # Verification reads the newest unconsumed row for an address, and
        # resend reads the newest row of any kind to apply its cooldown.
        Index("ix_email_verifications_email_created", "email", "created_at"),
    )
