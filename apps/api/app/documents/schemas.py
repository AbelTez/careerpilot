"""Document DTOs (docs 05 and 06)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# Generation is split into one small schema per section, for the same reason CV
# parsing is (see app/profiles/schemas.py). Measured on a real profile, the
# single 5-field CV schema returned zero experience bullets and zero projects,
# while a focused pass produced five usable bullets.
#
# Each list that must not be empty carries min_length. That matters more than it
# looks: with default_factory=list an empty reply *satisfies* the schema, so the
# gateway's retry never fires and the caller silently gets nothing. The cover
# letter came back with zero paragraphs in three seconds for exactly that
# reason. min_length turns "produced nothing" into a validation error, which is
# what the retry is for.


class GeneratedCvHeader(BaseModel):
    headline: str = Field(min_length=3, description="One line, e.g. Junior Backend Engineer")
    summary: str = Field(
        min_length=40, description="2-3 sentences, each citing the fact ids it uses"
    )


class GeneratedCvExperience(BaseModel):
    experience_bullets: list[str] = Field(
        min_length=1,
        description="Each bullet ends with the fact ids it uses, e.g. [F4]",
    )


class GeneratedCvProjects(BaseModel):
    # May legitimately be empty: not every candidate lists projects.
    project_bullets: list[str] = Field(default_factory=list)


class GeneratedCvSkills(BaseModel):
    skills: list[str] = Field(min_length=1, description="Short skill names only")


class GeneratedCv(BaseModel):
    """The assembled CV, built from the focused passes above."""

    headline: str = ""
    summary: str = ""
    experience_bullets: list[str] = Field(default_factory=list)
    project_bullets: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


class GeneratedCoverLetter(BaseModel):
    paragraphs: list[str] = Field(
        min_length=2,
        description="3-4 short paragraphs, each citing the fact ids it uses",
    )


class Claim(BaseModel):
    """Doc 06 job 5."""

    text: str
    facts: list[str] = Field(default_factory=list)
    verdict: str = Field(description="supported or unsupported")
    note: str | None = None


class FactCheckResult(BaseModel):
    claims: list[Claim] = Field(default_factory=list)

    @property
    def unsupported(self) -> list[Claim]:
        return [c for c in self.claims if c.verdict != "supported"]

    @property
    def is_clean(self) -> bool:
        return not self.unsupported


class FactOut(BaseModel):
    id: str
    kind: str
    text: str


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    content_md: str | None = None
    version: int
    created_at: datetime
    fact_check: dict[str, Any] | None = None
    has_pdf: bool = False


class ApplicationEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_status: str | None = None
    to_status: str | None = None
    actor: str | None = None
    note: str | None = None
    created_at: datetime


class ApplicationOut(BaseModel):
    id: uuid.UUID
    match_id: uuid.UUID | None = None
    status: str
    job_title: str | None = None
    company: str | None = None
    apply_url: str | None = None
    score: int | None = None
    band: str | None = None
    approved_hash: str | None = None
    documents_hash: str | None = None
    updated_at: datetime


class ApplicationDetailOut(ApplicationOut):
    documents: list[DocumentOut] = Field(default_factory=list)
    events: list[ApplicationEventOut] = Field(default_factory=list)
    facts: list[FactOut] = Field(default_factory=list)
    unsupported_claims: int = 0
    can_approve: bool = False
    allowed_transitions: list[str] = Field(default_factory=list)


class PrepareResponse(BaseModel):
    application_id: uuid.UUID
    status: str
    message: str
    unsupported_claims: int = 0


class DocumentUpdate(BaseModel):
    content_md: str = Field(min_length=1, max_length=40_000)


class ApproveRequest(BaseModel):
    """Doc 05: the body must carry the hash the user actually saw."""

    documents_hash: str = Field(min_length=16, max_length=128)
    channel: str = Field(default="web")


class StatusChangeRequest(BaseModel):
    status: str
    note: str | None = Field(default=None, max_length=280)
