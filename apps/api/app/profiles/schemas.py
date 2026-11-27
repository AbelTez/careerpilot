import uuid
from datetime import datetime

from pydantic import BaseModel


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
