"""Discovery orchestration against a real database."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest_asyncio
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.discovery.connectors.base import ConnectorError
from app.discovery.connectors.registry import ensure_default_sources
from app.discovery.models import Company, DiscoveryRun, Job, JobSource
from app.discovery.schemas import RawJob
from app.discovery.service import expire_stale_jobs, run_discovery, run_source
from app.intelligence.models import JobRequirement


class FakeConnector:
    """Returns a scripted batch, or raises, without touching the network."""

    def __init__(self, jobs: list[RawJob] | None = None, error: str | None = None) -> None:
        self.name = "fake"
        self._jobs = jobs or []
        self._error = error
        self.calls = 0

    async def fetch(self, since: datetime | None = None, limit: int = 50) -> list[RawJob]:
        self.calls += 1
        if self._error:
            raise ConnectorError(self._error)
        return self._jobs[:limit]

    async def aclose(self) -> None:
        return None


def raw(
    title: str = "Backend Engineer",
    company: str = "Acme Inc",
    *,
    external_id: str = "1",
    restrictions: list[str] | None = None,
    location: str | None = "Remote",
) -> RawJob:
    return RawJob(
        external_id=external_id,
        title=title,
        company=company,
        location_text=location,
        description_html="<p>Build APIs with Python and PostgreSQL.</p>",
        apply_url=f"https://example.com/jobs/{external_id}",
        posted_at=datetime.now(UTC),
        location_restrictions=restrictions or [],
        remote=True,
    )


@pytest_asyncio.fixture
async def source(db: AsyncSession) -> JobSource:
    await ensure_default_sources(db)
    row = await db.scalar(select(JobSource).where(JobSource.name == "himalayas"))
    assert row is not None
    return row


async def test_default_sources_are_seeded_once(db: AsyncSession) -> None:
    await ensure_default_sources(db)
    await ensure_default_sources(db)  # idempotent
    names = set((await db.scalars(select(JobSource.name))).all())
    assert {"himalayas", "greenhouse", "lever", "seed"} <= names
    assert await db.scalar(select(func.count()).select_from(JobSource)) == 4
    # The offline fallback stays off until DEMO_MODE asks for it.
    assert (await db.scalar(select(JobSource.enabled).where(JobSource.name == "seed"))) is False


async def test_a_run_stores_jobs_and_records_a_summary(
    db: AsyncSession, source: JobSource
) -> None:
    conn = FakeConnector([raw(external_id="1"), raw("Data Engineer", external_id="2")])
    run = await run_source(db, source, connector=conn)

    assert run.status == "succeeded"
    assert run.fetched_count == 2
    assert run.new_count == 2
    assert run.deduped_count == 0
    assert run.finished_at is not None
    assert await db.scalar(select(func.count()).select_from(Job)) == 2


async def test_rerunning_dedupes_instead_of_duplicating(
    db: AsyncSession, source: JobSource
) -> None:
    jobs = [raw(external_id="1"), raw("Data Engineer", external_id="2")]
    await run_source(db, source, connector=FakeConnector(jobs))
    second = await run_source(db, source, connector=FakeConnector(jobs))

    assert second.fetched_count == 2
    assert second.new_count == 0
    assert second.deduped_count == 2
    assert await db.scalar(select(func.count()).select_from(Job)) == 2


async def test_duplicates_inside_one_batch_are_collapsed(
    db: AsyncSession, source: JobSource
) -> None:
    """The same posting listed twice in one response is one job."""
    conn = FakeConnector(
        [
            raw(title="Backend Engineer (Remote)", company="Acme Inc", external_id="1"),
            raw(title="Backend Engineer - Fully Remote", company="Acme LLC", external_id="2"),
        ]
    )
    run = await run_source(db, source, connector=conn)
    assert run.fetched_count == 2
    assert run.new_count == 1
    assert run.deduped_count == 1


async def test_reseeing_a_job_refreshes_last_seen_at(
    db: AsyncSession, source: JobSource
) -> None:
    await run_source(db, source, connector=FakeConnector([raw()]))
    job_id = await db.scalar(select(Job.id))
    await db.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(last_seen_at=datetime.now(UTC) - timedelta(days=5), status="expired")
    )
    await db.commit()

    await run_source(db, source, connector=FakeConnector([raw()]))
    row = await db.scalar(select(Job).where(Job.id == job_id))
    assert row is not None
    assert row.status == "active"  # resurrected because the source still lists it
    assert row.last_seen_at > datetime.now(UTC) - timedelta(minutes=5)


async def test_source_provided_eligibility_is_stored_without_an_llm(
    db: AsyncSession, source: JobSource
) -> None:
    """Himalayas states permitted countries, so we never have to guess them."""
    conn = FakeConnector([raw(restrictions=["Ethiopia", "Kenya"], location=None)])
    await run_source(db, source, connector=conn)

    req = await db.scalar(select(JobRequirement))
    assert req is not None
    assert req.allowed_countries == ["Ethiopia", "Kenya"]
    assert req.work_authorization == "listed_countries"
    assert (req.raw_extraction or {}).get("provenance") == "source"


async def test_a_job_without_stated_eligibility_gets_no_requirement_row(
    db: AsyncSession, source: JobSource
) -> None:
    """Doc 02 rule 4: unknown is not a pass. Week 3's LLM pass handles these."""
    await run_source(db, source, connector=FakeConnector([raw(restrictions=[])]))
    assert await db.scalar(select(func.count()).select_from(JobRequirement)) == 0


async def test_company_variants_merge_into_one_row(
    db: AsyncSession, source: JobSource
) -> None:
    conn = FakeConnector(
        [
            raw(title="Backend Engineer", company="Acme Inc", external_id="1"),
            raw(title="Data Engineer", company="Acme LLC", external_id="2"),
            raw(title="SRE", company="ACME", external_id="3"),
        ]
    )
    await run_source(db, source, connector=conn)
    assert await db.scalar(select(func.count()).select_from(Company)) == 1


async def test_a_failing_source_is_recorded_not_raised(
    db: AsyncSession, source: JobSource
) -> None:
    run = await run_source(db, source, connector=FakeConnector(error="API is down"))
    assert run.status == "failed"
    assert run.error_message is not None and "API is down" in run.error_message
    assert run.fetched_count == 0


async def test_one_failing_source_does_not_stop_the_others(db: AsyncSession) -> None:
    await ensure_default_sources(db)
    # Only the seed source is wired to a readable file in this test, and the
    # live ones will fail without network; the run must still complete.
    await db.execute(update(JobSource).values(enabled=False))
    await db.execute(
        update(JobSource).where(JobSource.name == "seed").values(enabled=True)
    )
    await db.commit()

    runs = await run_discovery(db, limit_per_source=5)
    assert len(runs) == 1
    assert runs[0].status == "succeeded"
    assert runs[0].new_count >= 5


async def test_stale_jobs_expire_but_fresh_ones_do_not(
    db: AsyncSession, source: JobSource
) -> None:
    await run_source(db, source, connector=FakeConnector([raw(external_id="1")]))
    fresh_id = await db.scalar(select(Job.id))

    # A second job, last seen well beyond two scheduled runs ago.
    await run_source(db, source, connector=FakeConnector([raw("Old Role", external_id="2")]))
    old_id = await db.scalar(select(Job.id).where(Job.title == "Old Role"))
    await db.execute(
        update(Job)
        .where(Job.id == old_id)
        .values(last_seen_at=datetime.now(UTC) - timedelta(days=3))
    )
    await db.commit()

    expired = await expire_stale_jobs(db)
    await db.commit()

    assert expired == 1
    assert (await db.scalar(select(Job.status).where(Job.id == old_id))) == "expired"
    assert (await db.scalar(select(Job.status).where(Job.id == fresh_id))) == "active"


async def test_a_job_past_its_expiry_date_expires(
    db: AsyncSession, source: JobSource
) -> None:
    job = raw(external_id="1")
    job.expires_at = datetime.now(UTC) - timedelta(hours=1)
    await run_source(db, source, connector=FakeConnector([job]))

    assert await expire_stale_jobs(db) == 1
    await db.commit()
    assert (await db.scalar(select(Job.status))) == "expired"


async def test_a_long_dead_posting_expires_even_while_the_source_relists_it(
    db: AsyncSession, source: JobSource
) -> None:
    """The case neither older rule catches.

    No expires_at, so there is no deadline to pass, and the source keeps
    returning it so last_seen_at stays current. Some boards never retire a
    listing, and a role posted months ago is not something to send a candidate
    at.
    """
    job = raw(external_id="1")
    job.posted_at = datetime.now(UTC) - timedelta(days=120)
    job.expires_at = None
    await run_source(db, source, connector=FakeConnector([job]))

    assert await db.scalar(select(Job.status)) == "active"
    assert await expire_stale_jobs(db) == 1
    await db.commit()
    assert await db.scalar(select(Job.status)) == "expired"


async def test_an_undated_posting_survives_while_the_source_still_lists_it(
    db: AsyncSession, source: JobSource
) -> None:
    """An unknown posted_at is not evidence of age.

    The comparison against NULL is NULL rather than true, so such a job is only
    retired once it actually goes unseen.
    """
    job = raw(external_id="1")
    job.posted_at = None
    job.expires_at = None
    await run_source(db, source, connector=FakeConnector([job]))

    assert await expire_stale_jobs(db) == 0
    assert await db.scalar(select(Job.status)) == "active"


async def test_run_discovery_with_no_enabled_sources_is_a_noop(db: AsyncSession) -> None:
    await ensure_default_sources(db)
    await db.execute(update(JobSource).values(enabled=False))
    await db.commit()
    assert await run_discovery(db) == []
    assert await db.scalar(select(func.count()).select_from(DiscoveryRun)) == 0
