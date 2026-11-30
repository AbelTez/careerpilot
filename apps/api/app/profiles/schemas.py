"""Request/response models for the profile API, and the CV extraction schema."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def _none_to_empty(value: object) -> object:
    """Postgres text[] columns are nullable, so NULL must read back as []."""
    return [] if value is None else value


# A list that tolerates SQL NULL on the way in.
StrList = Annotated[list[str], BeforeValidator(_none_to_empty)]

# ---------------------------------------------------------------- /me

class OrganizationSummary(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    role: str


class UserSummary(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None = None
    telegram_linked: bool
    created_at: datetime


class MeResponse(BaseModel):
    user: UserSummary
    organizations: list[OrganizationSummary]
    active_organization_id: uuid.UUID | None = None


# ------------------------------------------------- CV extraction schemas
#
# Deliberately split into one small schema per pass. Measured against a real CV
# on qwen2.5:7b-instruct, a single 10-field schema returned empty experiences
# and projects in four runs out of five, while these focused schemas extracted
# correctly on every run and faster (skills 6s, experiences 8-17s). Doc 06 says
# it outright: small models do better with tight instructions.
#
# Every field stays optional because "unknown" must be representable --
# doc 02 rule 4, unknown is not a pass.

class ExtractedBasics(BaseModel):
    full_name: str | None = None
    headline: str | None = Field(
        default=None,
        description="The role the candidate presents as, usually the line under their name",
    )
    summary: str | None = None
    location_country: str | None = Field(
        default=None,
        description="Two-letter ISO 3166-1 alpha-2 code for the candidate's country, e.g. ET",
    )
    years_experience: float | None = Field(
        default=None, description="Years of experience, only if the CV states a number"
    )
    seniority: str | None = Field(
        default=None,
        description="One of intern, junior, mid, senior, taken from the CV's own wording",
    )


class ExtractedExperience(BaseModel):
    title: str | None = None
    company: str | None = None
    start_date: str | None = Field(default=None, description="As written in the CV")
    end_date: str | None = Field(
        default=None, description="As written, or null if this is the current role"
    )
    bullets: StrList = Field(default_factory=list)


class ExtractedProject(BaseModel):
    name: str | None = None
    description: str | None = None
    tech: StrList = Field(default_factory=list)
    url: str | None = None


class ExtractedEducation(BaseModel):
    institution: str | None = Field(
        default=None, description="Name of the school or university"
    )
    degree: str | None = Field(default=None, description="The qualification, e.g. BSc")
    field: str | None = Field(default=None, description="Subject studied")
    end_year: int | None = None


class ExtractedSkills(BaseModel):
    skills: StrList = Field(default_factory=list)


class ExtractedExperiences(BaseModel):
    experiences: list[ExtractedExperience] = Field(default_factory=list)


class ExtractedProjects(BaseModel):
    projects: list[ExtractedProject] = Field(default_factory=list)


class ExtractedEducations(BaseModel):
    educations: list[ExtractedEducation] = Field(default_factory=list)


# ------------------------------------------------------- profile API I/O

class ExperienceIn(BaseModel):
    title: str | None = None
    company: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    bullets: StrList = Field(default_factory=list)


class ExperienceOut(ExperienceIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    verified: bool = True


class ProjectIn(BaseModel):
    name: str | None = None
    description: str | None = None
    tech: StrList = Field(default_factory=list)
    url: str | None = None


class ProjectOut(ProjectIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class EducationIn(BaseModel):
    institution: str | None = None
    degree: str | None = None
    field: str | None = None
    end_year: int | None = None


class EducationOut(EducationIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class SkillIn(BaseModel):
    name: str
    level: int | None = Field(default=None, ge=1, le=5)


class SkillOut(BaseModel):
    skill_id: int
    name: str
    level: int | None = None


class ProfileUpdate(BaseModel):
    """PUT /profile. Only the fields present in the body are changed."""

    headline: str | None = None
    summary: str | None = None
    location_country: str | None = None
    timezone: str | None = None
    years_experience: float | None = None
    seniority: str | None = None
    target_roles: list[str] | None = None
    min_salary_usd: int | None = None
    employment_types: list[str] | None = None
    phone: str | None = None


class ProfileResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    headline: str | None = None
    summary: str | None = None
    location_country: str | None = None
    timezone: str | None = None
    years_experience: float | None = None
    seniority: str | None = None
    target_roles: StrList = Field(default_factory=list)
    min_salary_usd: int | None = None
    employment_types: StrList = Field(default_factory=list)
    phone: str | None = None
    has_embedding: bool = False
    updated_at: datetime | None = None
    experiences: list[ExperienceOut] = Field(default_factory=list)
    projects: list[ProjectOut] = Field(default_factory=list)
    educations: list[EducationOut] = Field(default_factory=list)
    skills: list[SkillOut] = Field(default_factory=list)


class CvUploadResponse(BaseModel):
    """What POST /profile/cv returns: the saved profile plus parse diagnostics."""

    profile: ProfileResponse
    extracted_characters: int
    pages: int
    model: str
    warnings: list[str] = Field(default_factory=list)
