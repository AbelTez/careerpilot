"""Discovery and job endpoints (doc 05)."""

from __future__ import annotations

import logging
import uuid
from typing import Annotated

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import AuthUser, get_current_user
from app.discovery.connectors.registry import ensure_default_sources
from app.discovery.models import Company, DiscoveryRun, Job, JobSource
from app.discovery.schemas import (
    DiscoveryRunAccepted,
    DiscoveryRunOut,
    DiscoveryRunRequest,
    JobOut,
)
from app.discovery.service import run_discovery
from app.discovery.tasks import discovery_job_key

logger = logging.getLogger("careerpilot.discovery.router")

router = APIRouter(tags=["discovery"])

CurrentUser = Annotated[AuthUser, Depends(get_current_user)]
Db = Annotated[AsyncSession, Depends(get_db)]


async def _enqueue(source_names: list[str] | None, limit: int) -> str | None:
    """Queue a discovery run; returns the job id, or None if already queued."""
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        job = await redis.enqueue_job(
            "run_discovery_task",
            source_names,
            limit,
            _job_id=discovery_job_key(source_names),
        )
        return job.job_id if job is not None else None
    finally:
        await redis.aclose()


@router.post(
    "/discovery/run",
    response_model=DiscoveryRunAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_discovery(
    payload: DiscoveryRunRequest,
    current_user: CurrentUser,
    db: Db,
    response: Response,
) -> DiscoveryRunAccepted:
    """Trigger discovery now.

    Queued by default. Doc 00 requires a fallback for the live demo if Redis or
    the worker is down, so `synchronous: true` runs the same code inline, and a
    queue failure degrades to that rather than returning an error.
    """
    await ensure_default_sources(db)
    names = payload.sources

    if not payload.synchronous:
        try:
            job_id = await _enqueue(names, payload.limit_per_source)
            return DiscoveryRunAccepted(
                queued=True,
                job_id=job_id,
                sources=names or ["all enabled"],
                message=(
                    "Discovery queued."
                    if job_id
                    else "A discovery run for this window is already queued."
                ),
            )
        except Exception as exc:  # noqa: BLE001 - fall back rather than fail the demo
            logger.warning("could not queue discovery, running inline: %s", exc)

    runs = await run_discovery(
        db, source_names=names, limit_per_source=payload.limit_per_source
    )
    response.status_code = status.HTTP_200_OK
    fetched = sum(r.fetched_count for r in runs)
    new = sum(r.new_count for r in runs)
    return DiscoveryRunAccepted(
        queued=False,
        job_id=None,
        sources=[str(r.source_id) for r in runs],
        message=f"Ran inline: fetched {fetched}, {new} new.",
    )


@router.get("/discovery/runs", response_model=list[DiscoveryRunOut])
async def list_runs(
    current_user: CurrentUser,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[DiscoveryRunOut]:
    """Recent runs with their counts, newest first."""
    rows = (
        await db.execute(
            select(DiscoveryRun, JobSource.name)
            .join(JobSource, JobSource.id == DiscoveryRun.source_id, isouter=True)
            .order_by(DiscoveryRun.started_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        DiscoveryRunOut(
            id=run.id,
            source_id=run.source_id,
            source_name=name,
            status=run.status,
            fetched_count=run.fetched_count,
            new_count=run.new_count,
            deduped_count=run.deduped_count,
            analysed_count=run.analysed_count,
            excluded_count=run.excluded_count,
            matched_count=run.matched_count,
            error_message=run.error_message,
            started_at=run.started_at,
            finished_at=run.finished_at,
        )
        for run, name in rows
    ]


@router.get("/jobs", response_model=list[JobOut])
async def list_jobs(
    current_user: CurrentUser,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    job_status: Annotated[str | None, Query(alias="status")] = "active",
) -> list[JobOut]:
    """The shared job catalogue, newest first."""
    stmt = (
        select(Job, Company.name, JobSource.name)
        .join(Company, Company.id == Job.company_id, isouter=True)
        .join(JobSource, JobSource.id == Job.source_id, isouter=True)
        .order_by(Job.discovered_at.desc())
        .limit(limit)
    )
    if job_status:
        stmt = stmt.where(Job.status == job_status)
    rows = (await db.execute(stmt)).all()
    return [
        JobOut(
            id=job.id,
            title=job.title,
            company=company,
            location_text=job.location_text,
            remote=job.remote,
            apply_url=job.apply_url,
            posted_at=job.posted_at,
            expires_at=job.expires_at,
            status=job.status,
            source_name=source,
            # The list view does not need the full posting body.
            description=(job.description or "")[:280] or None,
        )
        for job, company, source in rows
    ]


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, current_user: CurrentUser, db: Db) -> JobOut:
    """One job, with its sanitised HTML body for display."""
    row = (
        await db.execute(
            select(Job, Company.name, JobSource.name)
            .join(Company, Company.id == Job.company_id, isouter=True)
            .join(JobSource, JobSource.id == Job.source_id, isouter=True)
            .where(Job.id == job_id)
        )
    ).first()
    if row is None:
        raise AppError("not_found", "Job not found.", 404)
    job, company, source = row
    return JobOut(
        id=job.id,
        title=job.title,
        company=company,
        location_text=job.location_text,
        remote=job.remote,
        apply_url=job.apply_url,
        posted_at=job.posted_at,
        expires_at=job.expires_at,
        status=job.status,
        source_name=source,
        description=job.description,
        description_html=job.description_html,
    )
