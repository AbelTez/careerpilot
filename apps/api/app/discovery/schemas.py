"""Discovery DTOs (doc 07)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RawJob(BaseModel):
    """One posting as a source gave it, before normalisation."""

    external_id: str
    title: str
    company: str
    location_text: str | None = None
    description_html: str = ""
    apply_url: str
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    employment_type: str | None = None
    salary_min_usd: int | None = None
    salary_max_usd: int | None = None
    # Himalayas exposes this directly, and it is the most valuable field in the
    # pipeline: the eligibility answer without spending an LLM call.
    location_restrictions: list[str] = Field(default_factory=list)
    remote: bool | None = None


class NormalisedJob(BaseModel):
    """A RawJob after cleaning, ready to store."""

    external_id: str
    title: str
    company: str
    company_norm: str
    title_norm: str
    location_norm: str
    location_text: str | None = None
    description: str
    description_html: str
    apply_url: str
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    employment_type: str | None = None
    salary_min_usd: int | None = None
    salary_max_usd: int | None = None
    location_restrictions: list[str] = Field(default_factory=list)
    remote: bool | None = None
    dedupe_hash: str


class DiscoveryRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_id: int | None = None
    source_name: str | None = None
    status: str
    fetched_count: int
    new_count: int
    deduped_count: int
    analysed_count: int
    excluded_count: int
    matched_count: int
    error_message: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class DiscoveryRunRequest(BaseModel):
    """POST /discovery/run body."""

    sources: list[str] | None = Field(
        default=None, description="Source names to run; omit for every enabled source"
    )
    synchronous: bool = Field(
        default=False,
        description=(
            "Run inline instead of queueing. This is the live-demo fallback for "
            "when Redis or the worker is down (doc 00)."
        ),
    )
    limit_per_source: int = Field(default=50, ge=1, le=500)


class DiscoveryRunAccepted(BaseModel):
    """202 response when the run was queued."""

    queued: bool
    job_id: str | None = None
    sources: list[str]
    message: str


class JobOut(BaseModel):
    id: uuid.UUID
    title: str
    company: str | None = None
    location_text: str | None = None
    remote: bool | None = None
    apply_url: str
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    status: str
    source_name: str | None = None
    description: str | None = None
    description_html: str | None = None
