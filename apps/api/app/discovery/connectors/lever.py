"""Lever public postings connector (doc 07).

Per-company and read-only, same rules as Greenhouse. Coverage is thin in
practice: of eleven company slugs probed while building this, only one had live
postings, so the company list is configuration and a run that finds nothing
here is normal rather than a failure.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from app.discovery.connectors.base import ConnectorError
from app.discovery.normalise import annualise_salary, epoch_to_datetime
from app.discovery.schemas import RawJob

POSTINGS_URL = "https://api.lever.co/v0/postings/{company}"
USER_AGENT = "CareerPilot/0.1 (+https://github.com/AbelTez/careerpilot) job-discovery"


class LeverConnector:
    name = "lever"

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
        per_company = max(1, limit // max(1, len(self.companies)))

        for company in self.companies:
            if len(out) >= limit:
                break
            try:
                response = await self._client.get(
                    POSTINGS_URL.format(company=company), params={"mode": "json"}
                )
                if response.status_code == 404:
                    failures.append(f"{company}: no board")
                    continue
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                failures.append(f"{company}: {type(exc).__name__}")
                continue

            if not isinstance(payload, list):
                failures.append(f"{company}: unexpected shape")
                continue

            taken = 0
            for item in payload:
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
            raise ConnectorError(f"lever: every board failed ({'; '.join(failures[:5])})")
        return out

    def _to_raw(self, item: Any, company_slug: str) -> RawJob | None:
        if not isinstance(item, dict):
            return None
        title = (item.get("text") or "").strip()
        apply_url = item.get("hostedUrl") or item.get("applyUrl")
        if not (title and apply_url):
            return None

        categories = item.get("categories") or {}
        location = categories.get("location") if isinstance(categories, dict) else None
        commitment = categories.get("commitment") if isinstance(categories, dict) else None
        workplace = (item.get("workplaceType") or "").lower()

        salary = item.get("salaryRange") or {}
        interval = salary.get("interval") if isinstance(salary, dict) else None
        currency = salary.get("currency") if isinstance(salary, dict) else None

        return RawJob(
            external_id=str(item.get("id") or apply_url),
            title=title,
            company=company_slug,
            location_text=location,
            description_html=item.get("descriptionBody") or item.get("description") or "",
            apply_url=str(apply_url),
            posted_at=epoch_to_datetime(item.get("createdAt")),
            employment_type=commitment,
            salary_min_usd=annualise_salary(
                salary.get("min") if isinstance(salary, dict) else None, interval, currency
            ),
            salary_max_usd=annualise_salary(
                salary.get("max") if isinstance(salary, dict) else None, interval, currency
            ),
            location_restrictions=[],
            remote=workplace == "remote" or None,
        )
