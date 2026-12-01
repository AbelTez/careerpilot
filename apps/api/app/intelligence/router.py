"""Match endpoints (doc 05)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import AuthUser, get_current_user
from app.discovery.models import Company, Job, JobSource
from app.intelligence.models import JobMatch, JobRequirement
from app.intelligence.schemas import (
    AnalyseRequest,
    AnalyseSummary,
    DismissRequest,
    MatchDetailOut,
    MatchJobSummary,
    MatchOut,
    RequirementEvidence,
)
from app.intelligence.service import analyse_jobs_for_profile, match_counts
from app.llm.gateway import LLMGateway
from app.profiles.models import CandidateProfile

logger = logging.getLogger("careerpilot.intelligence.router")

router = APIRouter(tags=["matches"])

CurrentUser = Annotated[AuthUser, Depends(get_current_user)]
Db = Annotated[AsyncSession, Depends(get_db)]


async def get_gateway(db: Db) -> LLMGateway:
    return LLMGateway(db=db)


async def _profile_id(db: AsyncSession, user_id: Any) -> Any:
    profile_id = await db.scalar(
        select(CandidateProfile.id).where(CandidateProfile.user_id == user_id)
    )
    if profile_id is None:
        raise AppError("profile_not_found", "Upload your CV first.", 404)
    return profile_id


def _to_match_out(match: JobMatch, job: Job, company: str | None, source: str | None) -> MatchOut:
    breakdown = match.score_breakdown or {}
    points = {
        k: int(v)
        for k, v in breakdown.items()
        if k not in ("matched_skills", "missing_skills") and isinstance(v, int)
    }
    return MatchOut(
        id=match.id,
        job=MatchJobSummary(
            id=job.id,
            title=job.title,
            company=company,
            location_text=job.location_text,
            remote=job.remote,
            apply_url=job.apply_url,
            posted_at=job.posted_at,
            source_name=source,
        ),
        eligibility=match.eligibility,
        eligibility_reasons=list(match.eligibility_reasons or []),
        score=match.score,
        band=match.band,
        score_breakdown=points,
        explanation=list(match.explanation or []),
        dismissed=match.dismissed_at is not None,
        created_at=match.created_at,
    )


@router.get("/matches", response_model=list[MatchOut])
async def list_matches(
    current_user: CurrentUser,
    db: Db,
    band: Annotated[str | None, Query(description="Comma separated bands")] = None,
    eligibility: Annotated[str | None, Query()] = None,
    include_dismissed: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[MatchOut]:
    """Ranked matches for the signed-in candidate, best first."""
    profile_id = await _profile_id(db, current_user.id)
    stmt = (
        select(JobMatch, Job, Company.name, JobSource.name)
        .join(Job, Job.id == JobMatch.job_id)
        .join(Company, Company.id == Job.company_id, isouter=True)
        .join(JobSource, JobSource.id == Job.source_id, isouter=True)
        .where(JobMatch.profile_id == profile_id)
        .order_by(JobMatch.score.desc().nullslast(), JobMatch.created_at.desc())
        .limit(limit)
    )
    if band:
        stmt = stmt.where(JobMatch.band.in_([b.strip() for b in band.split(",") if b.strip()]))
    if eligibility:
        stmt = stmt.where(
            JobMatch.eligibility.in_(
                [e.strip() for e in eligibility.split(",") if e.strip()]
            )
        )
    if not include_dismissed:
        stmt = stmt.where(JobMatch.dismissed_at.is_(None))

    rows = (await db.execute(stmt)).all()
    return [_to_match_out(m, j, c, s) for m, j, c, s in rows]


@router.get("/matches/summary")
async def matches_summary(current_user: CurrentUser, db: Db) -> dict[str, int]:
    """Band counts, for the "140 found, 96 excluded" line."""
    return await match_counts(db, await _profile_id(db, current_user.id))


@router.get("/matches/{match_id}", response_model=MatchDetailOut)
async def get_match(match_id: uuid.UUID, current_user: CurrentUser, db: Db) -> MatchDetailOut:
    """Match detail: requirements, score breakdown, reasons and evidence."""
    profile_id = await _profile_id(db, current_user.id)
    row = (
        await db.execute(
            select(JobMatch, Job, Company.name, JobSource.name)
            .join(Job, Job.id == JobMatch.job_id)
            .join(Company, Company.id == Job.company_id, isouter=True)
            .join(JobSource, JobSource.id == Job.source_id, isouter=True)
            .where(JobMatch.id == match_id, JobMatch.profile_id == profile_id)
        )
    ).first()
    if row is None:
        raise AppError("not_found", "Match not found.", 404)

    match, job, company, source = row
    base = _to_match_out(match, job, company, source)
    requirement = await db.scalar(
        select(JobRequirement).where(JobRequirement.job_id == job.id)
    )
    breakdown = match.score_breakdown or {}
    raw = (requirement.raw_extraction or {}) if requirement else {}
    evidence = [
        RequirementEvidence(**e)
        for e in raw.get("evidence", [])
        if isinstance(e, dict) and "field" in e and "quote" in e
    ]

    return MatchDetailOut(
        **base.model_dump(),
        description=job.description,
        description_html=job.description_html,
        required_skills=list(requirement.required_skills or []) if requirement else [],
        nice_skills=list(requirement.nice_skills or []) if requirement else [],
        matched_skills=list(breakdown.get("matched_skills") or []),
        missing_skills=list(breakdown.get("missing_skills") or []),
        min_years=float(requirement.min_years)
        if requirement and requirement.min_years is not None
        else None,
        allowed_countries=list(requirement.allowed_countries or []) if requirement else [],
        work_authorization=requirement.work_authorization if requirement else None,
        salary_min_usd=requirement.salary_min_usd if requirement else None,
        salary_max_usd=requirement.salary_max_usd if requirement else None,
        evidence=evidence,
    )


@router.post("/matches/{match_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_match(
    match_id: uuid.UUID, payload: DismissRequest, current_user: CurrentUser, db: Db
) -> None:
    """Hide a match. The reason is kept for learning later (doc 05)."""
    profile_id = await _profile_id(db, current_user.id)
    match = await db.scalar(
        select(JobMatch).where(JobMatch.id == match_id, JobMatch.profile_id == profile_id)
    )
    if match is None:
        raise AppError("not_found", "Match not found.", 404)
    match.dismissed_at = datetime.now(UTC)
    match.dismiss_reason = payload.reason
    await db.commit()


@router.post(
    "/matches/refresh", response_model=AnalyseSummary, status_code=status.HTTP_200_OK
)
async def refresh_matches(
    payload: AnalyseRequest,
    current_user: CurrentUser,
    db: Db,
    gateway: Annotated[LLMGateway, Depends(get_gateway)],
) -> AnalyseSummary:
    """Analyse newly discovered jobs for this candidate.

    Runs inline. Extraction and explanation are several model calls per job, so
    a large limit is slow on CPU; the queued path is the worker task.
    """
    counts = await analyse_jobs_for_profile(
        db, user_id=current_user.id, gateway=gateway, limit=payload.limit
    )
    return AnalyseSummary(
        queued=False,
        analysed=counts["analysed"],
        matched=counts["matched"],
        excluded=counts["excluded"],
        failed=counts["failed"],
        message=(
            f"Analysed {counts['analysed']} jobs: {counts['matched']} matched, "
            f"{counts['excluded']} excluded."
        ),
    )
