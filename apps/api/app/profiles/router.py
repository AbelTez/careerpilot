"""Profile endpoints (doc 05)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import AuthUser, get_current_user
from app.llm.gateway import LLMGateway
from app.profiles import service_profile as svc
from app.profiles.cv import MAX_UPLOAD_BYTES
from app.profiles.schemas import (
    CvUploadResponse,
    EducationIn,
    EducationOut,
    ExperienceIn,
    ExperienceOut,
    MeResponse,
    ProfileResponse,
    ProfileUpdate,
    ProjectIn,
    ProjectOut,
    SkillIn,
    SkillOut,
)
from app.profiles.service import get_or_provision_me

router = APIRouter(tags=["profile"])

CurrentUser = Annotated[AuthUser, Depends(get_current_user)]
Db = Annotated[AsyncSession, Depends(get_db)]


async def get_gateway(db: Db) -> LLMGateway:
    """Gateway bound to the request's session, so ai_generations rows commit with it."""
    return LLMGateway(db=db)


@router.get("/me", response_model=MeResponse)
async def read_me(current_user: CurrentUser, db: Db) -> MeResponse:
    """Current user, organisations and Telegram link status."""
    return await get_or_provision_me(db, current_user)


@router.get("/profile", response_model=ProfileResponse)
async def read_profile(current_user: CurrentUser, db: Db) -> ProfileResponse:
    # Provision here too, not only in /me. Registration sends a new account
    # straight to onboarding, which reads and then uploads without ever
    # touching /me, and an unprovisioned user has no profile row to find.
    # get_or_provision_me is idempotent and advisory-locked, so calling it
    # again costs nothing.
    await get_or_provision_me(db, current_user)
    return await svc.get_profile(db, current_user.id)


@router.put("/profile", response_model=ProfileResponse)
async def write_profile(
    payload: ProfileUpdate, current_user: CurrentUser, db: Db
) -> ProfileResponse:
    return await svc.update_profile(db, current_user.id, payload)


@router.post("/profile/cv", response_model=CvUploadResponse)
async def upload_cv(
    current_user: CurrentUser,
    db: Db,
    gateway: Annotated[LLMGateway, Depends(get_gateway)],
    file: Annotated[UploadFile, File(description=f"PDF CV, max {MAX_UPLOAD_BYTES} bytes")],
) -> CvUploadResponse:
    """Upload a CV PDF and replace the structured profile extracted from it."""
    # The first thing a new account does is upload a CV, so this must not
    # depend on some earlier request having created the profile row.
    await get_or_provision_me(db, current_user)
    data = await file.read()
    return await svc.import_cv(
        db, current_user.id, data=data, filename=file.filename, gateway=gateway
    )


# ------------------------------------------------------------ experiences

@router.post(
    "/profile/experiences",
    response_model=ExperienceOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_experience(
    payload: ExperienceIn, current_user: CurrentUser, db: Db
) -> ExperienceOut:
    return await svc.add_experience(db, current_user.id, payload)


@router.put("/profile/experiences/{item_id}", response_model=ExperienceOut)
async def edit_experience(
    item_id: uuid.UUID, payload: ExperienceIn, current_user: CurrentUser, db: Db
) -> ExperienceOut:
    return await svc.update_experience(db, current_user.id, item_id, payload)


@router.delete("/profile/experiences/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_experience(item_id: uuid.UUID, current_user: CurrentUser, db: Db) -> None:
    await svc.delete_experience(db, current_user.id, item_id)


# --------------------------------------------------------------- projects

@router.post(
    "/profile/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED
)
async def create_project(
    payload: ProjectIn, current_user: CurrentUser, db: Db
) -> ProjectOut:
    return await svc.add_project(db, current_user.id, payload)


@router.delete("/profile/projects/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_project(item_id: uuid.UUID, current_user: CurrentUser, db: Db) -> None:
    await svc.delete_project(db, current_user.id, item_id)


# ------------------------------------------------------------- educations

@router.post(
    "/profile/educations",
    response_model=EducationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_education(
    payload: EducationIn, current_user: CurrentUser, db: Db
) -> EducationOut:
    return await svc.add_education(db, current_user.id, payload)


@router.delete("/profile/educations/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_education(item_id: uuid.UUID, current_user: CurrentUser, db: Db) -> None:
    await svc.delete_education(db, current_user.id, item_id)


# ----------------------------------------------------------------- skills

@router.post("/profile/skills", response_model=SkillOut)
async def upsert_skill(payload: SkillIn, current_user: CurrentUser, db: Db) -> SkillOut:
    """Add a skill or change its level; idempotent on the skill name."""
    return await svc.set_skill(db, current_user.id, payload)


@router.delete("/profile/skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_skill(skill_id: int, current_user: CurrentUser, db: Db) -> None:
    await svc.delete_skill(db, current_user.id, skill_id)
