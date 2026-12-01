"""Builds connectors from the job_sources table.

Which sources exist, and which companies each covers, is data rather than code
(doc 07: "keep a job_sources.config list of ~50 remote-friendly companies"),
so the list can grow without a deploy.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.discovery.connectors.base import JobConnector
from app.discovery.connectors.greenhouse import GreenhouseConnector
from app.discovery.connectors.himalayas import HimalayasConnector
from app.discovery.connectors.lever import LeverConnector
from app.discovery.connectors.seed import SeedConnector
from app.discovery.models import JobSource

logger = logging.getLogger("careerpilot.discovery")

# Remote-friendly companies known to hire internationally. Doc 07 calls this a
# data asset worth growing: "companies verified to hire from Africa".
GREENHOUSE_COMPANIES = [
    "gitlab", "sourcegraph", "doximity", "cloudflare", "airbnb",
    "dropbox", "discord", "reddit", "robinhood", "mongodb",
    "elastic", "hashicorp", "grafanalabs", "mozilla", "duolingo",
]

# Lever coverage is thin in practice: of eleven slugs probed, only one had live
# postings. The list stays configurable and an empty result is not a failure.
LEVER_COMPANIES = ["leverdemo"]

DEFAULT_SOURCES: list[dict[str, Any]] = [
    {"name": "himalayas", "kind": "api", "config": {}, "enabled": True},
    {
        "name": "greenhouse",
        "kind": "ats",
        "config": {"companies": GREENHOUSE_COMPANIES},
        "enabled": True,
    },
    {"name": "lever", "kind": "ats", "config": {"companies": LEVER_COMPANIES}, "enabled": True},
    # Off by default; DEMO_MODE turns it on as the offline fallback.
    {"name": "seed", "kind": "seed", "config": {}, "enabled": False},
]


async def ensure_default_sources(db: AsyncSession) -> None:
    """Insert the built-in sources once, leaving any edited config alone."""
    for source in DEFAULT_SOURCES:
        await db.execute(
            insert(JobSource)
            .values(
                name=source["name"],
                kind=source["kind"],
                config=source["config"],
                enabled=source["enabled"],
            )
            .on_conflict_do_nothing(index_elements=[JobSource.name])
        )
    await db.commit()


def build_connector(source: JobSource) -> JobConnector | None:
    """Instantiate the connector a job_sources row describes."""
    config = source.config or {}
    companies = [str(c) for c in config.get("companies", [])]

    match source.name:
        case "himalayas":
            return HimalayasConnector()
        case "greenhouse":
            return GreenhouseConnector(companies or GREENHOUSE_COMPANIES)
        case "lever":
            return LeverConnector(companies or LEVER_COMPANIES)
        case "seed":
            return SeedConnector(config.get("path"))
        case _:
            logger.warning("No connector implementation for source %r", source.name)
            return None


async def active_sources(db: AsyncSession, names: list[str] | None = None) -> list[JobSource]:
    """Enabled sources, optionally filtered to an explicit list."""
    stmt = select(JobSource).where(JobSource.enabled.is_(True)).order_by(JobSource.id)
    if names:
        stmt = select(JobSource).where(JobSource.name.in_(names)).order_by(JobSource.id)
    return list((await db.scalars(stmt)).all())
