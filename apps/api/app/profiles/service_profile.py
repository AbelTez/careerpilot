"""Profile reads, edits, and CV import (doc 05 Profile endpoints, doc 06 job 1)."""

from __future__ import annotations

import logging
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.llm.base import LLMError, Purpose
from app.llm.gateway import LLMGateway
from app.llm.prompts import UNTRUSTED_PREAMBLE, quote_untrusted
from app.profiles.cv import extract_cv_text
from app.profiles.models import (
    CandidateProfile,
    CandidateSkill,
    Education,
    Experience,
    Project,
    Skill,
)
from app.profiles.schemas import (
    CvUploadResponse,
    EducationIn,
    EducationOut,
    ExperienceIn,
    ExperienceOut,
    ExtractedBasics,
    ExtractedEducations,
    ExtractedExperiences,
    ExtractedProjects,
    ExtractedSkills,
    ProfileResponse,
    ProfileUpdate,
    ProjectIn,
    ProjectOut,
    SkillIn,
    SkillOut,
)

logger = logging.getLogger("careerpilot.profiles")

SENIORITIES = {"intern", "junior", "mid", "senior"}

CV_SYSTEM_PROMPT = (
    "You extract structured facts from a CV. Copy only what the CV states. "
    "Never invent employers, dates, titles, metrics or skills. "
    "Use null for anything the CV does not say."
)


async def _get_profile_row(db: AsyncSession, user_id: Any) -> CandidateProfile:
    profile = await db.scalar(
        select(CandidateProfile).where(CandidateProfile.user_id == user_id)
    )
    if profile is None:
        raise AppError("profile_not_found", "No profile for this user yet.", 404)
    return profile


async def build_profile_response(db: AsyncSession, profile: CandidateProfile) -> ProfileResponse:
    experiences = (
        await db.scalars(
            select(Experience)
            .where(Experience.profile_id == profile.id)
            .order_by(Experience.start_date.desc().nullslast())
        )
    ).all()
    projects = (
        await db.scalars(select(Project).where(Project.profile_id == profile.id))
    ).all()
    educations = (
        await db.scalars(
            select(Education)
            .where(Education.profile_id == profile.id)
            .order_by(Education.end_year.desc().nullslast())
        )
    ).all()
    skill_rows = (
        await db.execute(
            select(Skill.id, Skill.name, CandidateSkill.level)
            .join(CandidateSkill, CandidateSkill.skill_id == Skill.id)
            .where(CandidateSkill.profile_id == profile.id)
            .order_by(Skill.name)
        )
    ).all()

    return ProfileResponse(
        id=profile.id,
        user_id=profile.user_id,
        headline=profile.headline,
        summary=profile.summary,
        location_country=profile.location_country,
        timezone=profile.timezone,
        years_experience=float(profile.years_experience)
        if profile.years_experience is not None
        else None,
        seniority=profile.seniority,
        target_roles=list(profile.target_roles or []),
        min_salary_usd=profile.min_salary_usd,
        employment_types=list(profile.employment_types or []),
        phone=profile.phone,
        has_embedding=profile.profile_embedding is not None,
        updated_at=profile.updated_at,
        experiences=[ExperienceOut.model_validate(e) for e in experiences],
        projects=[ProjectOut.model_validate(p) for p in projects],
        educations=[EducationOut.model_validate(e) for e in educations],
        skills=[SkillOut(skill_id=i, name=n, level=lv) for i, n, lv in skill_rows],
    )


async def get_profile(db: AsyncSession, user_id: Any) -> ProfileResponse:
    return await build_profile_response(db, await _get_profile_row(db, user_id))


async def update_profile(
    db: AsyncSession, user_id: Any, payload: ProfileUpdate
) -> ProfileResponse:
    profile = await _get_profile_row(db, user_id)
    # exclude_unset so an omitted field keeps its value instead of being nulled.
    for field, value in payload.model_dump(exclude_unset=True).items():
        if field == "seniority" and value is not None and value not in SENIORITIES:
            raise AppError(
                "invalid_seniority",
                f"seniority must be one of {sorted(SENIORITIES)}",
                422,
            )
        setattr(profile, field, value)
    await db.commit()
    await db.refresh(profile)
    return await build_profile_response(db, profile)


# ----------------------------------------------------------- child CRUD

async def add_experience(db: AsyncSession, user_id: Any, payload: ExperienceIn) -> ExperienceOut:
    profile = await _get_profile_row(db, user_id)
    row = Experience(profile_id=profile.id, **payload.model_dump())
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return ExperienceOut.model_validate(row)


async def update_experience(
    db: AsyncSession, user_id: Any, item_id: Any, payload: ExperienceIn
) -> ExperienceOut:
    profile = await _get_profile_row(db, user_id)
    row = await db.scalar(
        select(Experience).where(
            Experience.id == item_id, Experience.profile_id == profile.id
        )
    )
    if row is None:
        raise AppError("not_found", "Experience not found.", 404)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    await db.commit()
    await db.refresh(row)
    return ExperienceOut.model_validate(row)


async def _delete_owned(db: AsyncSession, user_id: Any, model: Any, item_id: Any) -> None:
    profile = await _get_profile_row(db, user_id)
    row = await db.scalar(
        select(model).where(model.id == item_id, model.profile_id == profile.id)
    )
    if row is None:
        raise AppError("not_found", f"{model.__name__} not found.", 404)
    await db.delete(row)
    await db.commit()


async def delete_experience(db: AsyncSession, user_id: Any, item_id: Any) -> None:
    await _delete_owned(db, user_id, Experience, item_id)


async def add_project(db: AsyncSession, user_id: Any, payload: ProjectIn) -> ProjectOut:
    profile = await _get_profile_row(db, user_id)
    row = Project(profile_id=profile.id, **payload.model_dump())
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return ProjectOut.model_validate(row)


async def delete_project(db: AsyncSession, user_id: Any, item_id: Any) -> None:
    await _delete_owned(db, user_id, Project, item_id)


async def add_education(db: AsyncSession, user_id: Any, payload: EducationIn) -> EducationOut:
    profile = await _get_profile_row(db, user_id)
    row = Education(profile_id=profile.id, **payload.model_dump())
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return EducationOut.model_validate(row)


async def delete_education(db: AsyncSession, user_id: Any, item_id: Any) -> None:
    await _delete_owned(db, user_id, Education, item_id)


async def _upsert_skill_id(db: AsyncSession, name: str) -> int:
    """Get or create the canonical skill row for a name."""
    clean = name.strip()
    if not clean:
        raise AppError("invalid_skill", "Skill name cannot be empty.", 422)
    stmt = (
        insert(Skill)
        .values(name=clean)
        .on_conflict_do_nothing(index_elements=[Skill.name])
        .returning(Skill.id)
    )
    skill_id = await db.scalar(stmt)
    if skill_id is None:  # already existed, so the insert returned nothing
        skill_id = await db.scalar(select(Skill.id).where(Skill.name == clean))
    return int(skill_id or 0)


async def set_skill(db: AsyncSession, user_id: Any, payload: SkillIn) -> SkillOut:
    profile = await _get_profile_row(db, user_id)
    skill_id = await _upsert_skill_id(db, payload.name)
    await db.execute(
        insert(CandidateSkill)
        .values(profile_id=profile.id, skill_id=skill_id, level=payload.level)
        .on_conflict_do_update(
            index_elements=[CandidateSkill.profile_id, CandidateSkill.skill_id],
            set_={"level": payload.level},
        )
    )
    await db.commit()
    return SkillOut(skill_id=skill_id, name=payload.name.strip(), level=payload.level)


async def delete_skill(db: AsyncSession, user_id: Any, skill_id: int) -> None:
    profile = await _get_profile_row(db, user_id)
    existing = await db.scalar(
        select(CandidateSkill.skill_id).where(
            CandidateSkill.profile_id == profile.id,
            CandidateSkill.skill_id == skill_id,
        )
    )
    if existing is None:
        raise AppError("not_found", "Skill not linked to this profile.", 404)
    await db.execute(
        delete(CandidateSkill).where(
            CandidateSkill.profile_id == profile.id,
            CandidateSkill.skill_id == skill_id,
        )
    )
    await db.commit()


# ------------------------------------------------------------ CV import

_MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "jan", "feb", "mar", "apr", "may", "jun",
            "jul", "aug", "sep", "oct", "nov", "dec",
        ],
        start=1,
    )
}


def _parse_date(value: str | None) -> date | None:
    """Accept the shapes a CV actually uses: 2024-06-01, 2024-06, 2024, June 2024."""
    if not value:
        return None
    raw = value.strip()
    if not raw or raw.lower() in {"present", "current", "now"}:
        return None

    for candidate in (raw, f"{raw}-01", f"{raw}-01-01"):
        try:
            return date.fromisoformat(candidate)
        except ValueError:
            continue

    # "June 2024", "Jun 2024", "June, 2024"
    match = re.match(r"([A-Za-z]{3,9})\.?,?\s+(\d{4})$", raw)
    if match:
        month = _MONTHS.get(match.group(1)[:3].lower())
        if month:
            return date(int(match.group(2)), month, 1)
    return None


def _parse_years(value: float | None) -> Decimal | None:
    if value is None:
        return None
    try:
        years = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    # numeric(4,1) tops out at 999.9; anything beyond is a model hallucination.
    if years < 0 or years > Decimal("99"):
        return None
    return round(years, 1)


def build_cv_prompt(cv_text: str, ask: str) -> str:
    """Wrap CV text as untrusted data (doc 02 rule 3) with one focused ask."""
    return (
        f"{UNTRUSTED_PREAMBLE}\n\n"
        f"{quote_untrusted('cv', cv_text)}\n\n"
        f"{ask}"
    )


# One pass per group of fields. See the note in schemas.py: a single large
# schema silently returned empty lists on this hardware.
_PASSES = (
    ("basics", ExtractedBasics, "Extract the candidate's name, headline, summary, "
     "country, years of experience and seniority."),
    ("skills", ExtractedSkills, "List every skill mentioned in the CV."),
    ("experiences", ExtractedExperiences, "List every role under experiences."),
    ("projects", ExtractedProjects, "List every project under projects."),
    ("educations", ExtractedEducations, "List every qualification under educations."),
)


async def import_cv(
    db: AsyncSession,
    user_id: Any,
    *,
    data: bytes,
    filename: str | None,
    gateway: LLMGateway,
) -> CvUploadResponse:
    """PDF bytes -> text -> structured profile -> rows. Replaces prior CV data."""
    profile = await _get_profile_row(db, user_id)
    parsed = extract_cv_text(data, filename=filename)
    warnings = list(parsed.warnings)

    results: dict[str, Any] = {}
    for name, schema_model, ask in _PASSES:
        try:
            results[name] = await gateway.complete_json(
                Purpose.CV_PARSING,
                build_cv_prompt(parsed.text, ask),
                schema_model,
                system=CV_SYSTEM_PROMPT,
            )
        except LLMError as exc:
            # One failed pass must not lose the other four.
            logger.warning("CV pass %s failed: %s", name, exc)
            warnings.append(f"Could not extract {name} from this CV.")

    basics: ExtractedBasics | None = results.get("basics")
    if basics is not None:
        # Only overwrite when the CV actually said something, so re-uploading a
        # thinner CV cannot wipe details the user typed in.
        if basics.headline:
            profile.headline = basics.headline
        if basics.summary:
            profile.summary = basics.summary
        if basics.location_country:
            profile.location_country = basics.location_country.strip().upper()[:2]
        years = _parse_years(basics.years_experience)
        if years is not None:
            profile.years_experience = years
        if basics.seniority and basics.seniority.lower() in SENIORITIES:
            profile.seniority = basics.seniority.lower()

    # Child rows are a re-import, so replace rather than accumulate duplicates.
    # Only clear a collection whose pass actually succeeded.
    if "experiences" in results:
        await db.execute(delete(Experience).where(Experience.profile_id == profile.id))
    if "projects" in results:
        await db.execute(delete(Project).where(Project.profile_id == profile.id))
    if "educations" in results:
        await db.execute(delete(Education).where(Education.profile_id == profile.id))
    if "skills" in results:
        await db.execute(
            delete(CandidateSkill).where(CandidateSkill.profile_id == profile.id)
        )

    for exp in getattr(results.get("experiences"), "experiences", []):
        if not (exp.title or exp.company):
            continue
        db.add(
            Experience(
                profile_id=profile.id,
                title=exp.title,
                company=exp.company,
                start_date=_parse_date(exp.start_date),
                end_date=_parse_date(exp.end_date),
                bullets=exp.bullets or None,
            )
        )

    for proj in getattr(results.get("projects"), "projects", []):
        if not proj.name:
            continue
        db.add(
            Project(
                profile_id=profile.id,
                name=proj.name,
                description=proj.description,
                tech=proj.tech or None,
                url=proj.url,
            )
        )

    for edu in getattr(results.get("educations"), "educations", []):
        if not (edu.institution or edu.degree):
            continue
        db.add(
            Education(
                profile_id=profile.id,
                institution=edu.institution,
                degree=edu.degree,
                field=edu.field,
                end_year=edu.end_year,
            )
        )

    seen: set[str] = set()
    for raw_skill in getattr(results.get("skills"), "skills", []):
        name_clean = raw_skill.strip()
        key = name_clean.lower()
        if not name_clean or key in seen:
            continue
        seen.add(key)
        skill_id = await _upsert_skill_id(db, name_clean)
        await db.execute(
            insert(CandidateSkill)
            .values(profile_id=profile.id, skill_id=skill_id, level=None)
            .on_conflict_do_nothing(
                index_elements=[CandidateSkill.profile_id, CandidateSkill.skill_id]
            )
        )

    # Embedding is best effort: a profile is still useful without it, and
    # matching does not run until week 3.
    embedding_source = " ".join(
        filter(None, [profile.headline, profile.summary, " ".join(sorted(seen))])
    ).strip()
    if embedding_source:
        try:
            profile.profile_embedding = (await gateway.embed(embedding_source)).vector
        except Exception:  # noqa: BLE001 - never fail an upload over best-effort work
            logger.warning("Could not embed profile %s", profile.id, exc_info=True)
            warnings.append("Profile embedding could not be generated.")

    await db.commit()
    await db.refresh(profile)

    return CvUploadResponse(
        profile=await build_profile_response(db, profile),
        extracted_characters=len(parsed.text),
        pages=parsed.pages,
        model=gateway.model_for(Purpose.CV_PARSING),
        warnings=warnings,
    )
