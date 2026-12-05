"""Import all ORM models here so Alembic autogenerate discovers every table.

Importing this module also registers every mapper, which is what lets
cross-module foreign keys (e.g. applications.match_id -> job_matches.id)
resolve. Anything that touches more than one module's models should import it.
"""

from app.applications.models import (
    Application,
    ApplicationDocument,
    ApplicationEvent,
    Approval,
)
from app.auth.models import EmailVerification
from app.core.db import Base
from app.discovery.models import Company, DiscoveryRun, Job, JobSource
from app.institutions.models import (
    Cohort,
    CohortMember,
    Organization,
    OrganizationMember,
)
from app.intelligence.models import JobMatch, JobRequirement
from app.llm.models import AIGeneration
from app.notifications.models import Notification
from app.profiles.models import (
    CandidateProfile,
    CandidateSkill,
    Education,
    Experience,
    Project,
    Skill,
    User,
)

__all__ = [
    "AIGeneration",
    "Application",
    "ApplicationDocument",
    "ApplicationEvent",
    "Approval",
    "Base",
    "CandidateProfile",
    "CandidateSkill",
    "Cohort",
    "CohortMember",
    "Company",
    "DiscoveryRun",
    "EmailVerification",
    "Education",
    "Experience",
    "Job",
    "JobMatch",
    "JobRequirement",
    "JobSource",
    "Notification",
    "Organization",
    "OrganizationMember",
    "Project",
    "Skill",
    "User",
]
