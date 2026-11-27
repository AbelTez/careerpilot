from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import AuthUser, get_current_user
from app.profiles.schemas import MeResponse
from app.profiles.service import get_or_provision_me

router = APIRouter(tags=["profile"])


@router.get("/me", response_model=MeResponse)
async def read_me(
    current_user: Annotated[AuthUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> MeResponse:
    """Return current user identity, organizations, and Telegram link status."""
    return await get_or_provision_me(db, current_user)
