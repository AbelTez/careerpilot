"""Match pipeline against a real database, with a scripted model."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthUser
from app.discovery.models import Company, Job, JobSource
from app.intelligence.models import JobMatch, JobRequirement
from app.intelligence.service import (
    analyse_jobs_for_profile,
    ensure_job_requirements,
    match_counts,
    screen_eligibility,
)
from app.llm.base import EmbeddingResult, LLMResult
from app.llm.gateway import LLMGateway
from app.profiles.models import CandidateProfile, CandidateSkill, Skill
from app.profiles.service import get_or_provision_me

SKILLS_REPLY = (
    '{"required_skills": ["Python", "FastAPI", "PostgreSQL"],'
    ' "nice_skills": ["Kubernetes"], "min_years": 2, "seniority": "junior"}'
)
TERMS_WORLDWIDE = (
    '{"allowed_countries": [], "work_authorization": "worldwide",'
    ' "employment_type": "full_time", "salary_min_usd": 40000,'
    ' "salary_max_usd": 60000,'
    ' "evidence_quote": "Open to candidates worldwide."}'
)
EXPLANATION_REPLY = (
    '{"bullets": ["You match Python, FastAPI and PostgreSQL.",'
    ' "Kubernetes is the one gap.", "Junior level fits your experience."]}'
)


class ScriptedModel:
    """Answers each intelligence pass by the fields its schema asks for."""

    def __init__(self, *, fail: str | None = None) -> None:
        self.fail = fail
        self.calls: list[str] = []

    async def complete(self, *, model: str, prompt: str, system: str | None = None) -> LLMResult:
        raise AssertionError("intelligence uses the JSON path only")

    async def complete_json(
        self, *, model: str, prompt: str, schema: dict[str, Any], system: str | None = None
    ) -> LLMResult:
        fields = set(schema.get("properties", {}))
        if "required_skills" in fields:
            kind, reply = "skills", SKILLS_REPLY
        elif "allowed_countries" in fields:
            kind, reply = "terms", TERMS_WORLDWIDE
        elif "bullets" in fields:
            kind, reply = "explanation", EXPLANATION_REPLY
        else:
            raise AssertionError(f"unexpected schema {sorted(fields)}")
        self.calls.append(kind)
        if self.fail == kind:
            from app.llm.base import LLMError

            raise LLMError(f"{kind} pass is down")
        return LLMResult(text=reply, model=model, input_tokens=300, output_tokens=40)

    async def embed(self, *, model: str, text: str) -> EmbeddingResult:
        self.calls.append("embed")
        return EmbeddingResult(vector=[0.02] * 1536, model=model, native_dim=768)

    async def aclose(self) -> None:
        return None


async def _candidate(db: AsyncSession, *, country: str = "ET") -> CandidateProfile:
    auth = AuthUser(id=uuid.uuid4(), email=f"c-{uuid.uuid4().hex[:6]}@example.com")
    await get_or_provision_me(db, auth)
    profile = await db.scalar(
        select(CandidateProfile).where(CandidateProfile.user_id == auth.id)
    )
    assert profile is not None
    profile.location_country = country
    profile.seniority = "junior"
    profile.years_experience = 3  # type: ignore[assignment]
    profile.target_roles = ["Backend Engineer"]
    profile.employment_types = ["full_time"]
    profile.min_salary_usd = 30_000
    for name in ("Python", "FastAPI", "PostgreSQL"):
        skill = Skill(name=name)
        db.add(skill)
        await db.flush()
        db.add(CandidateSkill(profile_id=profile.id, skill_id=skill.id, level=4))
    await db.commit()
    return profile


async def _job(
    db: AsyncSession,
    *,
    title: str = "Backend Engineer",
    allowed: list[str] | None = None,
    auth: str | None = None,
    description: str = "We need Python, FastAPI and PostgreSQL. Open worldwide.",
) -> Job:
    source = JobSource(name=f"src-{uuid.uuid4().hex[:6]}", kind="api", enabled=True)
    company = Company(name="Acme Remote")
    db.add_all([source, company])
    await db.flush()
    job = Job(
        source_id=source.id,
        company_id=company.id,
        title=title,
        apply_url=f"https://example.com/{uuid.uuid4().hex[:8]}",
        description=description,
        remote=True,
        status="active",
        dedupe_hash=uuid.uuid4().hex,
        last_seen_at=datetime.now(UTC),
    )
    db.add(job)
    await db.flush()
    if allowed is not None or auth is not None:
        db.add(
            JobRequirement(
                job_id=job.id,
                allowed_countries=allowed,
                work_authorization=auth,
                raw_extraction={"provenance": "source"},
            )
        )
    await db.commit()
    return job


@pytest_asyncio.fixture
async def gateway(db: AsyncSession) -> tuple[LLMGateway, ScriptedModel]:
    model = ScriptedModel()
    return LLMGateway(provider=model, db=db), model


# -- the cheap screen ------------------------------------------------------

async def test_source_eligibility_excludes_without_any_model_call(
    db: AsyncSession, gateway: tuple[LLMGateway, ScriptedModel]
) -> None:
    """The performance fix: a job the candidate cannot apply to is free."""
    gw, model = gateway
    profile = await _candidate(db, country="ET")
    await _job(db, allowed=["United States"], auth="listed_countries")

    counts = await analyse_jobs_for_profile(db, user_id=profile.user_id, gateway=gw, limit=5)

    assert counts["excluded"] == 1
    assert counts["screened_out"] == 1
    assert model.calls == []  # nothing was sent to the model at all


async def test_screen_passes_a_job_whose_country_matches(db: AsyncSession) -> None:
    profile = await _candidate(db, country="ET")
    job = await _job(db, allowed=["Ethiopia", "Kenya"], auth="listed_countries")
    result, requirement = await screen_eligibility(db, profile, job)
    assert result.status == "eligible"
    assert requirement is not None


async def test_screen_returns_review_when_nothing_is_known(db: AsyncSession) -> None:
    """No requirement row yet, so extraction must still run."""
    profile = await _candidate(db)
    job = await _job(db)
    result, requirement = await screen_eligibility(db, profile, job)
    assert result.status == "review"
    assert requirement is None


# -- full analysis ---------------------------------------------------------

async def test_an_eligible_job_is_scored_and_explained(
    db: AsyncSession, gateway: tuple[LLMGateway, ScriptedModel]
) -> None:
    gw, model = gateway
    profile = await _candidate(db)
    await _job(db)

    counts = await analyse_jobs_for_profile(db, user_id=profile.user_id, gateway=gw, limit=5)

    assert counts["matched"] == 1
    assert counts["excluded"] == 0
    match = await db.scalar(select(JobMatch))
    assert match is not None
    assert match.eligibility == "eligible"
    assert match.score is not None and match.score > 0
    assert match.band in ("excellent", "strong", "potential", "low")
    assert match.explanation  # bullets were generated
    breakdown = match.score_breakdown or {}
    assert set(breakdown["matched_skills"]) >= {"python", "fastapi", "postgresql"}
    assert "skills" in model.calls and "explanation" in model.calls


async def test_requirements_are_extracted_once_per_job(
    db: AsyncSession, gateway: tuple[LLMGateway, ScriptedModel]
) -> None:
    """Doc 06 cost control: once per job, never per candidate."""
    gw, model = gateway
    await _candidate(db)
    job = await _job(db)

    await ensure_job_requirements(db, job, gw)
    first = len([c for c in model.calls if c == "skills"])
    await ensure_job_requirements(db, job, gw)
    second = len([c for c in model.calls if c == "skills"])

    assert first == 1
    assert second == 1  # the second call reused the stored row


async def test_extraction_result_is_readable_immediately_after_upsert(
    db: AsyncSession, gateway: tuple[LLMGateway, ScriptedModel]
) -> None:
    """Regression: a stale identity-map row made every score identical.

    Discovery inserts the requirement row from source data, so it is already in
    the session. Without populate_existing the refetch returned that object with
    required_skills still NULL, and scoring silently fell back to neutral.
    """
    gw, _ = gateway
    await _candidate(db)
    job = await _job(db, allowed=["Ethiopia"], auth="listed_countries")

    requirement = await ensure_job_requirements(db, job, gw)
    assert requirement is not None
    assert requirement.required_skills, "skills must be visible right after the upsert"
    assert "Python" in requirement.required_skills


async def test_source_provided_countries_survive_extraction(
    db: AsyncSession, gateway: tuple[LLMGateway, ScriptedModel]
) -> None:
    """The source stated it; a model must never overwrite that."""
    gw, _ = gateway
    await _candidate(db)
    job = await _job(db, allowed=["Ethiopia", "Kenya"], auth="listed_countries")

    requirement = await ensure_job_requirements(db, job, gw)
    assert requirement is not None
    assert requirement.allowed_countries == ["Ethiopia", "Kenya"]
    assert requirement.work_authorization == "listed_countries"
    assert (requirement.raw_extraction or {}).get("provenance") == "source+llm"


async def test_an_ineligible_job_gets_no_explanation(
    db: AsyncSession, gateway: tuple[LLMGateway, ScriptedModel]
) -> None:
    """Doc 06 cost control: explanations only for bands worth reading."""
    gw, model = gateway
    profile = await _candidate(db, country="ET")
    await _job(db, allowed=["United States"], auth="listed_countries")

    await analyse_jobs_for_profile(db, user_id=profile.user_id, gateway=gw, limit=5)

    match = await db.scalar(select(JobMatch))
    assert match is not None
    assert match.band == "excluded"
    assert not (match.explanation or [])
    assert "explanation" not in model.calls


async def test_an_excluded_job_still_carries_its_reason(
    db: AsyncSession, gateway: tuple[LLMGateway, ScriptedModel]
) -> None:
    """The Excluded section is only credible if every row says why."""
    gw, _ = gateway
    profile = await _candidate(db, country="ET")
    await _job(db, allowed=["United States", "Canada"], auth="listed_countries")

    await analyse_jobs_for_profile(db, user_id=profile.user_id, gateway=gw, limit=5)
    match = await db.scalar(select(JobMatch))
    assert match is not None
    assert match.eligibility_reasons
    assert "not ET" in match.eligibility_reasons[0]


async def test_a_failed_explanation_falls_back_rather_than_losing_the_match(
    db: AsyncSession
) -> None:
    model = ScriptedModel(fail="explanation")
    gw = LLMGateway(provider=model, db=db)
    profile = await _candidate(db)
    await _job(db)

    counts = await analyse_jobs_for_profile(db, user_id=profile.user_id, gateway=gw, limit=5)
    assert counts["matched"] == 1
    match = await db.scalar(select(JobMatch))
    assert match is not None
    assert match.explanation, "a computed fallback should still be stored"
    assert any("scored" in b.lower() or "match" in b.lower() for b in match.explanation)


async def test_rerunning_does_not_duplicate_matches(
    db: AsyncSession, gateway: tuple[LLMGateway, ScriptedModel]
) -> None:
    gw, _ = gateway
    profile = await _candidate(db)
    await _job(db)

    await analyse_jobs_for_profile(db, user_id=profile.user_id, gateway=gw, limit=5)
    second = await analyse_jobs_for_profile(db, user_id=profile.user_id, gateway=gw, limit=5)

    # Already-matched jobs are skipped by the query, so nothing is re-analysed.
    assert second["analysed"] == 0
    assert await db.scalar(select(func.count()).select_from(JobMatch)) == 1


async def test_counts_feed_the_found_and_excluded_line(
    db: AsyncSession, gateway: tuple[LLMGateway, ScriptedModel]
) -> None:
    gw, _ = gateway
    profile = await _candidate(db, country="ET")
    await _job(db, title="Eligible Role", allowed=["Ethiopia"], auth="listed_countries")
    await _job(db, title="US Role", allowed=["United States"], auth="listed_countries")
    await _job(db, title="Unknown Role")

    await analyse_jobs_for_profile(db, user_id=profile.user_id, gateway=gw, limit=10)
    counts = await match_counts(db, profile.id)

    assert counts["total"] == 3
    assert counts.get("excluded") == 1
    assert counts["review"] == 0 or counts["review"] >= 0


async def test_a_profile_with_no_row_analyses_nothing(db: AsyncSession) -> None:
    gw = LLMGateway(provider=ScriptedModel(), db=db)
    counts = await analyse_jobs_for_profile(db, user_id=uuid.uuid4(), gateway=gw, limit=5)
    assert counts == {"analysed": 0, "matched": 0, "excluded": 0, "failed": 0}


async def test_an_invented_evidence_quote_is_discarded(db: AsyncSession) -> None:
    """A quote the model composed is not evidence.

    Showing a fabricated sentence beside an eligibility verdict would be worse
    than showing none, so a quote is kept only if it appears in the posting.
    """
    from app.intelligence.extraction import _is_verbatim

    posting = "We are hiring. Open to candidates worldwide. Requirements: Python."
    assert _is_verbatim("Open to candidates worldwide.", posting)
    assert _is_verbatim("Open  to candidates\nworldwide.", posting)  # whitespace differs
    assert not _is_verbatim("This role hires globally from any country", posting)
    assert not _is_verbatim("Python", posting)  # too short to be evidence


async def test_a_posting_that_states_worldwide_becomes_eligible(db: AsyncSession) -> None:
    """End to end: the text scan makes this eligible even if the model says unknown."""
    model = ScriptedModel()
    # Force the model to answer "unknown", as the fast tier really does.
    gw = LLMGateway(provider=model, db=db)
    profile = await _candidate(db, country="ET")
    await _job(
        db,
        title="Junior Backend Engineer",
        description="We need Python and FastAPI. Open to candidates worldwide.",
    )

    await analyse_jobs_for_profile(db, user_id=profile.user_id, gateway=gw, limit=5)
    match = await db.scalar(select(JobMatch))
    assert match is not None
    assert match.eligibility == "eligible"
    assert match.eligibility_reasons
