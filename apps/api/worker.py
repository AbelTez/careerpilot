"""ARQ worker entrypoint.

    arq worker.WorkerSettings
"""

from __future__ import annotations

import logging
from typing import Any

from arq.connections import RedisSettings

# Register every mapper, so a task touching a cross-module foreign key (for
# example applications.organization_id -> organizations.id) resolves it.
from app.core import models as _models  # noqa: F401
from app.core.config import settings
from app.discovery.tasks import run_discovery_task
from app.observability.sentry import init_sentry

init_sentry("careerpilot-worker")
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("careerpilot.worker")


async def ping(ctx: dict[str, Any]) -> str:
    """Smoke-test job, used by the health check and the tests."""
    return "pong"


async def on_startup(ctx: dict[str, Any]) -> None:
    logger.info("worker ready (redis=%s)", settings.redis_url)


async def on_shutdown(ctx: dict[str, Any]) -> None:
    logger.info("worker stopping")


class WorkerSettings:
    """ARQ worker configuration."""

    functions = [ping, run_discovery_task]
    on_startup = on_startup
    on_shutdown = on_shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)

    # A source being briefly unreachable is the common failure, so retry with
    # backoff rather than losing the run. ARQ delays attempt n by n^2 seconds.
    max_tries = 3
    # Discovery fetches several boards; a long job must not be killed mid-run.
    job_timeout = 900
    keep_result = 3600
    max_jobs = 4
