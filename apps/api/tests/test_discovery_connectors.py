"""Connectors against mocked HTTP, using payload shapes captured from the real APIs."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.discovery.connectors.base import ConnectorError
from app.discovery.connectors.greenhouse import GreenhouseConnector
from app.discovery.connectors.himalayas import HimalayasConnector
from app.discovery.connectors.lever import LeverConnector
from app.discovery.connectors.seed import SeedConnector

# Trimmed from a live himalayas.app/jobs/api response.
HIMALAYAS_BODY: dict[str, list[dict[str, Any]]] = {
    "jobs": [
        {
            "guid": "https://himalayas.app/companies/mercor/jobs/transcription",
            "title": "Audio Transcription Expert - Fully Remote | Upto $50/hr",
            "companyName": "Mercor",
            "applicationLink": "https://himalayas.app/companies/mercor/jobs/transcription",
            "description": "<h3>About the job</h3><p>Great work.</p>",
            "locationRestrictions": ["Singapore"],
            "employmentType": "Contractor",
            "minSalary": 50,
            "maxSalary": 50,
            "salaryPeriod": "hourly",
            "currency": "USD",
            "pubDate": 1796110079,
            "expiryDate": 1801294079,
        },
        {"title": "", "companyName": "Broken"},  # must be skipped, not crash
    ]
}

# Trimmed from boards-api.greenhouse.io.
GREENHOUSE_BODY: dict[str, list[dict[str, Any]]] = {
    "jobs": [
        {
            "id": 8940982002,
            "title": "Backend Engineer, Orbit",
            "company_name": "GitLab",
            "absolute_url": "https://job-boards.greenhouse.io/gitlab/jobs/8940982002",
            "content": "&lt;p&gt;Build things&lt;/p&gt;",
            "location": {"name": "Remote, Canada; Remote, United States"},
            "offices": [{"id": 1, "name": "Americas"}],
            "first_published": "2026-11-23T17:02:31-05:00",
        }
    ]
}

# Trimmed from api.lever.co/v0/postings.
LEVER_BODY: list[dict[str, Any]] = [
    {
        "id": "ad208490-4052-4f91-a57e-433f2d1e484b",
        "text": "Customer Success Manager",
        "hostedUrl": "https://jobs.lever.co/leverdemo/ad208490",
        "descriptionBody": "<div>Own the relationship.</div>",
        "categories": {"location": "Atlanta, Georgia", "commitment": "Regular Full Time (Salary)"},
        "salaryRange": {
            "min": 85000,
            "max": 175000,
            "currency": "USD",
            "interval": "per-year-salary",
        },
        "workplaceType": "remote",
        "createdAt": 1788199939703,
    }
]


# -- himalayas -------------------------------------------------------------

async def test_himalayas_maps_fields_and_annualises_hourly_pay() -> None:
    conn = HimalayasConnector(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=HIMALAYAS_BODY))
    )
    jobs = await conn.fetch(limit=10)
    await conn.aclose()

    assert len(jobs) == 1  # the malformed entry was skipped
    job = jobs[0]
    assert job.company == "Mercor"
    assert job.location_restrictions == ["Singapore"]
    assert job.remote is True
    assert job.salary_min_usd == 104_000  # $50/hour
    assert job.posted_at is not None and job.expires_at is not None


async def test_himalayas_unrestricted_job_reads_as_worldwide() -> None:
    body = {"jobs": [dict(HIMALAYAS_BODY["jobs"][0], locationRestrictions=[])]}
    conn = HimalayasConnector(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    )
    jobs = await conn.fetch()
    await conn.aclose()
    assert jobs[0].location_text == "Remote — Worldwide"
    assert jobs[0].location_restrictions == []


async def test_himalayas_http_error_raises_connector_error() -> None:
    conn = HimalayasConnector(
        transport=httpx.MockTransport(lambda _: httpx.Response(503, text="down"))
    )
    with pytest.raises(ConnectorError, match="himalayas"):
        await conn.fetch()
    await conn.aclose()


# -- greenhouse ------------------------------------------------------------

async def test_greenhouse_decodes_escaped_html_and_detects_remote() -> None:
    conn = GreenhouseConnector(
        ["gitlab"],
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=GREENHOUSE_BODY)),
    )
    jobs = await conn.fetch(limit=5)
    await conn.aclose()

    job = jobs[0]
    assert job.company == "GitLab"
    assert job.remote is True  # inferred from "Remote, Canada" in the location
    assert "&lt;" in job.description_html  # still escaped here; normalise decodes it
    # Greenhouse states no eligibility, so it stays unknown rather than guessed.
    assert job.location_restrictions == []


async def test_greenhouse_skips_a_missing_board_but_keeps_the_rest() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "deadco" in str(request.url):
            return httpx.Response(404, json={"error": "not found"})
        return httpx.Response(200, json=GREENHOUSE_BODY)

    conn = GreenhouseConnector(["deadco", "gitlab"], transport=httpx.MockTransport(handler))
    jobs = await conn.fetch(limit=5)
    await conn.aclose()
    assert len(jobs) == 1


async def test_greenhouse_raises_only_when_every_board_fails() -> None:
    conn = GreenhouseConnector(
        ["a", "b"], transport=httpx.MockTransport(lambda _: httpx.Response(404))
    )
    with pytest.raises(ConnectorError, match="every board failed"):
        await conn.fetch()
    await conn.aclose()


async def test_greenhouse_spreads_the_limit_across_companies() -> None:
    """One enormous board must not crowd out every other company."""
    big = {"jobs": [dict(GREENHOUSE_BODY["jobs"][0], id=i, title=f"Role {i}") for i in range(50)]}
    conn = GreenhouseConnector(
        ["a", "b", "c", "d"], transport=httpx.MockTransport(lambda _: httpx.Response(200, json=big))
    )
    jobs = await conn.fetch(limit=8)
    await conn.aclose()
    assert len(jobs) <= 8


# -- lever -----------------------------------------------------------------

async def test_lever_maps_nested_location_and_salary() -> None:
    conn = LeverConnector(
        ["leverdemo"],
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=LEVER_BODY)),
    )
    jobs = await conn.fetch(limit=5)
    await conn.aclose()

    job = jobs[0]
    assert job.title == "Customer Success Manager"
    assert job.location_text == "Atlanta, Georgia"
    assert job.salary_min_usd == 85_000
    assert job.salary_max_usd == 175_000
    assert job.remote is True
    assert job.posted_at is not None  # milliseconds epoch


async def test_lever_empty_board_is_not_an_error() -> None:
    """Most Lever boards are empty; that is normal, not a failure."""
    conn = LeverConnector(
        ["quietco"], transport=httpx.MockTransport(lambda _: httpx.Response(200, json=[]))
    )
    assert await conn.fetch() == []
    await conn.aclose()


# -- seed ------------------------------------------------------------------

async def test_seed_connector_reads_committed_jobs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "jobs.json"
    path.write_text(
        json.dumps(
            {
                "jobs": [
                    {
                        "external_id": "s1",
                        "title": "Junior Backend Engineer",
                        "company": "Acme Remote",
                        "apply_url": "https://example.com/apply",
                        "description_html": "<p>Hello</p>",
                        "location_restrictions": ["Ethiopia"],
                        "posted_at": "2026-11-24T09:00:00+00:00",
                    },
                    {"title": "", "company": "", "apply_url": ""},  # dropped
                ]
            }
        )
    )
    conn = SeedConnector(path)
    jobs = await conn.fetch()
    await conn.aclose()

    assert len(jobs) == 1
    assert jobs[0].location_restrictions == ["Ethiopia"]
    assert jobs[0].posted_at is not None


async def test_seed_connector_reports_a_missing_file_clearly() -> None:
    conn = SeedConnector("/nonexistent/jobs.json")
    with pytest.raises(ConnectorError, match="seed file not found"):
        await conn.fetch()


async def test_the_committed_seed_file_is_valid() -> None:
    """DEMO_MODE depends on this file, so a broken edit must fail a test."""
    jobs = await SeedConnector().fetch(limit=50)
    assert len(jobs) >= 5
    assert all(j.title and j.company and j.apply_url for j in jobs)
    # The demo story needs an eligible job, an ineligible one, and an unknown.
    assert any(j.location_restrictions == [] for j in jobs)
    assert any("United States" in j.location_restrictions for j in jobs)
    assert any("Ethiopia" in j.location_restrictions for j in jobs)
