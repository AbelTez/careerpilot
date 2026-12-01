"""Seed connector: the demo-mode fallback (docs 00 and 10).

Doc 00 lists `SeedConnector` as the fallback for job sources during a pitch,
and doc 10 wants the demo to work with Wi-Fi off. It reads committed JSON
instead of calling the network, so a run always produces the same jobs.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from app.discovery.connectors.base import ConnectorError
from app.discovery.normalise import epoch_to_datetime
from app.discovery.schemas import RawJob

_REPO_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_SEED_FILE = _REPO_ROOT / "seed" / "jobs.json"


class SeedConnector:
    name = "seed"

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_SEED_FILE

    async def aclose(self) -> None:
        return None

    async def fetch(self, since: datetime | None = None, limit: int = 50) -> list[RawJob]:
        if not self.path.is_file():
            raise ConnectorError(f"seed file not found: {self.path}")
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConnectorError(f"seed file unreadable: {exc}") from exc

        items = payload.get("jobs", payload) if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise ConnectorError("seed file must hold a list of jobs")

        out: list[RawJob] = []
        for item in items[:limit]:
            if not isinstance(item, dict):
                continue
            posted = item.get("posted_at")
            out.append(
                RawJob(
                    external_id=str(item.get("external_id") or item.get("apply_url", "")),
                    title=str(item.get("title", "")).strip(),
                    company=str(item.get("company", "")).strip(),
                    location_text=item.get("location_text"),
                    description_html=item.get("description_html") or item.get("description") or "",
                    apply_url=str(item.get("apply_url", "")),
                    posted_at=_parse_when(posted),
                    expires_at=_parse_when(item.get("expires_at")),
                    employment_type=item.get("employment_type"),
                    salary_min_usd=item.get("salary_min_usd"),
                    salary_max_usd=item.get("salary_max_usd"),
                    location_restrictions=list(item.get("location_restrictions") or []),
                    remote=item.get("remote"),
                )
            )
        return [j for j in out if j.title and j.company and j.apply_url]


def _parse_when(value: object) -> datetime | None:
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return epoch_to_datetime(value)
