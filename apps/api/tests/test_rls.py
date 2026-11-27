"""Row-level security isolation.

The API talks to Postgres as the owner role, which bypasses RLS, so these
policies are defence in depth for the day a browser talks to Supabase
directly. That makes them easy to get wrong unnoticed -- these tests assert
them from the `authenticated` role, the way PostgREST would.
"""

import json
import uuid

import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import Application
from app.institutions.models import Organization, OrganizationMember
from app.profiles.models import CandidateProfile, Experience, User


class Seeded:
    def __init__(self, user_id: uuid.UUID, profile_id: uuid.UUID, app_id: uuid.UUID):
        self.user_id = user_id
        self.profile_id = profile_id
        self.app_id = app_id


async def _seed_user(db: AsyncSession, email: str) -> Seeded:
    """Create a user with a profile, an experience and an application."""
    user = User(id=uuid.uuid4(), email=email, full_name=email.split("@")[0])
    db.add(user)
    await db.flush()

    profile = CandidateProfile(user_id=user.id, headline=f"{email} headline")
    org = Organization(name=f"{email} workspace", kind="personal")
    db.add_all([profile, org])
    await db.flush()

    db.add(Experience(profile_id=profile.id, title="Engineer", company="Acme"))
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="owner"))
    application = Application(user_id=user.id, organization_id=org.id, status="MATCHED")
    db.add(application)
    await db.flush()
    await db.commit()

    return Seeded(user.id, profile.id, application.id)


async def _become(db: AsyncSession, actor: uuid.UUID | None) -> None:
    """Switch the session to the `authenticated` role with actor's JWT claims."""
    await db.rollback()
    await db.execute(text("SET LOCAL ROLE authenticated"))
    claims = json.dumps(
        {} if actor is None else {"sub": str(actor), "role": "authenticated"}
    )
    await db.execute(
        text("SELECT set_config('request.jwt.claims', :claims, true)"),
        {"claims": claims},
    )


async def _count_as(db: AsyncSession, actor: uuid.UUID, sql: str) -> int:
    await _become(db, actor)
    value = await db.scalar(text(sql))
    await db.rollback()
    return int(value or 0)


@pytest_asyncio.fixture
async def two_users(db: AsyncSession) -> tuple[Seeded, Seeded]:
    alice = await _seed_user(db, "alice@example.com")
    bob = await _seed_user(db, "bob@example.com")
    return alice, bob


async def test_auth_uid_resolves_from_request_claims(
    db: AsyncSession, two_users: tuple[Seeded, Seeded]
) -> None:
    alice, _ = two_users
    await _become(db, alice.user_id)
    assert await db.scalar(text("SELECT auth.uid()")) == alice.user_id
    await db.rollback()


async def test_profiles_are_private_to_their_owner(
    db: AsyncSession, two_users: tuple[Seeded, Seeded]
) -> None:
    alice, bob = two_users
    sql = "SELECT count(*) FROM candidate_profiles"

    # Two profiles exist, but each user sees only their own.
    assert await _count_as(db, alice.user_id, sql) == 1
    assert await _count_as(db, bob.user_id, sql) == 1

    assert (
        await _count_as(
            db,
            alice.user_id,
            f"SELECT count(*) FROM candidate_profiles WHERE id = '{bob.profile_id}'",
        )
        == 0
    )


async def test_experiences_follow_their_profile_owner(
    db: AsyncSession, two_users: tuple[Seeded, Seeded]
) -> None:
    alice, bob = two_users
    assert (
        await _count_as(
            db,
            alice.user_id,
            f"SELECT count(*) FROM experiences WHERE profile_id = '{bob.profile_id}'",
        )
        == 0
    )
    assert (
        await _count_as(
            db,
            alice.user_id,
            f"SELECT count(*) FROM experiences WHERE profile_id = '{alice.profile_id}'",
        )
        == 1
    )


async def test_applications_are_private_to_their_owner(
    db: AsyncSession, two_users: tuple[Seeded, Seeded]
) -> None:
    alice, bob = two_users
    assert await _count_as(db, alice.user_id, "SELECT count(*) FROM applications") == 1
    assert (
        await _count_as(
            db,
            alice.user_id,
            f"SELECT count(*) FROM applications WHERE id = '{bob.app_id}'",
        )
        == 0
    )


async def test_users_table_exposes_only_the_caller(
    db: AsyncSession, two_users: tuple[Seeded, Seeded]
) -> None:
    alice, bob = two_users
    assert await _count_as(db, alice.user_id, "SELECT count(*) FROM users") == 1
    assert (
        await _count_as(
            db, alice.user_id, f"SELECT count(*) FROM users WHERE id = '{bob.user_id}'"
        )
        == 0
    )


async def test_organizations_are_visible_only_to_members(
    db: AsyncSession, two_users: tuple[Seeded, Seeded]
) -> None:
    alice, _ = two_users
    assert await _count_as(db, alice.user_id, "SELECT count(*) FROM organizations") == 1
    assert (
        await _count_as(db, alice.user_id, "SELECT count(*) FROM organization_members")
        == 1
    )


async def test_anonymous_claims_see_nothing(
    db: AsyncSession, two_users: tuple[Seeded, Seeded]
) -> None:
    """No JWT subject means no rows -- not every row."""
    await _become(db, None)
    assert await db.scalar(text("SELECT count(*) FROM candidate_profiles")) == 0
    assert await db.scalar(text("SELECT count(*) FROM applications")) == 0
    assert await db.scalar(text("SELECT count(*) FROM users")) == 0
    await db.rollback()


async def test_job_catalog_is_shared_but_internals_are_not(
    db: AsyncSession, two_users: tuple[Seeded, Seeded]
) -> None:
    """Jobs are a shared catalog; discovery internals stay invisible."""
    alice, _ = two_users
    await _become(db, alice.user_id)

    # jobs has a USING (true) policy: readable (no rows seeded, but no error).
    assert await db.scalar(text("SELECT count(*) FROM jobs")) == 0

    # discovery_runs and ai_generations are RLS-enabled with no policy at all,
    # which denies every row to a non-owner role.
    assert await db.scalar(text("SELECT count(*) FROM discovery_runs")) == 0
    assert await db.scalar(text("SELECT count(*) FROM ai_generations")) == 0
    await db.rollback()


async def test_owner_role_still_sees_everything(
    db: AsyncSession, two_users: tuple[Seeded, Seeded]
) -> None:
    """The API's own role must not be restricted by these policies."""
    await db.rollback()
    assert await db.scalar(text("SELECT count(*) FROM candidate_profiles")) == 2
    assert await db.scalar(text("SELECT count(*) FROM applications")) == 2
