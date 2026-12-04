"""Application lifecycle: state machine, approvals, events (docs 02 and 05).

The non-negotiable rules from doc 02 live here, not in the UI:

  1. Approval is enforced by the API. PENDING_APPROVAL -> SUBMITTED directly is
     impossible, because the transition table does not contain it.
  2. Editing anything after approval invalidates it. The approved document hash
     is stored, and an edit bumps a document version, which changes the hash.
  5. Documents only contain verified facts, so approval is refused while any
     claim is still flagged.

Every status change writes an application_events row (doc 04).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import Application, ApplicationEvent, Approval
from app.applications.state import (
    ALLOWED_TRANSITIONS,
    ApplicationStatus,
    InvalidTransitionError,
    assert_valid_transition,
)
from app.core.errors import AppError
from app.documents.service import application_hash, unsupported_count
from app.integrations.events import EventName, emit

logger = logging.getLogger("careerpilot.applications")


async def record_event(
    db: AsyncSession,
    *,
    application_id: Any,
    from_status: str | None,
    to_status: str | None,
    actor: str,
    note: str | None = None,
) -> None:
    db.add(
        ApplicationEvent(
            application_id=application_id,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            note=note,
        )
    )


async def transition(
    db: AsyncSession,
    application: Application,
    target: str | ApplicationStatus,
    *,
    actor: str = "user",
    note: str | None = None,
) -> Application:
    """Move an application, or refuse with a 409 explaining why."""
    try:
        new_status = assert_valid_transition(application.status, target)
    except InvalidTransitionError as exc:
        raise AppError("invalid_transition", str(exc), 409) from exc
    except ValueError as exc:
        raise AppError("unknown_status", f"Unknown status: {target}", 422) from exc

    previous = application.status
    application.status = new_status.value
    await record_event(
        db,
        application_id=application.id,
        from_status=previous,
        to_status=new_status.value,
        actor=actor,
        note=note,
    )
    await db.flush()

    if new_status in OUTCOME_STATUSES:
        await emit(
            EventName.OUTCOME_RECORDED,
            {
                "application_id": str(application.id),
                "outcome": new_status.value,
                "note": note,
            },
        )
    return application


OUTCOME_STATUSES = {
    ApplicationStatus.INTERVIEW,
    ApplicationStatus.OFFER,
    ApplicationStatus.REJECTED,
}


def allowed_next(status: str) -> list[str]:
    try:
        current = ApplicationStatus(status)
    except ValueError:
        return []
    return sorted(s.value for s in ALLOWED_TRANSITIONS[current])


async def revoke_approval(
    db: AsyncSession, application: Application, *, reason: str
) -> None:
    """Doc 02 rule 2: editing after approval invalidates it."""
    if application.approved_hash is None and application.status != ApplicationStatus.APPROVED:
        return

    now = datetime.now(UTC)
    approvals = (
        await db.scalars(
            select(Approval).where(
                Approval.application_id == application.id, Approval.revoked_at.is_(None)
            )
        )
    ).all()
    for approval in approvals:
        approval.revoked_at = now

    application.approved_hash = None
    if application.status == ApplicationStatus.APPROVED:
        await transition(
            db, application, ApplicationStatus.DRAFT_READY, actor="system", note=reason
        )
    else:
        await record_event(
            db,
            application_id=application.id,
            from_status=application.status,
            to_status=application.status,
            actor="system",
            note=reason,
        )
    await db.flush()


async def can_approve(db: AsyncSession, application: Application) -> tuple[bool, str | None]:
    """Whether approval would succeed, and the reason if not."""
    if application.status != ApplicationStatus.PENDING_APPROVAL:
        return False, (
            f"Application is {application.status}, not PENDING_APPROVAL."
        )
    flagged = await unsupported_count(db, application.id)
    if flagged:
        # Doc 06: the user must accept or remove unsupported claims first. This
        # is the fact check having teeth rather than being advisory.
        return False, (
            f"{flagged} claim{'s' if flagged != 1 else ''} are still unverified. "
            "Edit or remove them before approving."
        )
    return True, None


async def approve(
    db: AsyncSession,
    application: Application,
    *,
    user_id: Any,
    documents_hash: str,
    channel: str = "web",
) -> Approval:
    """Doc 05's approval check, in the order it specifies."""
    ok, reason = await can_approve(db, application)
    if not ok:
        code = (
            "unverified_claims"
            if reason and "unverified" in reason
            else "invalid_transition"
        )
        raise AppError(code, reason or "Cannot approve.", 409)

    current = await application_hash(db, application.id)
    if documents_hash != current:
        # The documents changed after the user looked at them.
        raise AppError(
            "stale_documents",
            "The documents changed since you reviewed them. Reload and approve again.",
            409,
        )

    await transition(
        db, application, ApplicationStatus.APPROVED, actor="user", note=f"via {channel}"
    )
    application.approved_hash = current
    approval = Approval(
        application_id=application.id,
        user_id=user_id,
        documents_hash=current,
        channel=channel,
    )
    db.add(approval)
    await db.flush()

    await emit(
        EventName.APPLICATION_APPROVED,
        {
            "application_id": str(application.id),
            "channel": channel,
            # The hash, not the documents: n8n never sees CV text (doc 15).
            "documents_hash": current,
        },
    )
    return approval


async def mark_submitted(
    db: AsyncSession, application: Application, *, note: str | None = None
) -> Application:
    """APPROVED -> SUBMITTED, and only from APPROVED.

    The user submits on the employer's own site; this records that they did.
    Re-marking an already-submitted application is a no-op so a retried request
    is harmless.
    """
    if application.status == ApplicationStatus.SUBMITTED:
        return application

    if application.status != ApplicationStatus.APPROVED:
        raise AppError(
            "not_approved",
            f"Application is {application.status}. Approve it before marking it submitted.",
            409,
        )
    if application.approved_hash is None:
        raise AppError(
            "approval_revoked",
            "The approval was invalidated by an edit. Approve the current documents again.",
            409,
        )
    current = await application_hash(db, application.id)
    if current != application.approved_hash:
        raise AppError(
            "stale_documents",
            "The documents changed after approval. Approve the current version first.",
            409,
        )
    result = await transition(
        db, application, ApplicationStatus.SUBMITTED, actor="user", note=note
    )
    await emit(
        EventName.APPLICATION_SUBMITTED, {"application_id": str(application.id)}
    )
    return result
