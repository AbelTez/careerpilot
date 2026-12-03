"""Apply-assistant DTOs (doc 14)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class AssistStep(StrEnum):
    """What the assistant did, mirrored into application_events."""

    OPENED = "ASSIST_OPENED"
    FIELD_FILLED = "ASSIST_FIELD_FILLED"
    FILE_UPLOADED = "ASSIST_FILE_UPLOADED"
    QUESTION_ANSWERED = "ASSIST_QUESTION_ANSWERED"
    PAUSED = "ASSIST_PAUSED"
    HANDOVER = "ASSIST_HANDOVER"
    FAILED = "ASSIST_FAILED"


class AssistOutcome(StrEnum):
    HANDOVER = "handover"  # the normal, successful ending
    BLOCKED = "blocked"  # a guard refused to start
    FAILED = "failed"


class PauseReason(StrEnum):
    """Doc 14 rule 5: the situations that stop the assistant."""

    CAPTCHA = "captcha"
    LOGIN_WALL = "login_wall"
    UPLOAD_FAILED = "upload_failed"
    UNKNOWN_QUESTION = "unknown_question"
    READY_FOR_SUBMIT = "ready_for_submit"


class AssistEvent(BaseModel):
    step: AssistStep
    detail: str
    at: datetime


class FilledField(BaseModel):
    label: str
    selector: str | None = None
    value_preview: str = Field(description="Truncated; never a password")


class UnansweredQuestion(BaseModel):
    label: str
    reason: str


class AssistSessionResult(BaseModel):
    """What one supervised session did."""

    application_id: uuid.UUID
    outcome: AssistOutcome
    url: str | None = None
    filled: list[FilledField] = Field(default_factory=list)
    uploaded: list[str] = Field(default_factory=list)
    unanswered: list[UnansweredQuestion] = Field(default_factory=list)
    pause_reasons: list[PauseReason] = Field(default_factory=list)
    message: str = ""
    trace_path: str | None = None
    # Doc 14 rule 4: the assistant never clicks the final Submit.
    submitted: bool = False


class AssistStartRequest(BaseModel):
    dry_run: bool = Field(
        default=False,
        description="Run headless without opening a window. For tests only.",
    )


class AssistStatusOut(BaseModel):
    application_id: uuid.UUID
    can_start: bool
    reason: str | None = None
    apply_url: str | None = None
    host_allowed: bool = False
    last_events: list[AssistEvent] = Field(default_factory=list)
