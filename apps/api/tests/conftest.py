"""Shared fixtures.

The integration tests need a real PostgreSQL with pgvector: the schema relies
on ARRAY, JSONB, vector columns, HNSW indexes, ON CONFLICT and row-level
security, none of which SQLite can stand in for. They skip when no test
database is reachable, so plain `pytest` still works offline.

Point TEST_DATABASE_URL at a throwaway database only -- the public schema is
dropped and rebuilt from the Alembic migrations once per session, which also
makes every run a test of the migrations themselves.
"""

import os
import pathlib
import subprocess
import sys
from collections.abc import AsyncGenerator, Iterator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# Importing the aggregator registers every mapper, so cross-module foreign
# keys (e.g. applications.match_id -> job_matches.id) can resolve.
from app.core import models as _models  # noqa: F401
from app.core.db import build_async_engine

API_DIR = pathlib.Path(__file__).resolve().parents[1]

DEFAULT_TEST_DB = (
    "postgresql+psycopg://postgres:postgres@localhost:55432/careerpilot_test"
)

# Every table the migrations create, so each test starts from a clean slate.
TABLES = [
    "email_verifications",
    "application_events",
    "approvals",
    "application_documents",
    "applications",
    "job_matches",
    "job_requirements",
    "discovery_runs",
    "jobs",
    "companies",
    "job_sources",
    "candidate_skills",
    "skills",
    "educations",
    "projects",
    "experiences",
    "candidate_profiles",
    "cohort_members",
    "cohorts",
    "organization_members",
    "organizations",
    "notifications",
    "ai_generations",
    "users",
]


def test_database_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DB)


def _psycopg_dsn(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


@pytest.fixture(scope="session")
def migrated_database() -> Iterator[str]:
    """Rebuild the test schema from the migrations, or skip if there is no database."""
    url = test_database_url()

    try:
        import psycopg
    except ImportError:  # pragma: no cover
        pytest.skip("psycopg is not installed")

    try:
        with psycopg.connect(_psycopg_dsn(url), connect_timeout=3) as conn:
            conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
            conn.execute("CREATE SCHEMA public")
            # The RLS shim in migration 0002 creates these if missing; drop them
            # first so each session exercises that path from scratch.
            conn.execute("DROP SCHEMA IF EXISTS auth CASCADE")
            conn.commit()
    except psycopg.OperationalError as exc:
        pytest.skip(f"No test database at {url.rsplit('@', 1)[-1]}: {exc}")

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API_DIR,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail(f"alembic upgrade head failed:\n{result.stdout}\n{result.stderr}")

    yield url


@pytest_asyncio.fixture
async def db(migrated_database: str) -> AsyncGenerator[AsyncSession, None]:
    """A session against the test database, with all rows cleared afterwards."""
    engine = build_async_engine(migrated_database)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    try:
        async with sessionmaker() as session:
            yield session
        async with engine.begin() as conn:
            await conn.execute(
                text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
            )
    finally:
        await engine.dispose()
