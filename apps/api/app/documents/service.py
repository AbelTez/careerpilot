"""Document preparation and the approval hash (docs 05 and 06)."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import Application, ApplicationDocument
from app.documents.facts import Fact, build_facts, strip_citations
from app.documents.generate import fact_check, generate_cover_letter, generate_cv
from app.documents.render import render_cover_letter_pdf, render_cv_pdf
from app.documents.schemas import FactCheckResult
from app.llm.gateway import LLMGateway
from app.profiles.models import (
    CandidateProfile,
    CandidateSkill,
    Education,
    Experience,
    Project,
    Skill,
    User,
)

logger = logging.getLogger("careerpilot.documents.service")

CV = "cv"
COVER_LETTER = "cover_letter"


async def load_facts(db: AsyncSession, profile: CandidateProfile) -> list[Fact]:
    """Build F1..Fn from the stored profile."""
    experiences = list(
        (
            await db.scalars(
                select(Experience)
                .where(Experience.profile_id == profile.id)
                .order_by(Experience.start_date.desc().nullslast())
            )
        ).all()
    )
    projects = list(
        (await db.scalars(select(Project).where(Project.profile_id == profile.id))).all()
    )
    educations = list(
        (
            await db.scalars(
                select(Education)
                .where(Education.profile_id == profile.id)
                .order_by(Education.end_year.desc().nullslast())
            )
        ).all()
    )
    skills = list(
        (
            await db.scalars(
                select(Skill.name)
                .join(CandidateSkill, CandidateSkill.skill_id == Skill.id)
                .where(CandidateSkill.profile_id == profile.id)
                .order_by(Skill.name)
            )
        ).all()
    )
    return build_facts(
        profile,
        experiences=experiences,
        projects=projects,
        educations=educations,
        skills=skills,
    )


def cv_to_markdown(cv: Any) -> str:
    """Store the generated CV as markdown, citations intact."""
    parts: list[str] = []
    if cv.headline:
        parts.append(f"# {cv.headline}")
    if cv.summary:
        parts.append(cv.summary)
    if cv.experience_bullets:
        parts.append("## Experience")
        parts.extend(f"- {b}" for b in cv.experience_bullets)
    if cv.project_bullets:
        parts.append("## Projects")
        parts.extend(f"- {b}" for b in cv.project_bullets)
    if cv.skills:
        parts.append("## Skills")
        parts.append(", ".join(cv.skills))
    return "\n\n".join(parts).strip()


def cover_letter_to_markdown(letter: Any) -> str:
    return "\n\n".join(p.strip() for p in letter.paragraphs if p.strip())


def claims_from_markdown(markdown: str) -> list[str]:
    """Every bullet and paragraph that asserts something about the candidate.

    Headings and the skills line are excluded: a heading makes no claim, and
    the skills list is checked as a whole rather than word by word.
    """
    claims: list[str] = []
    for raw in markdown.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        text = line[2:].strip() if line.startswith("- ") else line
        if len(text) < 15:
            continue
        claims.append(text)
    return claims


def documents_hash(documents: list[ApplicationDocument]) -> str:
    """sha256 over the current document versions (doc 05).

    Ordered by kind so the hash does not depend on row order, and it includes
    the version number: an edit changes the hash, which is what invalidates an
    approval (doc 02 rule 2).
    """
    payload = "\n--\n".join(
        f"{d.kind}:{d.version}:{d.content_md or ''}"
        for d in sorted(documents, key=lambda d: (d.kind, d.version))
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def current_documents(
    db: AsyncSession, application_id: Any
) -> list[ApplicationDocument]:
    """The latest version of each document kind for an application."""
    rows = list(
        (
            await db.scalars(
                select(ApplicationDocument)
                .where(ApplicationDocument.application_id == application_id)
                .order_by(ApplicationDocument.kind, ApplicationDocument.version.desc())
            )
        ).all()
    )
    latest: dict[str, ApplicationDocument] = {}
    for row in rows:
        latest.setdefault(row.kind, row)
    return list(latest.values())


async def application_hash(db: AsyncSession, application_id: Any) -> str:
    return documents_hash(await current_documents(db, application_id))


async def unsupported_count(db: AsyncSession, application_id: Any) -> int:
    """How many claims are still flagged across the current documents."""
    total = 0
    for doc in await current_documents(db, application_id):
        check = doc.fact_check or {}
        total += sum(
            1 for c in check.get("claims", []) if c.get("verdict") != "supported"
        )
    return total


async def _next_version(db: AsyncSession, application_id: Any, kind: str) -> int:
    current = await db.scalar(
        select(ApplicationDocument.version)
        .where(
            ApplicationDocument.application_id == application_id,
            ApplicationDocument.kind == kind,
        )
        .order_by(ApplicationDocument.version.desc())
        .limit(1)
    )
    return int(current or 0) + 1


async def store_document(
    db: AsyncSession,
    *,
    application_id: Any,
    kind: str,
    content_md: str,
    check: FactCheckResult | None,
) -> ApplicationDocument:
    """Write a new version. Versions are append-only, so edits are auditable."""
    row = ApplicationDocument(
        application_id=application_id,
        kind=kind,
        content_md=content_md,
        fact_check=check.model_dump() if check else None,
        version=await _next_version(db, application_id, kind),
    )
    db.add(row)
    await db.flush()
    return row


async def prepare_documents(
    db: AsyncSession,
    *,
    application: Application,
    profile: CandidateProfile,
    gateway: LLMGateway,
    job_title: str,
    company: str | None,
    required_skills: list[str],
    nice_skills: list[str],
    description: str | None = None,
) -> tuple[list[ApplicationDocument], int]:
    """Generate the CV and cover letter, fact-check both, store both.

    Returns (documents, unsupported_claim_count).
    """
    facts = await load_facts(db, profile)
    if not facts:
        raise ValueError("profile has no verified facts to write from")

    cv = await generate_cv(
        gateway,
        facts=facts,
        job_title=job_title,
        company=company,
        required_skills=required_skills,
        nice_skills=nice_skills,
        description=description,
    )
    cv_md = cv_to_markdown(cv)
    cv_check = await fact_check(gateway, claims=claims_from_markdown(cv_md), facts=facts)
    cv_doc = await store_document(
        db, application_id=application.id, kind=CV, content_md=cv_md, check=cv_check
    )

    letter = await generate_cover_letter(
        gateway,
        facts=facts,
        job_title=job_title,
        company=company,
        required_skills=required_skills,
        description=description,
    )
    letter_md = cover_letter_to_markdown(letter)
    letter_check = await fact_check(
        gateway, claims=claims_from_markdown(letter_md), facts=facts
    )
    letter_doc = await store_document(
        db,
        application_id=application.id,
        kind=COVER_LETTER,
        content_md=letter_md,
        check=letter_check,
    )

    flagged = len(cv_check.unsupported) + len(letter_check.unsupported)
    return [cv_doc, letter_doc], flagged


async def render_document_pdf(
    db: AsyncSession,
    *,
    document: ApplicationDocument,
    profile: CandidateProfile,
    job_title: str,
    company: str | None,
) -> tuple[bytes, str]:
    """Render a stored document to PDF, citations stripped (doc 06)."""
    user = await db.scalar(select(User).where(User.id == profile.user_id))
    name = (user.full_name if user else None) or (
        user.email.split("@")[0] if user else "Candidate"
    )
    contact_bits = [profile.location_country, user.email if user else None]
    contact = " · ".join(b for b in contact_bits if b)
    markdown = strip_citations(document.content_md or "")

    if document.kind == CV:
        return render_cv_pdf(
            {
                "name": name,
                "headline": profile.headline or "",
                "contact": contact,
                "summary": _section_text(markdown),
                "experience_bullets": _section_bullets(markdown, "Experience"),
                "project_bullets": _section_bullets(markdown, "Projects"),
                "educations": [],
                "skills": _skills_line(markdown),
            }
        )
    return render_cover_letter_pdf(
        {
            "name": name,
            "headline": profile.headline or "",
            "contact": contact,
            "company": company,
            "job_title": job_title,
            "paragraphs": [p for p in markdown.split("\n\n") if p.strip()],
        }
    )


def _section_text(markdown: str) -> str:
    """Everything before the first subsection heading."""
    out: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("## "):
            break
        if line.startswith("# ") or not line.strip():
            continue
        out.append(line.strip())
    return " ".join(out)


def _section_bullets(markdown: str, heading: str) -> list[str]:
    bullets: list[str] = []
    inside = False
    for line in markdown.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip().lower() == heading.lower()
            continue
        if inside and line.strip().startswith("- "):
            bullets.append(line.strip()[2:].strip())
    return bullets


def _skills_line(markdown: str) -> list[str]:
    inside = False
    for line in markdown.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip().lower() == "skills"
            continue
        if inside and line.strip():
            return [s.strip() for s in line.split(",") if s.strip()]
    return []
