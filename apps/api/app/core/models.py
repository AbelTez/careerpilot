"""Import all ORM models here so Alembic autogenerate discovers every table."""

from app.applications.models import (  # noqa: F401
    Application,
    ApplicationDocument,
    ApplicationEvent,
    Approval,
)
from app.core.db import Base  # noqa: F401
from app.discovery.models import Company, DiscoveryRun, Job, JobSource  # noqa: F401
from app.institutions.models import (  # noqa: F401
    Cohort,
    CohortMember,
    Organization,
    OrganizationMember,
)
from app.intelligence.models import JobMatch, JobRequirement  # noqa: F401
from app.llm.models import AIGeneration  # noqa: F401
from app.notifications.models import Notification  # noqa: F401
from app.profiles.models import (  # noqa: F401
    CandidateProfile,
    CandidateSkill,
    Education,
    Experience,
    Project,
    Skill,
    User,
)
