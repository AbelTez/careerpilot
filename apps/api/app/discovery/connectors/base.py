"""The connector contract (doc 07).

Only public, permitted sources. We never republish postings as our own board:
every job keeps its source attribution and its original apply URL, and the user
applies on the employer's page.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from app.discovery.schemas import RawJob


@runtime_checkable
class JobConnector(Protocol):
    name: str

    async def fetch(self, since: datetime | None = None, limit: int = 50) -> list[RawJob]: ...

    async def aclose(self) -> None: ...


class ConnectorError(RuntimeError):
    """A source could not be fetched. One failure must not end a whole run."""
