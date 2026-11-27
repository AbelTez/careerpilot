from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthUser
from app.institutions.models import Organization, OrganizationMember
from app.profiles.models import CandidateProfile, User
from app.profiles.schemas import MeResponse, OrganizationSummary, UserSummary


async def get_or_provision_me(db: AsyncSession, auth_user: AuthUser) -> MeResponse:
    """Return the authenticated user's record and organizations, provisioning on first login.

    First sign-in has to create three rows (user, candidate profile, personal
    workspace), and a freshly signed-in client can easily fire two requests at
    once. A transaction-scoped advisory lock keyed on the user id serialises
    provisioning per user, so the second request waits and then observes the
    rows the first one created instead of racing it into a duplicate-key error.
    """
    # Serialise provisioning for this user; released when the transaction ends.
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(cast(:uid as text), 0))"),
        {"uid": str(auth_user.id)},
    )

    # Provision the user, and keep email / full_name in step with Supabase if
    # they changed there since the last sign-in.
    base_insert = insert(User).values(
        id=auth_user.id,
        email=auth_user.email,
        full_name=auth_user.full_name,
    )
    user_stmt = base_insert.on_conflict_do_update(
        index_elements=[User.id],
        set_={
            "email": base_insert.excluded.email,
            # A token without full_name must not wipe a name we already have.
            "full_name": func.coalesce(base_insert.excluded.full_name, User.full_name),
        },
    ).returning(User)
    user = (await db.execute(user_stmt)).scalar_one()

    await db.execute(
        insert(CandidateProfile)
        .values(user_id=user.id)
        .on_conflict_do_nothing(index_elements=[CandidateProfile.user_id])
    )

    orgs_result = await db.execute(
        select(Organization, OrganizationMember.role)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(OrganizationMember.user_id == user.id)
        .order_by(Organization.created_at.asc())
    )
    org_pairs: list[tuple[Organization, str]] = list(orgs_result.all())

    if not org_pairs:
        display_name = user.full_name or user.email.split("@")[0]
        personal_org = Organization(name=f"{display_name}'s Workspace", kind="personal")
        db.add(personal_org)
        await db.flush()
        db.add(
            OrganizationMember(
                organization_id=personal_org.id,
                user_id=user.id,
                role="owner",
            )
        )
        org_pairs = [(personal_org, "owner")]

    await db.commit()

    organizations = [
        OrganizationSummary(id=org.id, name=org.name, kind=org.kind, role=role)
        for org, role in org_pairs
    ]
    return MeResponse(
        user=UserSummary(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            telegram_linked=bool(user.telegram_chat_id),
            created_at=user.created_at,
        ),
        organizations=organizations,
        active_organization_id=organizations[0].id if organizations else None,
    )
