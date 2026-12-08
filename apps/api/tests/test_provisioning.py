"""First-login provisioning, exercised against a real database.

These cover app.profiles.service.get_or_provision_me directly rather than
mocking it out, so the ON CONFLICT upserts and the personal-workspace creation
are actually executed.
"""

import asyncio
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import build_async_engine
from app.core.security import AuthUser
from app.institutions.models import Organization, OrganizationMember
from app.profiles.models import CandidateProfile, User
from app.profiles.service import get_or_provision_me


def _auth_user(
    user_id: uuid.UUID | None = None,
    email: str = "selam@example.com",
    full_name: str | None = "Selam Tadesse",
) -> AuthUser:
    return AuthUser(id=user_id or uuid.uuid4(), email=email, full_name=full_name)


async def test_first_login_creates_user_profile_and_workspace(db: AsyncSession) -> None:
    auth = _auth_user()

    me = await get_or_provision_me(db, auth)

    assert me.user.id == auth.id
    assert me.user.email == "selam@example.com"
    assert me.user.full_name == "Selam Tadesse"
    assert me.user.telegram_linked is False

    # A personal workspace, owned by the new user.
    assert len(me.organizations) == 1
    org = me.organizations[0]
    assert org.kind == "personal"
    assert org.role == "owner"
    assert org.name == "Selam Tadesse's Workspace"
    assert me.active_organization_id == org.id

    # And the rows really are in the database.
    assert await db.scalar(select(func.count()).select_from(User)) == 1
    assert await db.scalar(select(func.count()).select_from(CandidateProfile)) == 1
    assert await db.scalar(select(func.count()).select_from(Organization)) == 1

    profile_owner = await db.scalar(select(CandidateProfile.user_id))
    assert profile_owner == auth.id


async def test_second_login_is_idempotent(db: AsyncSession) -> None:
    auth = _auth_user()

    first = await get_or_provision_me(db, auth)
    second = await get_or_provision_me(db, auth)

    assert second.user.id == first.user.id
    assert second.organizations[0].id == first.organizations[0].id

    # No duplicate rows from the repeat call.
    assert await db.scalar(select(func.count()).select_from(User)) == 1
    assert await db.scalar(select(func.count()).select_from(CandidateProfile)) == 1
    assert await db.scalar(select(func.count()).select_from(Organization)) == 1
    assert await db.scalar(select(func.count()).select_from(OrganizationMember)) == 1


async def test_changed_email_is_backfilled(db: AsyncSession) -> None:
    user_id = uuid.uuid4()
    await get_or_provision_me(db, _auth_user(user_id, email="old@example.com"))

    me = await get_or_provision_me(db, _auth_user(user_id, email="new@example.com"))

    assert me.user.email == "new@example.com"
    assert await db.scalar(select(func.count()).select_from(User)) == 1


async def test_missing_full_name_does_not_erase_a_known_one(db: AsyncSession) -> None:
    user_id = uuid.uuid4()
    await get_or_provision_me(db, _auth_user(user_id, full_name="Selam Tadesse"))

    # A later token (e.g. a magic link) carries no user_metadata.full_name.
    me = await get_or_provision_me(db, _auth_user(user_id, full_name=None))

    assert me.user.full_name == "Selam Tadesse"


async def test_workspace_name_falls_back_to_email_local_part(db: AsyncSession) -> None:
    me = await get_or_provision_me(
        db, _auth_user(email="abel@example.com", full_name=None)
    )
    assert me.organizations[0].name == "abel's Workspace"


async def test_concurrent_first_login_does_not_duplicate(migrated_database: str) -> None:
    """Two simultaneous first requests must not race into duplicate rows.

    This is what the per-user advisory lock in the service exists for: without
    it, one of the two transactions loses on the users primary key or creates a
    second personal workspace.
    """
    engine = build_async_engine(migrated_database)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    auth = _auth_user()

    async def once() -> None:
        async with sessionmaker() as session:
            await get_or_provision_me(session, auth)

    try:
        await asyncio.gather(once(), once())

        async with sessionmaker() as session:
            assert await session.scalar(select(func.count()).select_from(User)) == 1
            assert (
                await session.scalar(select(func.count()).select_from(CandidateProfile))
                == 1
            )
            assert await session.scalar(select(func.count()).select_from(Organization)) == 1
            assert (
                await session.scalar(select(func.count()).select_from(OrganizationMember))
                == 1
            )
    finally:
        async with engine.begin() as conn:
            from sqlalchemy import text

            from tests.conftest import TABLES

            await conn.execute(
                text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
            )
        await engine.dispose()


async def test_reading_a_profile_provisions_a_brand_new_account(
    db: AsyncSession,
) -> None:
    """Onboarding never calls /me, so /profile has to provision as well.

    Registration sends a confirmed account straight to onboarding, which reads
    the profile and then uploads a CV. When provisioning lived only in /me, a
    new account reached the upload with no profile row and got
    "No profile for this user yet." -- on the very first thing it was asked to
    do.
    """
    from app.profiles.router import read_profile

    auth = _auth_user(email="newcomer@example.com", full_name="New Comer")

    # No /me call anywhere before this.
    profile = await read_profile(auth, db)

    assert profile is not None
    assert await db.scalar(select(func.count()).select_from(User)) == 1
    assert await db.scalar(select(func.count()).select_from(CandidateProfile)) == 1
    assert await db.scalar(select(func.count()).select_from(Organization)) == 1
