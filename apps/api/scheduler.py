"""Periodic job scheduler entrypoint (enqueues discovery runs to Redis/ARQ)."""

import asyncio
import logging

from app.core.config import settings
from app.observability.sentry import init_sentry

init_sentry("careerpilot-scheduler")
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("careerpilot.scheduler")


async def main() -> None:
    logger.info(
        "Scheduler started (interval=%sh). Waiting for discovery jobs...",
        settings.discovery_interval_hours,
    )
    while True:
        await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
