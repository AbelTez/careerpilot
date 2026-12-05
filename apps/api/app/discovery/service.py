"""Discovery orchestration (doc 07).

One run per source, each writing a discovery_runs summary row so the dashboard
can say "scanned 140 jobs, excluded 96 you are not eligible for". A source that
fails is recorded as failed and does not stop the others.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.discovery.connectors.base import ConnectorError, JobConnector
from app.discovery.connectors.registry import active_sources, build_connector
from app.discovery.models import Company, DiscoveryRun, Job, JobSource
from app.discovery.normalise import normalise_company, normalise_job
from app.discovery.schemas import NormalisedJob
from app.integrations.events import EventName, emit
from app.intelligence.models import JobRequirement

logger = logging.getLogger("careerpilot.discovery")

# Doc 07: expire a job not seen in two consecutive runs. With a 6-hourly
# schedule that is a 12-hour window, plus slack for a late or skipped run.
STALE_AFTER = timedelta(hours=30)

# A posting with no expires_at that the source keeps re-listing is caught by
# neither rule above: there is no deadline to pass, and last_seen_at keeps
# refreshing. Some boards never retire a listing, so without an age ceiling a
# role posted half a year ago stays on the candidate's list forever. Applying
# to one of those is exactly the wasted effort the product exists to prevent.
MAX_POSTING_AGE = timedelta(days=90)


async def _company_id(db: AsyncSession, name: str) -> Any:
    """Get or create the company row, matching on the normalised name."""
    norm = normalise_company(name)
    existing = await db.scalar(
        select(Company.id).where(func.lower(Company.name) == name.strip().lower())
    )
    if existing is not None:
        return existing
    # Fall back to a normalised comparison so "Acme Inc" and "Acme" merge.
    for candidate_id, candidate_name in (
        await db.execute(select(Company.id, Company.name))
    ).all():
        if candidate_name and normalise_company(candidate_name) == norm:
            return candidate_id
    row = Company(name=name.strip())
    db.add(row)
    await db.flush()
    return row.id


async def _store_job(
    db: AsyncSession, source: JobSource, job: NormalisedJob
) -> tuple[bool, bool]:
    """Insert or refresh one job. Returns (is_new, was_duplicate)."""
    existing_id = await db.scalar(
        select(Job.id).where(Job.dedupe_hash == job.dedupe_hash)
    )
    if existing_id is not None:
        # Doc 07 step 4: a known hash just means the posting is still live.
        await db.execute(
            update(Job)
            .where(Job.id == existing_id)
            .values(last_seen_at=datetime.now(UTC), status="active")
        )
        return False, True

    company_id = await _company_id(db, job.company)
    row = Job(
        source_id=source.id,
        external_id=job.external_id,
        company_id=company_id,
        title=job.title,
        location_text=job.location_text,
        remote=job.remote,
        description=job.description,
        description_html=job.description_html,
        apply_url=job.apply_url,
        posted_at=job.posted_at,
        expires_at=job.expires_at,
        dedupe_hash=job.dedupe_hash,
        status="active",
        last_seen_at=datetime.now(UTC),
    )
    db.add(row)
    await db.flush()

    # When the source states eligibility, record it now rather than paying an
    # LLM call later to re-derive what we were already told (doc 06 job 2 only
    # has to guess when the posting does not say).
    if job.location_restrictions:
        await db.execute(
            insert(JobRequirement)
            .values(
                job_id=row.id,
                allowed_countries=job.location_restrictions,
                employment_type=job.employment_type,
                salary_min_usd=job.salary_min_usd,
                salary_max_usd=job.salary_max_usd,
                work_authorization="listed_countries",
                raw_extraction={"provenance": "source", "source": source.name},
            )
            .on_conflict_do_nothing(index_elements=[JobRequirement.job_id])
        )
    return True, False


async def expire_stale_jobs(db: AsyncSession, *, now: datetime | None = None) -> int:
    """Retire a job once it is unseen, past its deadline, or simply too old.

    A NULL posted_at or expires_at makes its comparison NULL rather than true,
    so a job with an unknown date is never retired on that basis alone -- it
    still has to go unseen for STALE_AFTER.
    """
    moment = now or datetime.now(UTC)
    result = await db.execute(
        update(Job)
        .where(
            Job.status == "active",
            (Job.last_seen_at < moment - STALE_AFTER)
            | (Job.expires_at < moment)
            | (Job.posted_at < moment - MAX_POSTING_AGE),
        )
        .values(status="expired")
        .returning(Job.id)
    )
    return len(result.all())


async def run_source(
    db: AsyncSession,
    source: JobSource,
    *,
    limit: int = 50,
    since: datetime | None = None,
    connector: JobConnector | None = None,
) -> DiscoveryRun:
    """Fetch one source and record the outcome, whatever it is."""
    run = DiscoveryRun(source_id=source.id, status="running")
    db.add(run)
    await db.flush()

    built = connector or build_connector(source)
    if built is None:
        run.status = "failed"
        run.error_message = f"no connector for source {source.name!r}"
        run.finished_at = datetime.now(UTC)
        await db.commit()
        return run

    try:
        raw_jobs = await built.fetch(since=since, limit=limit)
        run.fetched_count = len(raw_jobs)

        seen_hashes: set[str] = set()
        for raw in raw_jobs:
            job = normalise_job(raw)
            # Two postings in the same batch can collapse to one hash.
            if job.dedupe_hash in seen_hashes:
                run.deduped_count += 1
                continue
            seen_hashes.add(job.dedupe_hash)
            is_new, duplicate = await _store_job(db, source, job)
            if is_new:
                run.new_count += 1
            elif duplicate:
                run.deduped_count += 1

        run.status = "succeeded"
    except ConnectorError as exc:
        logger.warning("discovery: source %s failed: %s", source.name, exc)
        run.status = "failed"
        run.error_message = str(exc)[:500]
    except Exception as exc:  # noqa: BLE001 - a bad payload must not kill the run
        logger.exception("discovery: unexpected error for source %s", source.name)
        run.status = "failed"
        run.error_message = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        if connector is None:
            await built.aclose()

    run.finished_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(run)

    # Doc 15: side integrations only. A webhook that fails never affects the
    # run, which has already been committed above.
    await emit(
        EventName.DISCOVERY_COMPLETED
        if run.status == "succeeded"
        else EventName.DISCOVERY_FAILED,
        {
            "run_id": str(run.id),
            "source": source.name,
            "status": run.status,
            "fetched": run.fetched_count,
            "new": run.new_count,
            "deduped": run.deduped_count,
            "error": run.error_message,
        },
    )
    return run


async def run_discovery(
    db: AsyncSession,
    *,
    source_names: list[str] | None = None,
    limit_per_source: int = 50,
    since: datetime | None = None,
) -> list[DiscoveryRun]:
    """Run every enabled source (or a named subset) and expire stale jobs."""
    sources = await active_sources(db, source_names)
    if not sources:
        logger.warning("discovery: no enabled sources matched %s", source_names)
        return []

    runs = [
        await run_source(db, source, limit=limit_per_source, since=since)
        for source in sources
    ]

    expired = await expire_stale_jobs(db)
    if expired:
        logger.info("discovery: expired %d stale jobs", expired)
    await db.commit()
    return runs
