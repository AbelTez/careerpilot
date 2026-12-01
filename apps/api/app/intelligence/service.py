"""Match pipeline (doc 06).

Order of work, and why:
  1. Extract requirements once per job, never per candidate (doc 06 cost control).
  2. Decide eligibility in code, so an exclusion is explainable.
  3. Score deterministically.
  4. Generate an explanation only for bands worth reading, which is the other
     half of doc 06's cost control.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.discovery.models import Company, Job
from app.intelligence.eligibility import (
    INELIGIBLE,
    REVIEW,
    check_eligibility,
    normalise_seniority,
)
from app.intelligence.extraction import explain_match, extract_requirements
from app.intelligence.models import JobMatch, JobRequirement
from app.intelligence.schemas import EligibilityResult
from app.intelligence.scoring import (
    CandidateFacts,
    JobFacts,
    cosine_similarity,
    score_match,
)
from app.llm.base import LLMError
from app.llm.gateway import LLMGateway
from app.profiles.models import CandidateProfile, CandidateSkill, Project, Skill

logger = logging.getLogger("careerpilot.intelligence")

# Doc 06: generate explanations only for Excellent, Strong and Potential.
EXPLAINABLE_BANDS = {"excellent", "strong", "potential"}


async def candidate_facts(db: AsyncSession, profile: CandidateProfile) -> CandidateFacts:
    """Collect everything scoring needs for one profile, in one place."""
    skills = list(
        (
            await db.scalars(
                select(Skill.name)
                .join(CandidateSkill, CandidateSkill.skill_id == Skill.id)
                .where(CandidateSkill.profile_id == profile.id)
            )
        ).all()
    )
    return CandidateFacts(
        skills=skills,
        years_experience=float(profile.years_experience)
        if profile.years_experience is not None
        else None,
        seniority=profile.seniority,
        target_roles=list(profile.target_roles or []),
        min_salary_usd=profile.min_salary_usd,
        employment_types=list(profile.employment_types or []),
        timezone=profile.timezone,
        country=profile.location_country,
    )


async def _project_similarity(
    db: AsyncSession, profile_id: Any, job_embedding: list[float] | None
) -> float | None:
    """Best cosine similarity between the candidate's projects and this job."""
    if not job_embedding:
        return None
    vectors = (
        await db.scalars(
            select(Project.embedding).where(
                Project.profile_id == profile_id, Project.embedding.is_not(None)
            )
        )
    ).all()
    sims = [
        s
        for s in (cosine_similarity(list(v), job_embedding) for v in vectors if v is not None)
        if s is not None
    ]
    return max(sims) if sims else None


async def screen_eligibility(
    db: AsyncSession, profile: CandidateProfile, job: Job
) -> tuple[EligibilityResult, JobRequirement | None]:
    """Decide eligibility from what we already know, before any model call.

    Discovery writes allowed_countries straight from sources that publish it
    (22 of 47 jobs in a real run), so most exclusions are knowable for free.
    Extracting skills for a job the candidate cannot apply to is pure waste:
    it stays excluded whatever it scores.
    """
    requirement = await db.scalar(
        select(JobRequirement).where(JobRequirement.job_id == job.id)
    )
    result = check_eligibility(
        profile_country=profile.location_country,
        profile_seniority=profile.seniority,
        allowed_countries=list(requirement.allowed_countries or []) if requirement else None,
        work_authorization=requirement.work_authorization if requirement else None,
        required_seniority=normalise_seniority(requirement.seniority) if requirement else None,
    )
    return result, requirement


async def ensure_job_requirements(
    db: AsyncSession, job: Job, gateway: LLMGateway
) -> JobRequirement | None:
    """Extract requirements for a job, once.

    A row already written by discovery from source-provided eligibility is
    enriched rather than replaced: the source's country list is authoritative,
    the model only fills in the skills it could not know.
    """
    existing = await db.scalar(
        select(JobRequirement).where(JobRequirement.job_id == job.id)
    )
    if existing is not None and existing.required_skills:
        return existing

    if not (job.description or "").strip():
        logger.info("job %s has no description to analyse", job.id)
        return existing

    try:
        extracted = await extract_requirements(
            gateway,
            title=job.title,
            location_text=job.location_text,
            description=job.description or "",
        )
    except LLMError as exc:
        logger.warning("requirement extraction failed for job %s: %s", job.id, exc)
        return existing

    from_source = bool(existing and existing.allowed_countries)
    values: dict[str, Any] = {
        "job_id": job.id,
        "required_skills": extracted.required_skills or None,
        "nice_skills": extracted.nice_skills or None,
        "min_years": extracted.min_years,
        "seniority": extracted.seniority,
        "employment_type": extracted.employment_type
        or (existing.employment_type if existing else None),
        "salary_min_usd": extracted.salary_min_usd
        or (existing.salary_min_usd if existing else None),
        "salary_max_usd": extracted.salary_max_usd
        or (existing.salary_max_usd if existing else None),
        "raw_extraction": {
            "provenance": "source+llm" if from_source else "llm",
            "evidence": [e.model_dump() for e in extracted.evidence],
        },
    }
    if from_source and existing is not None:
        # Keep what the source stated; never let the model overwrite it.
        values["allowed_countries"] = existing.allowed_countries
        values["work_authorization"] = existing.work_authorization
    else:
        values["allowed_countries"] = extracted.allowed_countries or None
        values["work_authorization"] = extracted.work_authorization

    await db.execute(
        insert(JobRequirement)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[JobRequirement.job_id],
            set_={k: v for k, v in values.items() if k != "job_id"},
        )
    )
    await db.flush()
    # populate_existing() is required here: the row may already be in the
    # session identity map from the insert discovery did, and a plain select
    # would hand back that stale object with required_skills still NULL.
    return await db.scalar(
        select(JobRequirement)
        .where(JobRequirement.job_id == job.id)
        .execution_options(populate_existing=True)
    )


async def evaluate_match(
    db: AsyncSession,
    *,
    profile: CandidateProfile,
    facts: CandidateFacts,
    job: Job,
    requirement: JobRequirement | None,
    gateway: LLMGateway,
    company_name: str | None = None,
) -> JobMatch:
    """Score one job for one candidate and upsert the job_matches row."""
    eligibility = check_eligibility(
        profile_country=profile.location_country,
        profile_seniority=profile.seniority,
        allowed_countries=list(requirement.allowed_countries or []) if requirement else None,
        work_authorization=requirement.work_authorization if requirement else None,
        required_seniority=requirement.seniority if requirement else None,
    )

    job_facts = JobFacts(
        title=job.title,
        required_skills=list(requirement.required_skills or []) if requirement else [],
        nice_skills=list(requirement.nice_skills or []) if requirement else [],
        min_years=float(requirement.min_years)
        if requirement and requirement.min_years is not None
        else None,
        seniority=normalise_seniority(requirement.seniority) if requirement else None,
        employment_type=requirement.employment_type if requirement else None,
        salary_min_usd=requirement.salary_min_usd if requirement else None,
        salary_max_usd=requirement.salary_max_usd if requirement else None,
        remote=job.remote,
    )

    similarity = await _project_similarity(
        db, profile.id, list(job.embedding) if job.embedding is not None else None
    )
    scored = score_match(
        CandidateFacts(
            skills=facts.skills,
            years_experience=facts.years_experience,
            seniority=facts.seniority,
            target_roles=facts.target_roles,
            min_salary_usd=facts.min_salary_usd,
            employment_types=facts.employment_types,
            timezone=facts.timezone,
            country=facts.country,
            project_similarity=similarity,
            title_similarity=None,
        ),
        job_facts,
    )

    # An ineligible job is excluded regardless of how well it scores: that is
    # the point of the Excluded section.
    band = "excluded" if eligibility.status == INELIGIBLE else scored.band
    explanation: list[str] = []
    if eligibility.status != INELIGIBLE and band in EXPLAINABLE_BANDS:
        explanation = await explain_match(
            gateway,
            job_title=job.title,
            company=company_name,
            score=scored,
            profile_summary=profile.summary,
            min_years=job_facts.min_years,
            candidate_years=facts.years_experience,
        )

    # score_breakdown is JSONB, so the matched/missing lists ride along with the
    # per-factor points: the match detail screen needs both and one row is
    # cheaper than a second table.
    breakdown: dict[str, Any] = dict(scored.breakdown.model_dump())
    breakdown["matched_skills"] = scored.matched_skills
    breakdown["missing_skills"] = scored.missing_skills

    values = {
        "job_id": job.id,
        "profile_id": profile.id,
        "eligibility": eligibility.status,
        "eligibility_reasons": eligibility.reasons or None,
        "score": scored.score,
        "band": band,
        "score_breakdown": breakdown,
        "explanation": explanation or None,
    }
    await db.execute(
        insert(JobMatch)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[JobMatch.job_id, JobMatch.profile_id],
            set_={k: v for k, v in values.items() if k not in ("job_id", "profile_id")},
        )
    )
    await db.flush()
    row = await db.scalar(
        select(JobMatch).where(
            JobMatch.job_id == job.id, JobMatch.profile_id == profile.id
        )
    )
    assert row is not None
    return row


async def ensure_job_embedding(
    db: AsyncSession, job: Job, gateway: LLMGateway
) -> None:
    """Embed a job once, for project-relevance scoring."""
    if job.embedding is not None or not (job.description or "").strip():
        return
    text = f"{job.title}\n{(job.description or '')[:2000]}"
    try:
        job.embedding = (await gateway.embed(text)).vector
        await db.flush()
    except Exception:  # noqa: BLE001 - embeddings are best effort
        logger.warning("could not embed job %s", job.id, exc_info=True)


async def analyse_jobs_for_profile(
    db: AsyncSession,
    *,
    user_id: Any,
    gateway: LLMGateway,
    limit: int = 20,
) -> dict[str, int]:
    """Analyse the newest unmatched active jobs for one candidate."""
    profile = await db.scalar(
        select(CandidateProfile).where(CandidateProfile.user_id == user_id)
    )
    if profile is None:
        return {"analysed": 0, "matched": 0, "excluded": 0, "failed": 0}

    facts = await candidate_facts(db, profile)

    already = select(JobMatch.job_id).where(JobMatch.profile_id == profile.id)
    rows = (
        await db.execute(
            select(Job, Company.name)
            .join(Company, Company.id == Job.company_id, isouter=True)
            .where(Job.status == "active", Job.id.not_in(already))
            .order_by(Job.discovered_at.desc())
            .limit(limit)
        )
    ).all()

    counts = {"analysed": 0, "matched": 0, "excluded": 0, "failed": 0, "screened_out": 0}
    for job, company_name in rows:
        try:
            # Cheap screen first. A job the candidate is not eligible for is
            # excluded regardless of score, so it never earns a model call.
            screen, requirement = await screen_eligibility(db, profile, job)
            if screen.status == INELIGIBLE:
                await evaluate_match(
                    db,
                    profile=profile,
                    facts=facts,
                    job=job,
                    requirement=requirement,
                    gateway=gateway,
                    company_name=company_name,
                )
                counts["analysed"] += 1
                counts["excluded"] += 1
                counts["screened_out"] += 1
                await db.commit()
                continue

            requirement = await ensure_job_requirements(db, job, gateway)
            await ensure_job_embedding(db, job, gateway)
            match = await evaluate_match(
                db,
                profile=profile,
                facts=facts,
                job=job,
                requirement=requirement,
                gateway=gateway,
                company_name=company_name,
            )
            counts["analysed"] += 1
            if match.eligibility == INELIGIBLE:
                counts["excluded"] += 1
            else:
                counts["matched"] += 1
            await db.commit()
        except Exception:  # noqa: BLE001 - one bad posting must not stop the batch
            logger.exception("failed to analyse job %s", job.id)
            await db.rollback()
            counts["failed"] += 1

    return counts


async def match_counts(db: AsyncSession, profile_id: Any) -> dict[str, int]:
    """Counts for the dashboard line: "140 found, 96 excluded with reasons"."""
    rows = (
        await db.execute(
            select(JobMatch.band, func.count())
            .where(JobMatch.profile_id == profile_id)
            .group_by(JobMatch.band)
        )
    ).all()
    counts = {band or "unknown": n for band, n in rows}
    counts["total"] = sum(n for _, n in rows)
    review = await db.scalar(
        select(func.count())
        .select_from(JobMatch)
        .where(JobMatch.profile_id == profile_id, JobMatch.eligibility == REVIEW)
    )
    counts["review"] = int(review or 0)
    return counts
