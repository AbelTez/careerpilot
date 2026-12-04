"""Endpoints n8n calls (doc 15).

Authenticated by the scoped N8N_API_TOKEN, not a user JWT, and deliberately
narrow. Doc 15 is explicit that n8n may never approve an application, change
its status, or start the apply assistant, so those capabilities simply are not
exposed here: the only write is logging that a notification was sent.

Everything these endpoints return is aggregate or the user's own pipeline
counts. No CV text, no cover letters, no document contents.
"""

from __future__ import annotations

import hmac
import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import Application
from app.core.config import settings
from app.core.db import get_db
from app.core.errors import AppError
from app.discovery.models import DiscoveryRun, Job, JobSource
from app.intelligence.models import JobMatch
from app.notifications.models import Notification
from app.profiles.models import CandidateProfile, User

logger = logging.getLogger("careerpilot.integrations")

router = APIRouter(prefix="/integrations", tags=["integrations"])

Db = Annotated[AsyncSession, Depends(get_db)]


async def require_integration_token(
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    """Scoped bearer token (doc 15). Never a user session."""
    expected = settings.n8n_api_token or ""
    if not expected:
        raise AppError(
            "integrations_disabled", "N8N_API_TOKEN is not configured.", 503
        )
    provided = ""
    if authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise AppError("forbidden", "Invalid integration token.", 403)
    return provided


IntegrationAuth = Annotated[str, Depends(require_integration_token)]


# ------------------------------------------------------------------ shapes

class DigestMatch(BaseModel):
    title: str
    company: str | None = None
    score: int | None = None
    band: str | None = None
    apply_url: str
    why: list[str] = Field(default_factory=list)


class UserDigest(BaseModel):
    """One user's digest. Counts and titles only, never document text."""

    user_id: Any
    email: str
    new_matches: int = 0
    ready_for_approval: int = 0
    submitted_this_week: int = 0
    interviews: int = 0
    top_matches: list[DigestMatch] = Field(default_factory=list)


class PipelineRun(BaseModel):
    source: str | None = None
    status: str
    fetched: int
    new: int
    deduped: int
    excluded: int
    started_at: datetime
    finished_at: datetime | None = None


class PipelineSummary(BaseModel):
    """What the Sheets log appends (doc 15 workflow 2)."""

    generated_at: datetime
    jobs_active: int
    runs: list[PipelineRun] = Field(default_factory=list)


class NotificationIn(BaseModel):
    """The one write n8n is allowed: recording that it sent something."""

    user_email: str
    channel: str = Field(max_length=40)
    subject: str | None = Field(default=None, max_length=200)
    status: str = Field(default="sent", max_length=40)


class HealthOut(BaseModel):
    ok: bool
    jobs_active: int
    last_discovery: datetime | None = None
    failed_runs_24h: int


# --------------------------------------------------------------- endpoints

@router.get("/health", response_model=HealthOut)
async def integration_health(_: IntegrationAuth, db: Db) -> HealthOut:
    """Cheap liveness probe for a workflow to branch on."""
    since = datetime.now(UTC) - timedelta(hours=24)
    return HealthOut(
        ok=True,
        jobs_active=int(
            await db.scalar(
                select(func.count()).select_from(Job).where(Job.status == "active")
            )
            or 0
        ),
        last_discovery=await db.scalar(select(func.max(DiscoveryRun.started_at))),
        failed_runs_24h=int(
            await db.scalar(
                select(func.count())
                .select_from(DiscoveryRun)
                .where(DiscoveryRun.status == "failed", DiscoveryRun.started_at >= since)
            )
            or 0
        ),
    )


@router.get("/digest", response_model=list[UserDigest])
async def digest(
    _: IntegrationAuth,
    db: Db,
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
    limit_per_user: Annotated[int, Query(ge=1, le=10)] = 3,
) -> list[UserDigest]:
    """Per-user digest for the daily email (doc 15 workflow 1)."""
    since = datetime.now(UTC) - timedelta(hours=hours)
    week_ago = datetime.now(UTC) - timedelta(days=7)

    rows = (
        await db.execute(
            select(User.id, User.email, CandidateProfile.id)
            .join(CandidateProfile, CandidateProfile.user_id == User.id)
        )
    ).all()

    out: list[UserDigest] = []
    for user_id, email, profile_id in rows:
        new_matches = int(
            await db.scalar(
                select(func.count())
                .select_from(JobMatch)
                .where(
                    JobMatch.profile_id == profile_id,
                    JobMatch.created_at >= since,
                    JobMatch.eligibility != "ineligible",
                    JobMatch.dismissed_at.is_(None),
                )
            )
            or 0
        )
        ready = int(
            await db.scalar(
                select(func.count())
                .select_from(Application)
                .where(
                    Application.user_id == user_id,
                    Application.status.in_(["DRAFT_READY", "PENDING_APPROVAL"]),
                )
            )
            or 0
        )
        submitted = int(
            await db.scalar(
                select(func.count())
                .select_from(Application)
                .where(
                    Application.user_id == user_id,
                    Application.status == "SUBMITTED",
                    Application.updated_at >= week_ago,
                )
            )
            or 0
        )
        interviews = int(
            await db.scalar(
                select(func.count())
                .select_from(Application)
                .where(Application.user_id == user_id, Application.status == "INTERVIEW")
            )
            or 0
        )

        # Doc 06: only the bands worth acting on are worth emailing about.
        top = (
            await db.execute(
                select(JobMatch, Job)
                .join(Job, Job.id == JobMatch.job_id)
                .where(
                    JobMatch.profile_id == profile_id,
                    JobMatch.band.in_(["excellent", "strong"]),
                    JobMatch.dismissed_at.is_(None),
                )
                .order_by(JobMatch.score.desc().nullslast())
                .limit(limit_per_user)
            )
        ).all()

        out.append(
            UserDigest(
                user_id=user_id,
                email=email,
                new_matches=new_matches,
                ready_for_approval=ready,
                submitted_this_week=submitted,
                interviews=interviews,
                top_matches=[
                    DigestMatch(
                        title=job.title,
                        score=match.score,
                        band=match.band,
                        apply_url=job.apply_url,
                        why=list(match.explanation or [])[:2],
                    )
                    for match, job in top
                ],
            )
        )
    return out


@router.get("/pipeline", response_model=PipelineSummary)
async def pipeline(
    _: IntegrationAuth,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PipelineSummary:
    """Recent discovery runs for the Sheets log (doc 15 workflow 2)."""
    rows = (
        await db.execute(
            select(DiscoveryRun, JobSource.name)
            .join(JobSource, JobSource.id == DiscoveryRun.source_id, isouter=True)
            .order_by(DiscoveryRun.started_at.desc())
            .limit(limit)
        )
    ).all()
    return PipelineSummary(
        generated_at=datetime.now(UTC),
        jobs_active=int(
            await db.scalar(
                select(func.count()).select_from(Job).where(Job.status == "active")
            )
            or 0
        ),
        runs=[
            PipelineRun(
                source=name,
                status=run.status,
                fetched=run.fetched_count,
                new=run.new_count,
                deduped=run.deduped_count,
                excluded=run.excluded_count,
                started_at=run.started_at,
                finished_at=run.finished_at,
            )
            for run, name in rows
        ],
    )


@router.post("/notifications", status_code=201)
async def log_notification(
    payload: NotificationIn, _: IntegrationAuth, db: Db
) -> dict[str, Any]:
    """Record that a workflow sent something. The only write n8n may do."""
    user_id = await db.scalar(
        select(User.id).where(func.lower(User.email) == payload.user_email.lower())
    )
    if user_id is None:
        raise AppError("not_found", "No user with that email.", 404)

    row = Notification(
        user_id=user_id,
        channel=payload.channel,
        payload={"subject": payload.subject, "via": "n8n"},
        sent_at=datetime.now(UTC),
        status=payload.status,
    )
    db.add(row)
    await db.commit()
    return {"logged": True, "channel": payload.channel}
