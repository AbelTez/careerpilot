"""Wiring an assist session to an application (doc 14)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import Application
from app.applications.service import record_event
from app.automation.assistant import AssistContext, run_assist_session
from app.automation.fields import profile_values
from app.automation.guards import check_can_start, is_host_allowed
from app.automation.schemas import AssistSessionResult, AssistStep
from app.core.errors import AppError
from app.discovery.models import Job
from app.documents.service import application_hash, current_documents, render_document_pdf
from app.intelligence.models import JobMatch
from app.profiles.models import CandidateProfile, User

logger = logging.getLogger("careerpilot.assist.service")

ASSIST_DIR = Path("/tmp/careerpilot-assist")


async def apply_url_for(db: AsyncSession, application: Application) -> str | None:
    if application.match_id is None:
        return None
    return await db.scalar(
        select(Job.apply_url)
        .join(JobMatch, JobMatch.job_id == Job.id)
        .where(JobMatch.id == application.match_id)
    )


async def assist_readiness(
    db: AsyncSession, application: Application
) -> tuple[bool, str | None, str | None]:
    """(can_start, reason, apply_url) without launching anything."""
    url = await apply_url_for(db, application)
    current = await application_hash(db, application.id)
    ok, reason = check_can_start(application, apply_url=url, current_hash=current)
    return ok, reason, url


async def build_context(
    db: AsyncSession, application: Application, *, user_id: Any
) -> AssistContext:
    """Collect what the session may use: approved documents and the profile."""
    url = await apply_url_for(db, application)
    if url is None:
        raise AppError("no_apply_url", "This application has no apply URL.", 409)

    profile = await db.scalar(
        select(CandidateProfile).where(CandidateProfile.user_id == user_id)
    )
    user = await db.get(User, user_id)
    if profile is None or user is None:
        raise AppError("profile_not_found", "Profile not found.", 404)

    # Render the approved documents to disk so Playwright can attach them.
    workdir = ASSIST_DIR / str(application.id)
    workdir.mkdir(parents=True, exist_ok=True)
    resume_path: Path | None = None
    cover_path: Path | None = None

    job_title = "Application"
    company: str | None = None
    if application.match_id is not None:
        row = (
            await db.execute(
                select(Job.title).join(JobMatch, JobMatch.job_id == Job.id)
                .where(JobMatch.id == application.match_id)
            )
        ).first()
        if row:
            job_title = row[0]

    for document in await current_documents(db, application.id):
        pdf, _ = await render_document_pdf(
            db,
            document=document,
            profile=profile,
            job_title=job_title,
            company=company,
        )
        path = workdir / f"{document.kind}-v{document.version}.pdf"
        path.write_bytes(pdf)
        if document.kind == "cv":
            resume_path = path
        else:
            cover_path = path

    return AssistContext(
        application_id=application.id,
        apply_url=url,
        values=profile_values(
            full_name=user.full_name or user.email.split("@")[0],
            email=user.email,
            phone=profile.phone,
            location=profile.location_country,
            links=profile.links or {},
        ),
        resume_path=resume_path,
        cover_letter_path=cover_path,
        # Doc 14: only answers the user already approved. Never invented here.
        approved_answers={
            str(k): str(v) for k, v in (profile.approved_answers or {}).items()
        },
        trace_dir=workdir / "traces",
    )


async def record_session(
    db: AsyncSession, application: Application, result: AssistSessionResult
) -> None:
    """Mirror the session into application_events (doc 14 rule 7)."""
    for filled in result.filled:
        await record_event(
            db,
            application_id=application.id,
            from_status=application.status,
            to_status=application.status,
            actor="assist",
            note=f"{AssistStep.FIELD_FILLED.value}: {filled.label}",
        )
    for kind in result.uploaded:
        await record_event(
            db,
            application_id=application.id,
            from_status=application.status,
            to_status=application.status,
            actor="assist",
            note=f"{AssistStep.FILE_UPLOADED.value}: {kind}",
        )
    for reason in result.pause_reasons:
        await record_event(
            db,
            application_id=application.id,
            from_status=application.status,
            to_status=application.status,
            actor="assist",
            note=f"{AssistStep.PAUSED.value}: {reason.value}",
        )
    await record_event(
        db,
        application_id=application.id,
        from_status=application.status,
        to_status=application.status,
        actor="assist",
        note=f"{AssistStep.HANDOVER.value}: {result.message}"[:280],
    )
    await db.commit()


async def start_assist(
    db: AsyncSession,
    application: Application,
    *,
    user_id: Any,
    headless: bool | None = None,
) -> AssistSessionResult:
    """Check the guards, run a session, record it."""
    ok, reason, _ = await assist_readiness(db, application)
    if not ok:
        raise AppError("assist_blocked", reason or "The assistant cannot start.", 409)

    ctx = await build_context(db, application, user_id=user_id)
    if not is_host_allowed(ctx.apply_url):
        raise AppError("host_not_allowed", "That host is not allow-listed.", 409)

    result = await run_assist_session(ctx, headless=headless)
    await record_session(db, application, result)
    return result
