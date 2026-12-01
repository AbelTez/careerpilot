"""Himalayas remote-jobs connector (doc 07).

The most useful source in the pipeline, because it publishes
`locationRestrictions` per posting. That is the eligibility answer as data,
so the "accepts applicants from Ethiopia" check does not need an LLM.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from app.discovery.connectors.base import ConnectorError
from app.discovery.normalise import annualise_salary, epoch_to_datetime
from app.discovery.schemas import RawJob

API_URL = "https://himalayas.app/jobs/api"
# Attribution is a licence condition, and identifying ourselves is good manners.
USER_AGENT = "CareerPilot/0.1 (+https://github.com/AbelTez/careerpilot) job-discovery"


class HimalayasConnector:
    name = "himalayas"

    def __init__(
        self,
        *,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            timeout=timeout,
            transport=transport,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch(self, since: datetime | None = None, limit: int = 50) -> list[RawJob]:
        try:
            response = await self._client.get(API_URL, params={"limit": min(limit, 100)})
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise ConnectorError(f"himalayas: {exc}") from exc
        except ValueError as exc:
            raise ConnectorError(f"himalayas returned non-JSON: {exc}") from exc

        jobs = payload.get("jobs") if isinstance(payload, dict) else payload
        if not isinstance(jobs, list):
            raise ConnectorError("himalayas: unexpected payload shape")

        out: list[RawJob] = []
        for item in jobs:
            job = self._to_raw(item)
            if job is None:
                continue
            if since and job.posted_at and job.posted_at < since:
                continue
            out.append(job)
        return out

    def _to_raw(self, item: Any) -> RawJob | None:
        if not isinstance(item, dict):
            return None
        title = (item.get("title") or "").strip()
        company = (item.get("companyName") or "").strip()
        apply_url = item.get("applicationLink") or item.get("guid")
        if not (title and company and apply_url):
            return None

        restrictions = [
            str(r).strip()
            for r in (item.get("locationRestrictions") or [])
            if str(r).strip()
        ]
        period = item.get("salaryPeriod")
        currency = item.get("currency")

        return RawJob(
            external_id=str(item.get("guid") or apply_url),
            title=title,
            company=company,
            # "Worldwide" is the honest rendering of an unrestricted remote job.
            location_text=", ".join(restrictions) if restrictions else "Remote — Worldwide",
            description_html=item.get("description") or item.get("excerpt") or "",
            apply_url=str(apply_url),
            posted_at=epoch_to_datetime(item.get("pubDate")),
            expires_at=epoch_to_datetime(item.get("expiryDate")),
            employment_type=item.get("employmentType"),
            salary_min_usd=annualise_salary(item.get("minSalary"), period, currency),
            salary_max_usd=annualise_salary(item.get("maxSalary"), period, currency),
            location_restrictions=restrictions,
            remote=True,
        )
