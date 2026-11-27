import pytest

from app.applications.state import (
    ApplicationStatus,
    InvalidTransitionError,
    assert_valid_transition,
)
from app.core import models
from app.core.config import Settings


def test_all_expected_tables_registered() -> None:
    expected = {
        "organizations",
        "users",
        "organization_members",
        "cohorts",
        "cohort_members",
        "candidate_profiles",
        "experiences",
        "projects",
        "educations",
        "skills",
        "candidate_skills",
        "job_sources",
        "companies",
        "jobs",
        "discovery_runs",
        "job_requirements",
        "job_matches",
        "applications",
        "application_documents",
        "approvals",
        "application_events",
        "notifications",
        "ai_generations",
    }
    assert expected.issubset(set(models.Base.metadata.tables.keys()))


def test_database_url_normalizes_to_psycopg() -> None:
    s1 = Settings(database_url="postgresql://user:pass@host:5432/db")
    s2 = Settings(database_url="postgres://user:pass@host:5432/db")
    s3 = Settings(database_url="postgresql+psycopg://user:pass@host:5432/db")
    assert s1.sqlalchemy_database_url == "postgresql+psycopg://user:pass@host:5432/db"
    assert s2.sqlalchemy_database_url == "postgresql+psycopg://user:pass@host:5432/db"
    assert s3.sqlalchemy_database_url == "postgresql+psycopg://user:pass@host:5432/db"


def test_application_state_machine_transitions() -> None:
    assert (
        assert_valid_transition(ApplicationStatus.MATCHED, ApplicationStatus.PREPARING)
        == ApplicationStatus.PREPARING
    )
    assert (
        assert_valid_transition(ApplicationStatus.PENDING_APPROVAL, ApplicationStatus.APPROVED)
        == ApplicationStatus.APPROVED
    )
    assert (
        assert_valid_transition(ApplicationStatus.APPROVED, ApplicationStatus.SUBMITTED)
        == ApplicationStatus.SUBMITTED
    )

    with pytest.raises(InvalidTransitionError):
        assert_valid_transition(ApplicationStatus.PENDING_APPROVAL, ApplicationStatus.SUBMITTED)

    with pytest.raises(InvalidTransitionError):
        assert_valid_transition(ApplicationStatus.MATCHED, ApplicationStatus.APPROVED)

    with pytest.raises(InvalidTransitionError):
        assert_valid_transition(ApplicationStatus.OFFER, ApplicationStatus.SUBMITTED)
