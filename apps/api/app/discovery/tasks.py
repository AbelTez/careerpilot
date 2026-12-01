"""Background discovery tasks (week 2 day 1).

Idempotent job keys matter here: the scheduler and a "run now" click can land
at the same moment, and ARQ deduplicates by job id, so a key derived from the
sources and the current interval bucket means two triggers in the same window
collapse into one run instead of double-fetching every source.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from app.core.config import settings
from app.core.db import AsyncSessionLocal
from app.discovery.connectors.registry import ensure_default_sources
from app.discovery.service import run_discovery

logger = logging.getLogger("careerpilot.discovery.tasks")


def discovery_job_key(source_names: list[str] | None, *, now: datetime | None = None) -> str:
    """A key that is stable within one scheduling window."""
    moment = now or datetime.now(UTC)
    hours = max(1, settings.discovery_interval_hours)
    bucket = int(moment.timestamp()) // (hours * 3600)
    suffix = ",".join(sorted(source_names)) if source_names else "all"
    return f"discovery:{suffix}:{bucket}"


async def run_discovery_task(
    ctx: dict[str, Any],
    source_names: list[str] | None = None,
    limit_per_source: int = 50,
) -> dict[str, Any]:
    """ARQ entrypoint. Returns the per-source summary for the job result."""
    attempt = ctx.get("job_try", 1)
    logger.info(
        "discovery run starting (attempt %s, sources=%s)", attempt, source_names or "all"
    )
    async with AsyncSessionLocal() as db:
        await ensure_default_sources(db)
        runs = await run_discovery(
            db, source_names=source_names, limit_per_source=limit_per_source
        )
        summary = {
            "runs": [
                {
                    "source_id": r.source_id,
                    "status": r.status,
                    "fetched": r.fetched_count,
                    "new": r.new_count,
                    "deduped": r.deduped_count,
                    "error": r.error_message,
                }
                for r in runs
            ],
            "totals": {
                "fetched": sum(r.fetched_count for r in runs),
                "new": sum(r.new_count for r in runs),
                "deduped": sum(r.deduped_count for r in runs),
            },
        }
    logger.info("discovery run finished: %s", summary["totals"])
    return summary
