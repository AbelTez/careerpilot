from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthUser
from app.institutions.models import Organization, OrganizationMember
from app.profiles.models import CandidateProfile, User
from app.profiles.schemas import MeResponse, OrganizationSummary, UserSummary


async def get_or_provision_me(db: AsyncSession, auth_user: AuthUser) -> MeResponse:
    """Return the authenticated user's record and organizations, provisioning on first login."""
    user = await db.get(User, auth_user.id)
    created_anything = False

    if user is None:
        user = User(
            id=auth_user.id,
            email=auth_user.email,
            full_name=auth_user.full_name,
        )
        db.add(user)
        await db.flush()
        created_anything = True

    profile_result = await db.execute(
        select(CandidateProfile).where(CandidateProfile.user_id == user.id)
    )
    if profile_result.scalar_one_or_none() is None:
        db.add(CandidateProfile(user_id=user.id))
        created_anything = True

    orgs_result = await db.execute(
        select(Organization, OrganizationMember.role)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(OrganizationMember.user_id == user.id)
        .order_by(Organization.created_at.asc())
    )
    org_pairs: list[tuple[Organization, str]] = [
        (org, role) for org, role in orgs_result.all()
    ]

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
        created_anything = True
        org_pairs = [(personal_org, "owner")]

    if created_anything:
        await db.commit()
        await db.refresh(user)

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
