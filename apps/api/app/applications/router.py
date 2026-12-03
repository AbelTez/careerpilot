"""Application endpoints (doc 05)."""

from __future__ import annotations

import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import Application, ApplicationDocument, ApplicationEvent
from app.applications.service import (
    allowed_next,
    approve,
    can_approve,
    mark_submitted,
    revoke_approval,
    transition,
)
from app.applications.state import ApplicationStatus
from app.automation.guards import is_host_allowed
from app.automation.schemas import (
    AssistEvent,
    AssistSessionResult,
    AssistStartRequest,
    AssistStatusOut,
    AssistStep,
)
from app.automation.service import assist_readiness, start_assist
from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import AuthUser, get_current_user
from app.discovery.models import Company, Job
from app.documents.generate import fact_check
from app.documents.schemas import (
    ApplicationDetailOut,
    ApplicationEventOut,
    ApplicationOut,
    ApproveRequest,
    DocumentOut,
    DocumentUpdate,
    FactOut,
    PrepareResponse,
    StatusChangeRequest,
)
from app.documents.service import (
    application_hash,
    claims_from_markdown,
    current_documents,
    load_facts,
    prepare_documents,
    render_document_pdf,
    store_document,
    unsupported_count,
)
from app.intelligence.models import JobMatch, JobRequirement
from app.llm.gateway import LLMGateway
from app.profiles.models import CandidateProfile

logger = logging.getLogger("careerpilot.applications.router")

router = APIRouter(tags=["applications"])

CurrentUser = Annotated[AuthUser, Depends(get_current_user)]
Db = Annotated[AsyncSession, Depends(get_db)]


async def get_gateway(db: Db) -> LLMGateway:
    return LLMGateway(db=db)


async def _profile(db: AsyncSession, user_id: Any) -> CandidateProfile:
    profile = await db.scalar(
        select(CandidateProfile).where(CandidateProfile.user_id == user_id)
    )
    if profile is None:
        raise AppError("profile_not_found", "Upload your CV first.", 404)
    return profile


async def _owned_application(
    db: AsyncSession, application_id: uuid.UUID, user_id: Any
) -> Application:
    app_row = await db.scalar(
        select(Application).where(
            Application.id == application_id, Application.user_id == user_id
        )
    )
    if app_row is None:
        raise AppError("not_found", "Application not found.", 404)
    return app_row


async def _job_context(
    db: AsyncSession, application: Application
) -> tuple[Job | None, str | None, JobRequirement | None, JobMatch | None]:
    if application.match_id is None:
        return None, None, None, None
    row = (
        await db.execute(
            select(JobMatch, Job, Company.name)
            .join(Job, Job.id == JobMatch.job_id)
            .join(Company, Company.id == Job.company_id, isouter=True)
            .where(JobMatch.id == application.match_id)
        )
    ).first()
    if row is None:
        return None, None, None, None
    match, job, company = row
    requirement = await db.scalar(
        select(JobRequirement).where(JobRequirement.job_id == job.id)
    )
    return job, company, requirement, match


async def _to_out(db: AsyncSession, application: Application) -> ApplicationOut:
    # updated_at carries onupdate=func.now(), so SQLAlchemy expires it after an
    # UPDATE regardless of expire_on_commit: it cannot know the value the server
    # computed. Reading it then triggers sync IO inside the async session and
    # raises MissingGreenlet, which 500s every mutating endpoint here. Refresh
    # it explicitly instead.
    await db.refresh(application)
    job, company, _, match = await _job_context(db, application)
    return ApplicationOut(
        id=application.id,
        match_id=application.match_id,
        status=application.status,
        job_title=job.title if job else None,
        company=company,
        apply_url=job.apply_url if job else None,
        score=match.score if match else None,
        band=match.band if match else None,
        approved_hash=application.approved_hash,
        documents_hash=await application_hash(db, application.id),
        updated_at=application.updated_at,
    )


@router.post(
    "/matches/{match_id}/prepare",
    response_model=PrepareResponse,
    status_code=status.HTTP_201_CREATED,
)
async def prepare_application(
    match_id: uuid.UUID,
    current_user: CurrentUser,
    db: Db,
    gateway: Annotated[LLMGateway, Depends(get_gateway)],
    response: Response,
) -> PrepareResponse:
    """Create an application and generate its documents.

    Runs inline. Doc 05 specifies 202 and an async job; on CPU the generation
    is the slow part either way, and an inline call keeps the demo honest about
    how long it takes.
    """
    profile = await _profile(db, current_user.id)
    row = (
        await db.execute(
            select(JobMatch, Job, Company.name)
            .join(Job, Job.id == JobMatch.job_id)
            .join(Company, Company.id == Job.company_id, isouter=True)
            .where(JobMatch.id == match_id, JobMatch.profile_id == profile.id)
        )
    ).first()
    if row is None:
        raise AppError("not_found", "Match not found.", 404)
    match, job, company = row

    if match.eligibility == "ineligible":
        raise AppError(
            "ineligible",
            "You are not eligible for this role, so no application is prepared.",
            409,
        )

    existing = await db.scalar(
        select(Application).where(Application.match_id == match.id)
    )
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        flagged = await unsupported_count(db, existing.id)
        return PrepareResponse(
            application_id=existing.id,
            status=existing.status,
            message="An application for this match already exists.",
            unsupported_claims=flagged,
        )

    application = Application(
        match_id=match.id,
        user_id=current_user.id,
        status=ApplicationStatus.MATCHED.value,
    )
    db.add(application)
    await db.flush()
    await transition(db, application, ApplicationStatus.PREPARING, actor="user")
    await db.commit()

    requirement = await db.scalar(
        select(JobRequirement).where(JobRequirement.job_id == job.id)
    )
    try:
        _, flagged = await prepare_documents(
            db,
            application=application,
            profile=profile,
            gateway=gateway,
            job_title=job.title,
            company=company,
            required_skills=list(requirement.required_skills or []) if requirement else [],
            nice_skills=list(requirement.nice_skills or []) if requirement else [],
            description=job.description,
        )
    except Exception as exc:  # noqa: BLE001 - record the failure, do not 500 silently
        logger.exception("document generation failed for application %s", application.id)
        await db.rollback()
        application = await _owned_application(db, application.id, current_user.id)
        await transition(
            db, application, ApplicationStatus.FAILED, actor="system", note=str(exc)[:200]
        )
        await db.commit()
        raise AppError(
            "generation_failed",
            "Could not generate the documents. You can retry from the application.",
            502,
        ) from exc

    await transition(db, application, ApplicationStatus.DRAFT_READY, actor="system")
    await db.commit()

    return PrepareResponse(
        application_id=application.id,
        status=application.status,
        message=(
            f"Draft ready with {flagged} claim(s) to review."
            if flagged
            else "Draft ready, every claim is supported."
        ),
        unsupported_claims=flagged,
    )


@router.get("/applications", response_model=list[ApplicationOut])
async def list_applications(
    current_user: CurrentUser,
    db: Db,
    app_status: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ApplicationOut]:
    """Tracker list."""
    stmt = (
        select(Application)
        .where(Application.user_id == current_user.id)
        .order_by(Application.updated_at.desc())
        .limit(limit)
    )
    if app_status:
        stmt = stmt.where(
            Application.status.in_([s.strip() for s in app_status.split(",") if s.strip()])
        )
    rows = (await db.scalars(stmt)).all()
    return [await _to_out(db, row) for row in rows]


@router.get("/applications/{application_id}", response_model=ApplicationDetailOut)
async def get_application(
    application_id: uuid.UUID, current_user: CurrentUser, db: Db
) -> ApplicationDetailOut:
    """Detail with documents, fact check and events."""
    application = await _owned_application(db, application_id, current_user.id)
    base = await _to_out(db, application)
    profile = await _profile(db, current_user.id)

    documents = await current_documents(db, application.id)
    events = list(
        (
            await db.scalars(
                select(ApplicationEvent)
                .where(ApplicationEvent.application_id == application.id)
                .order_by(ApplicationEvent.created_at.desc())
                .limit(50)
            )
        ).all()
    )
    facts = await load_facts(db, profile)
    ok, _ = await can_approve(db, application)

    return ApplicationDetailOut(
        **base.model_dump(),
        documents=[
            DocumentOut(
                id=d.id,
                kind=d.kind,
                content_md=d.content_md,
                version=d.version,
                created_at=d.created_at,
                fact_check=d.fact_check,
                has_pdf=True,
            )
            for d in documents
        ],
        events=[ApplicationEventOut.model_validate(e) for e in events],
        facts=[FactOut(id=f.id, kind=f.kind, text=f.text) for f in facts],
        unsupported_claims=await unsupported_count(db, application.id),
        can_approve=ok,
        allowed_transitions=allowed_next(application.status),
    )


@router.put(
    "/applications/{application_id}/documents/{document_id}",
    response_model=DocumentOut,
)
async def edit_document(
    application_id: uuid.UUID,
    document_id: uuid.UUID,
    payload: DocumentUpdate,
    current_user: CurrentUser,
    db: Db,
    gateway: Annotated[LLMGateway, Depends(get_gateway)],
) -> DocumentOut:
    """Edit a document into a new version, re-checking it and revoking approval."""
    application = await _owned_application(db, application_id, current_user.id)
    existing = await db.scalar(
        select(ApplicationDocument).where(
            ApplicationDocument.id == document_id,
            ApplicationDocument.application_id == application.id,
        )
    )
    if existing is None:
        raise AppError("not_found", "Document not found.", 404)

    profile = await _profile(db, current_user.id)
    facts = await load_facts(db, profile)
    check = await fact_check(
        gateway, claims=claims_from_markdown(payload.content_md), facts=facts
    )
    row = await store_document(
        db,
        application_id=application.id,
        kind=existing.kind,
        content_md=payload.content_md,
        check=check,
    )
    # Doc 02 rule 2: the edit invalidates any approval.
    await revoke_approval(db, application, reason="documents edited")
    await db.commit()

    return DocumentOut(
        id=row.id,
        kind=row.kind,
        content_md=row.content_md,
        version=row.version,
        created_at=row.created_at,
        fact_check=row.fact_check,
        has_pdf=True,
    )


@router.get("/applications/{application_id}/documents/{document_id}/pdf")
async def document_pdf(
    application_id: uuid.UUID,
    document_id: uuid.UUID,
    current_user: CurrentUser,
    db: Db,
) -> Response:
    """Render the document to PDF, with [F#] citations stripped."""
    application = await _owned_application(db, application_id, current_user.id)
    document = await db.scalar(
        select(ApplicationDocument).where(
            ApplicationDocument.id == document_id,
            ApplicationDocument.application_id == application.id,
        )
    )
    if document is None:
        raise AppError("not_found", "Document not found.", 404)

    profile = await _profile(db, current_user.id)
    job, company, _, _ = await _job_context(db, application)
    pdf, renderer = await render_document_pdf(
        db,
        document=document,
        profile=profile,
        job_title=job.title if job else "Application",
        company=company,
    )
    filename = f"{document.kind}-v{document.version}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "X-Renderer": renderer,
        },
    )


@router.post("/applications/{application_id}/request-approval", response_model=ApplicationOut)
async def request_approval(
    application_id: uuid.UUID, current_user: CurrentUser, db: Db
) -> ApplicationOut:
    """DRAFT_READY -> PENDING_APPROVAL."""
    application = await _owned_application(db, application_id, current_user.id)
    await transition(db, application, ApplicationStatus.PENDING_APPROVAL, actor="user")
    await db.commit()
    return await _to_out(db, application)


@router.post("/applications/{application_id}/approve", response_model=ApplicationOut)
async def approve_application(
    application_id: uuid.UUID,
    payload: ApproveRequest,
    current_user: CurrentUser,
    db: Db,
) -> ApplicationOut:
    """PENDING_APPROVAL -> APPROVED, against the hash the user saw."""
    application = await _owned_application(db, application_id, current_user.id)
    await approve(
        db,
        application,
        user_id=current_user.id,
        documents_hash=payload.documents_hash,
        channel=payload.channel,
    )
    await db.commit()
    return await _to_out(db, application)


@router.post("/applications/{application_id}/mark-submitted", response_model=ApplicationOut)
async def mark_application_submitted(
    application_id: uuid.UUID, current_user: CurrentUser, db: Db
) -> ApplicationOut:
    """APPROVED -> SUBMITTED. Idempotent, so a retry is harmless."""
    application = await _owned_application(db, application_id, current_user.id)
    await mark_submitted(db, application, note="user confirmed on the employer site")
    await db.commit()
    return await _to_out(db, application)


@router.get("/applications/{application_id}/assist", response_model=AssistStatusOut)
async def assist_status(
    application_id: uuid.UUID, current_user: CurrentUser, db: Db
) -> AssistStatusOut:
    """Whether the apply assistant may run, and why not (doc 14)."""
    application = await _owned_application(db, application_id, current_user.id)
    ok, reason, url = await assist_readiness(db, application)
    events = list(
        (
            await db.scalars(
                select(ApplicationEvent)
                .where(
                    ApplicationEvent.application_id == application.id,
                    ApplicationEvent.actor == "assist",
                )
                .order_by(ApplicationEvent.created_at.desc())
                .limit(30)
            )
        ).all()
    )
    return AssistStatusOut(
        application_id=application.id,
        can_start=ok,
        reason=reason,
        apply_url=url,
        host_allowed=is_host_allowed(url),
        last_events=[
            AssistEvent(
                step=_step_of(e.note),
                detail=(e.note or "").split(": ", 1)[-1],
                at=e.created_at,
            )
            for e in events
            if _step_of(e.note) is not None
        ],
    )


def _step_of(note: str | None) -> Any:
    """Recover the AssistStep from an event note, or None if it is not one."""
    head = (note or "").split(":", 1)[0].strip()
    try:
        return AssistStep(head)
    except ValueError:
        return None


@router.post("/applications/{application_id}/assist", response_model=AssistSessionResult)
async def start_apply_assist(
    application_id: uuid.UUID,
    payload: AssistStartRequest,
    current_user: CurrentUser,
    db: Db,
) -> AssistSessionResult:
    """Run the supervised apply assistant.

    Runs inline and headed: the user has to be watching for it to mean
    anything (doc 14 rule 3). It never clicks Submit (rule 4).
    """
    application = await _owned_application(db, application_id, current_user.id)
    return await start_assist(
        db,
        application,
        user_id=current_user.id,
        headless=True if payload.dry_run else None,
    )


@router.post("/applications/{application_id}/status", response_model=ApplicationOut)
async def change_status(
    application_id: uuid.UUID,
    payload: StatusChangeRequest,
    current_user: CurrentUser,
    db: Db,
) -> ApplicationOut:
    """Move to INTERVIEW, OFFER, REJECTED or CANCELLED."""
    application = await _owned_application(db, application_id, current_user.id)
    await transition(db, application, payload.status, actor="user", note=payload.note)
    await db.commit()
    return await _to_out(db, application)
