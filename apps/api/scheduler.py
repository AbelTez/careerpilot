"""Periodic job scheduler.

    python scheduler.py

Kept as its own process (doc 02) so the API can restart without losing the
schedule, and so the schedule is visible rather than hidden inside a worker.
"""

from __future__ import annotations

import asyncio
import logging

from arq import create_pool
from arq.connections import RedisSettings

# Register every mapper, so a task touching a cross-module foreign key (for
# example applications.organization_id -> organizations.id) resolves it.
from app.core import models as _models  # noqa: F401
from app.core.config import settings
from app.discovery.tasks import discovery_job_key
from app.observability.sentry import init_sentry

init_sentry("careerpilot-scheduler")
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("careerpilot.scheduler")


async def main() -> None:
    interval_hours = max(1, settings.discovery_interval_hours)
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    logger.info("scheduler started, enqueueing discovery every %sh", interval_hours)
    try:
        while True:
            key = discovery_job_key(None)
            job = await redis.enqueue_job("run_discovery_task", _job_id=key)
            if job is None:
                # Same key already queued or running: the "run now" button beat
                # us to this window, which is exactly what the key is for.
                logger.info("discovery already queued for this window (%s)", key)
            else:
                logger.info("enqueued discovery %s", key)
            await asyncio.sleep(interval_hours * 3600)
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
