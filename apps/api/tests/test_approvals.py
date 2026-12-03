"""The approval rules (doc 02 non-negotiables 1, 2 and 5).

These are the rules the whole "human in the loop is a feature" claim rests on,
so each one gets a test that fails loudly if it is ever relaxed.
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import Application, ApplicationEvent, Approval
from app.applications.service import (
    allowed_next,
    approve,
    can_approve,
    mark_submitted,
    revoke_approval,
    transition,
)
from app.applications.state import ALLOWED_TRANSITIONS, ApplicationStatus
from app.core.errors import AppError
from app.core.security import AuthUser
from app.documents.schemas import Claim, FactCheckResult
from app.documents.service import application_hash, store_document
from app.profiles.models import CandidateProfile
from app.profiles.service import get_or_provision_me

CLEAN = FactCheckResult(
    claims=[
        Claim(text="Built FastAPI services [F1].", facts=["F1"], verdict="supported")
    ]
)
FLAGGED = FactCheckResult(
    claims=[
        Claim(text="Led a team of twelve [F1].", facts=["F1"], verdict="unsupported")
    ]
)


@pytest_asyncio.fixture
async def setup(db: AsyncSession) -> tuple[Application, AuthUser]:
    auth = AuthUser(id=uuid.uuid4(), email=f"a-{uuid.uuid4().hex[:6]}@example.com")
    await get_or_provision_me(db, auth)
    profile = await db.scalar(
        select(CandidateProfile).where(CandidateProfile.user_id == auth.id)
    )
    assert profile is not None
    application = Application(user_id=auth.id, status=ApplicationStatus.MATCHED.value)
    db.add(application)
    await db.flush()
    await db.commit()
    return application, auth


async def _ready_for_approval(
    db: AsyncSession, application: Application, *, check: FactCheckResult = CLEAN
) -> str:
    """Walk an application to PENDING_APPROVAL with documents, return its hash."""
    await store_document(
        db, application_id=application.id, kind="cv", content_md="# CV\n\nBody [F1].", check=check
    )
    await store_document(
        db,
        application_id=application.id,
        kind="cover_letter",
        content_md="Letter body [F1].",
        check=check,
    )
    await transition(db, application, ApplicationStatus.PREPARING)
    await transition(db, application, ApplicationStatus.DRAFT_READY)
    await transition(db, application, ApplicationStatus.PENDING_APPROVAL)
    await db.commit()
    return await application_hash(db, application.id)


# -- rule 1: the API enforces approval ------------------------------------

def test_pending_approval_cannot_jump_straight_to_submitted() -> None:
    """Doc 02 rule 1, asserted on the table itself."""
    assert (
        ApplicationStatus.SUBMITTED
        not in ALLOWED_TRANSITIONS[ApplicationStatus.PENDING_APPROVAL]
    )
    assert ApplicationStatus.SUBMITTED in ALLOWED_TRANSITIONS[ApplicationStatus.APPROVED]


async def test_the_api_refuses_the_illegal_jump(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    application, _ = setup
    await _ready_for_approval(db, application)
    with pytest.raises(AppError) as exc:
        await transition(db, application, ApplicationStatus.SUBMITTED)
    assert exc.value.status_code == 409
    assert exc.value.code == "invalid_transition"


async def test_marking_submitted_without_approval_is_refused(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    application, _ = setup
    await _ready_for_approval(db, application)
    with pytest.raises(AppError) as exc:
        await mark_submitted(db, application)
    assert exc.value.code == "not_approved"


async def test_every_transition_writes_an_event(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    """Doc 04: every change writes an application_events row."""
    application, _ = setup
    await _ready_for_approval(db, application)
    events = (
        await db.scalars(
            select(ApplicationEvent).where(
                ApplicationEvent.application_id == application.id
            )
        )
    ).all()
    assert len(events) >= 3
    assert {e.to_status for e in events} >= {"PREPARING", "DRAFT_READY", "PENDING_APPROVAL"}
    assert all(e.actor for e in events)


def test_terminal_states_allow_nothing_further() -> None:
    for terminal in (
        ApplicationStatus.OFFER,
        ApplicationStatus.REJECTED,
        ApplicationStatus.CANCELLED,
    ):
        assert allowed_next(terminal.value) == []


# -- rule 5: no approval while claims are flagged -------------------------

async def test_approval_is_blocked_while_a_claim_is_unverified(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    """Doc 06: the user must resolve unsupported claims first."""
    application, auth = setup
    digest = await _ready_for_approval(db, application, check=FLAGGED)

    ok, reason = await can_approve(db, application)
    assert not ok
    assert reason is not None and "unverified" in reason

    with pytest.raises(AppError) as exc:
        await approve(db, application, user_id=auth.id, documents_hash=digest)
    assert exc.value.status_code == 409
    assert exc.value.code == "unverified_claims"
    assert application.status == ApplicationStatus.PENDING_APPROVAL


async def test_approval_succeeds_once_every_claim_is_supported(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    application, auth = setup
    digest = await _ready_for_approval(db, application)

    ok, reason = await can_approve(db, application)
    assert ok and reason is None

    approval = await approve(db, application, user_id=auth.id, documents_hash=digest)
    await db.commit()

    assert application.status == ApplicationStatus.APPROVED
    assert application.approved_hash == digest
    assert approval.documents_hash == digest
    assert approval.revoked_at is None


# -- the hash check --------------------------------------------------------

async def test_approving_with_a_stale_hash_is_refused(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    """Doc 05: if the documents changed, the hashes differ and approval fails."""
    application, auth = setup
    stale = await _ready_for_approval(db, application)

    # The document changes after the user looked at it.
    await store_document(
        db,
        application_id=application.id,
        kind="cv",
        content_md="# CV\n\nEdited body [F1].",
        check=CLEAN,
    )
    await db.commit()

    with pytest.raises(AppError) as exc:
        await approve(db, application, user_id=auth.id, documents_hash=stale)
    assert exc.value.status_code == 409
    assert exc.value.code == "stale_documents"
    assert application.status == ApplicationStatus.PENDING_APPROVAL


async def test_approving_with_the_current_hash_then_succeeds(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    application, auth = setup
    await _ready_for_approval(db, application)
    await store_document(
        db, application_id=application.id, kind="cv", content_md="# CV\n\nEdited [F1].", check=CLEAN
    )
    await db.commit()

    fresh = await application_hash(db, application.id)
    await approve(db, application, user_id=auth.id, documents_hash=fresh)
    await db.commit()
    assert application.status == ApplicationStatus.APPROVED


# -- rule 2: an edit invalidates approval ---------------------------------

async def test_editing_after_approval_revokes_it(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    """Doc 02 rule 2, the whole reason the hash is stored."""
    application, auth = setup
    digest = await _ready_for_approval(db, application)
    await approve(db, application, user_id=auth.id, documents_hash=digest)
    await db.commit()
    assert application.status == ApplicationStatus.APPROVED

    await store_document(
        db,
        application_id=application.id,
        kind="cv",
        content_md="# CV\n\nSneaky edit [F1].",
        check=CLEAN,
    )
    await revoke_approval(db, application, reason="documents edited")
    await db.commit()

    assert application.status == ApplicationStatus.DRAFT_READY
    assert application.approved_hash is None
    revoked = (
        await db.scalars(
            select(Approval).where(Approval.application_id == application.id)
        )
    ).all()
    assert all(a.revoked_at is not None for a in revoked)


async def test_a_revoked_approval_blocks_marking_submitted(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    application, auth = setup
    digest = await _ready_for_approval(db, application)
    await approve(db, application, user_id=auth.id, documents_hash=digest)
    await db.commit()

    await store_document(
        db, application_id=application.id, kind="cv", content_md="# CV\n\nEdited [F1].", check=CLEAN
    )
    await revoke_approval(db, application, reason="documents edited")
    await db.commit()

    with pytest.raises(AppError) as exc:
        await mark_submitted(db, application)
    assert exc.value.code == "not_approved"


async def test_the_revocation_is_recorded_in_the_event_log(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    application, auth = setup
    digest = await _ready_for_approval(db, application)
    await approve(db, application, user_id=auth.id, documents_hash=digest)
    await revoke_approval(db, application, reason="documents edited")
    await db.commit()

    notes = [
        e.note
        for e in (
            await db.scalars(
                select(ApplicationEvent).where(
                    ApplicationEvent.application_id == application.id
                )
            )
        ).all()
    ]
    assert any(n and "edited" in n for n in notes)


# -- submission ------------------------------------------------------------

async def test_marking_submitted_works_after_approval(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    application, auth = setup
    digest = await _ready_for_approval(db, application)
    await approve(db, application, user_id=auth.id, documents_hash=digest)
    await mark_submitted(db, application)
    await db.commit()
    assert application.status == ApplicationStatus.SUBMITTED


async def test_marking_submitted_twice_is_harmless(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    """A retried request must not error or duplicate events."""
    application, auth = setup
    digest = await _ready_for_approval(db, application)
    await approve(db, application, user_id=auth.id, documents_hash=digest)
    await mark_submitted(db, application)
    await db.commit()
    before = await db.scalar(
        select(func.count())
        .select_from(ApplicationEvent)
        .where(ApplicationEvent.application_id == application.id)
    )

    await mark_submitted(db, application)
    await db.commit()
    after = await db.scalar(
        select(func.count())
        .select_from(ApplicationEvent)
        .where(ApplicationEvent.application_id == application.id)
    )
    assert application.status == ApplicationStatus.SUBMITTED
    assert before == after


async def test_submitted_can_progress_to_interview_then_offer(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    application, auth = setup
    digest = await _ready_for_approval(db, application)
    await approve(db, application, user_id=auth.id, documents_hash=digest)
    await mark_submitted(db, application)
    await transition(db, application, ApplicationStatus.INTERVIEW)
    await transition(db, application, ApplicationStatus.OFFER)
    await db.commit()
    assert application.status == ApplicationStatus.OFFER


async def test_an_unknown_status_is_rejected_with_422(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    application, _ = setup
    with pytest.raises(AppError) as exc:
        await transition(db, application, "TELEPORTED")
    assert exc.value.status_code == 422
    assert exc.value.code == "unknown_status"


async def test_reading_updated_at_after_a_transition_does_not_need_sync_io(
    db: AsyncSession, setup: tuple[Application, AuthUser]
) -> None:
    """Regression: MissingGreenlet on every mutating application endpoint.

    Application.updated_at has onupdate=func.now(), so SQLAlchemy expires it
    after an UPDATE even with expire_on_commit=False, because it cannot know
    the value the server computed. Touching it then attempted sync IO inside
    the async session. The router refreshes explicitly; this asserts the
    attribute is readable after a commit.
    """
    application, _ = setup
    await transition(db, application, ApplicationStatus.PREPARING)
    await db.commit()

    await db.refresh(application)
    assert application.updated_at is not None
    assert application.status == ApplicationStatus.PREPARING
