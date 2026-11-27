import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class JobRequirement(Base):
    """Structured hiring requirements extracted once per job posting."""

    __tablename__ = "job_requirements"

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    required_skills: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    nice_skills: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    min_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    seniority: Mapped[str | None] = mapped_column(Text, nullable=True)
    allowed_countries: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    work_authorization: Mapped[str | None] = mapped_column(Text, nullable=True)
    employment_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    salary_min_usd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_max_usd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_extraction: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class JobMatch(Base):
    """Eligibility evaluation, weighted score, and explanation for a candidate-job pair."""

    __tablename__ = "job_matches"
    __table_args__ = (
        CheckConstraint(
            "eligibility in ('eligible', 'ineligible', 'review')",
            name="eligibility_valid",
        ),
        UniqueConstraint("job_id", "profile_id", name="uq_job_matches_job_profile"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("candidate_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    eligibility: Mapped[str] = mapped_column(Text, nullable=False)
    eligibility_reasons: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    score: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    band: Mapped[str | None] = mapped_column(Text, nullable=True)
    score_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    explanation: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dismiss_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
