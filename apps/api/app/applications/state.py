"""Single source of truth for allowed application state machine transitions."""

from enum import StrEnum


class ApplicationStatus(StrEnum):
    MATCHED = "MATCHED"
    PREPARING = "PREPARING"
    DRAFT_READY = "DRAFT_READY"
    FAILED = "FAILED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    SUBMITTED = "SUBMITTED"
    INTERVIEW = "INTERVIEW"
    OFFER = "OFFER"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


ALLOWED_TRANSITIONS: dict[ApplicationStatus, set[ApplicationStatus]] = {
    ApplicationStatus.MATCHED: {ApplicationStatus.PREPARING, ApplicationStatus.CANCELLED},
    ApplicationStatus.PREPARING: {ApplicationStatus.DRAFT_READY, ApplicationStatus.FAILED},
    ApplicationStatus.FAILED: {ApplicationStatus.PREPARING, ApplicationStatus.CANCELLED},
    ApplicationStatus.DRAFT_READY: {
        ApplicationStatus.PENDING_APPROVAL,
        ApplicationStatus.PREPARING,
        ApplicationStatus.CANCELLED,
    },
    ApplicationStatus.PENDING_APPROVAL: {
        ApplicationStatus.APPROVED,
        ApplicationStatus.DRAFT_READY,
        ApplicationStatus.CANCELLED,
    },
    ApplicationStatus.APPROVED: {
        ApplicationStatus.SUBMITTED,
        ApplicationStatus.DRAFT_READY,
        ApplicationStatus.CANCELLED,
    },
    ApplicationStatus.SUBMITTED: {ApplicationStatus.INTERVIEW, ApplicationStatus.REJECTED},
    ApplicationStatus.INTERVIEW: {ApplicationStatus.OFFER, ApplicationStatus.REJECTED},
    ApplicationStatus.OFFER: set(),
    ApplicationStatus.REJECTED: set(),
    ApplicationStatus.CANCELLED: set(),
}


class InvalidTransitionError(ValueError):
    """Raised when an application attempts an illegal status change."""


def assert_valid_transition(
    from_status: str | ApplicationStatus, to_status: str | ApplicationStatus
) -> ApplicationStatus:
    """Validate and return the target ApplicationStatus, or raise InvalidTransitionError."""
    current = ApplicationStatus(from_status)
    target = ApplicationStatus(to_status)
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransitionError(
            f"Illegal application transition: {current.value} -> {target.value}"
        )
    return target
