"""Greenhouse public job-board connector (doc 07).

Per-company, read-only. Applying through the API would need the employer's own
key, so users always apply on the official posting page.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from app.discovery.connectors.base import ConnectorError
from app.discovery.schemas import RawJob

BOARD_URL = "https://boards-api.greenhouse.io/v1/boards/{company}/jobs"
USER_AGENT = "CareerPilot/0.1 (+https://github.com/AbelTez/careerpilot) job-discovery"

_REMOTE_HINTS = ("remote", "anywhere", "distributed", "work from home")


class GreenhouseConnector:
    """Fetches the boards of a configured list of companies."""

    name = "greenhouse"

    def __init__(
        self,
        companies: list[str],
        *,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.companies = [c.strip() for c in companies if c.strip()]
        self._client = httpx.AsyncClient(
            timeout=timeout,
            transport=transport,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch(self, since: datetime | None = None, limit: int = 50) -> list[RawJob]:
        out: list[RawJob] = []
        failures: list[str] = []
        # Spread the limit across companies so one huge board (GitLab alone
        # returns 240+) cannot crowd out every other company in a run.
        per_company = max(1, limit // max(1, len(self.companies)))

        for company in self.companies:
            if len(out) >= limit:
                break
            try:
                response = await self._client.get(
                    BOARD_URL.format(company=company), params={"content": "true"}
                )
                if response.status_code == 404:
                    failures.append(f"{company}: no board")
                    continue
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                failures.append(f"{company}: {type(exc).__name__}")
                continue

            taken = 0
            for item in payload.get("jobs", []):
                if taken >= per_company or len(out) >= limit:
                    break
                job = self._to_raw(item, company)
                if job is None:
                    continue
                if since and job.posted_at and job.posted_at < since:
                    continue
                out.append(job)
                taken += 1

        if not out and failures:
            raise ConnectorError(f"greenhouse: every board failed ({'; '.join(failures[:5])})")
        return out

    def _to_raw(self, item: Any, company_slug: str) -> RawJob | None:
        if not isinstance(item, dict):
            return None
        title = (item.get("title") or "").strip()
        apply_url = item.get("absolute_url")
        if not (title and apply_url):
            return None

        raw_location = item.get("location")
        location = (
            str(raw_location["name"])
            if isinstance(raw_location, dict) and raw_location.get("name")
            else None
        )
        offices = [
            str(o["name"])
            for o in item.get("offices", [])
            if isinstance(o, dict) and o.get("name")
        ]
        location_text = location or (", ".join(offices) if offices else None)
        haystack = f"{title} {location_text or ''}".lower()

        return RawJob(
            external_id=str(item.get("id") or apply_url),
            title=title,
            company=(item.get("company_name") or company_slug).strip(),
            location_text=location_text,
            description_html=item.get("content") or "",
            apply_url=str(apply_url),
            posted_at=_parse_iso(item.get("first_published") or item.get("updated_at")),
            # Greenhouse has no eligibility field, so this is left unknown for
            # the LLM extraction step rather than guessed here (doc 02 rule 4).
            location_restrictions=[],
            remote=any(hint in haystack for hint in _REMOTE_HINTS) or None,
        )


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
