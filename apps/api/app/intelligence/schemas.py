"""Intelligence DTOs (docs 05 and 06)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

# ------------------------------------------------- requirement extraction

class RequirementEvidence(BaseModel):
    """A claim plus the posting text it came from.

    Doc 06 asks for evidence quotes. They matter twice: they let a human check
    an extraction without re-reading the posting, and they make an eligibility
    exclusion defensible rather than an opaque verdict.
    """

    field: str
    quote: str = Field(description="Verbatim text from the posting, max ~200 characters")


class ExtractedRequirements(BaseModel):
    """Doc 06 job 2. Every field optional because unknown must be representable."""

    required_skills: list[str] = Field(default_factory=list)
    nice_skills: list[str] = Field(default_factory=list)
    min_years: float | None = None
    seniority: str | None = Field(
        default=None, description="intern, junior, mid or senior"
    )
    allowed_countries: list[str] = Field(
        default_factory=list,
        description="Countries the posting says it hires from. Empty if not stated.",
    )
    work_authorization: str | None = Field(
        default=None,
        description=(
            "Exactly as stated, e.g. 'US only', 'EU only', 'worldwide'. "
            "Use 'unknown' when the posting does not say."
        ),
    )
    employment_type: str | None = None
    salary_min_usd: int | None = None
    salary_max_usd: int | None = None
    evidence: list[RequirementEvidence] = Field(default_factory=list)


# ------------------------------------------------------------ eligibility

class EligibilityResult(BaseModel):
    """doc 06 section 2: a verdict plus the reasons behind it."""

    status: str  # eligible | ineligible | review
    reasons: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- scoring

class ScoreBreakdown(BaseModel):
    """Per-factor points, matching doc 06's weight table."""

    technical_skills: int = 0
    experience: int = 0
    projects: int = 0
    seniority_education: int = 0
    career_direction: int = 0
    compensation: int = 0
    employment_type: int = 0
    preferences: int = 0

    @property
    def total(self) -> int:
        return (
            self.technical_skills
            + self.experience
            + self.projects
            + self.seniority_education
            + self.career_direction
            + self.compensation
            + self.employment_type
            + self.preferences
        )


class ScoreResult(BaseModel):
    score: int
    band: str
    breakdown: ScoreBreakdown
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)


class MatchExplanation(BaseModel):
    """Doc 06 job 3: two to four plain-language bullets."""

    bullets: list[str] = Field(default_factory=list, max_length=6)


# -------------------------------------------------------------- API shapes

class MatchJobSummary(BaseModel):
    id: uuid.UUID
    title: str
    company: str | None = None
    location_text: str | None = None
    remote: bool | None = None
    apply_url: str
    posted_at: datetime | None = None
    source_name: str | None = None


class MatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job: MatchJobSummary
    eligibility: str
    eligibility_reasons: list[str] = Field(default_factory=list)
    score: int | None = None
    band: str | None = None
    score_breakdown: dict[str, int] = Field(default_factory=dict)
    explanation: list[str] = Field(default_factory=list)
    dismissed: bool = False
    created_at: datetime


class MatchDetailOut(MatchOut):
    description: str | None = None
    description_html: str | None = None
    required_skills: list[str] = Field(default_factory=list)
    nice_skills: list[str] = Field(default_factory=list)
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    min_years: float | None = None
    allowed_countries: list[str] = Field(default_factory=list)
    work_authorization: str | None = None
    salary_min_usd: int | None = None
    salary_max_usd: int | None = None
    evidence: list[RequirementEvidence] = Field(default_factory=list)


class DismissRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=280)


class AnalyseRequest(BaseModel):
    """POST /matches/refresh body."""

    limit: int = Field(default=20, ge=1, le=200)
    synchronous: bool = False


class AnalyseSummary(BaseModel):
    queued: bool
    job_id: str | None = None
    analysed: int = 0
    matched: int = 0
    excluded: int = 0
    failed: int = 0
    message: str
