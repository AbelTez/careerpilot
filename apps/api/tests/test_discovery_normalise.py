"""Normalisation and dedupe (doc 07). Pure functions, no network."""

from __future__ import annotations

from datetime import UTC, datetime

from app.discovery.normalise import (
    annualise_salary,
    dedupe_hash,
    display_location,
    epoch_to_datetime,
    html_to_text,
    normalise_company,
    normalise_job,
    normalise_location,
    normalise_title,
    sanitise_html,
)
from app.discovery.schemas import RawJob

# -- company ---------------------------------------------------------------

def test_company_suffixes_collapse_to_one_employer() -> None:
    for variant in ("Acme Inc", "Acme Inc.", "ACME LLC", "Acme Ltd.", "acme  limited"):
        assert normalise_company(variant) == "acme"


def test_company_accents_are_folded() -> None:
    assert normalise_company("Zürich Technologies") == "zurich"


def test_company_never_normalises_to_nothing() -> None:
    # Stripping every token would make unrelated companies collide.
    assert normalise_company("Group") == "group"


# -- title -----------------------------------------------------------------

def test_title_drops_work_arrangement_noise() -> None:
    assert normalise_title("Backend Engineer (Remote)") == "backend engineer"
    assert normalise_title("Backend Engineer - Fully Remote") == "backend engineer"
    assert normalise_title("Backend Engineer | Up to $90k") == "backend engineer"
    assert normalise_title("Backend Engineer, Full-Time") == "backend engineer"


def test_title_keeps_seniority_because_it_changes_the_job() -> None:
    assert normalise_title("Senior Backend Engineer") != normalise_title(
        "Junior Backend Engineer"
    )
    assert "senior" in normalise_title("Senior Backend Engineer")


# -- location --------------------------------------------------------------

def test_location_restrictions_are_order_independent() -> None:
    a = normalise_location(None, ["Kenya", "Ethiopia", "Nigeria"])
    b = normalise_location(None, ["Nigeria", "Kenya", "Ethiopia"])
    assert a == b


def test_long_restriction_lists_are_digested_not_inlined() -> None:
    """A job open to 100+ countries must not produce a 1,000-char key."""
    many = [f"Country{i}" for i in range(105)]
    norm = normalise_location(None, many)
    assert len(norm) < 60
    assert norm.startswith("105-countries-")


def test_display_location_summarises_long_lists() -> None:
    assert display_location(None, ["Ethiopia", "Kenya"]) == "Remote — Ethiopia, Kenya"
    assert display_location(None, [f"C{i}" for i in range(42)]) == "Remote — 42 countries"
    assert display_location("Berlin, Germany", []) == "Berlin, Germany"


def test_missing_location_is_explicit() -> None:
    assert normalise_location(None, None) == "unspecified"


# -- dedupe ----------------------------------------------------------------

def test_dedupe_hash_is_stable_and_discriminating() -> None:
    a = dedupe_hash("acme", "backend engineer", "worldwide")
    assert a == dedupe_hash("acme", "backend engineer", "worldwide")
    assert a != dedupe_hash("acme", "senior backend engineer", "worldwide")
    assert a != dedupe_hash("other", "backend engineer", "worldwide")
    assert a != dedupe_hash("acme", "backend engineer", "united states")


def test_the_same_job_from_two_sources_dedupes() -> None:
    """The point of the hash: one posting listed twice is one job."""
    one = normalise_job(
        RawJob(
            external_id="gh-1",
            title="Backend Engineer (Remote)",
            company="Acme Inc.",
            location_text="Remote",
            apply_url="https://boards.greenhouse.io/acme/jobs/1",
        )
    )
    two = normalise_job(
        RawJob(
            external_id="him-9",
            title="Backend Engineer - Fully Remote",
            company="Acme LLC",
            location_text="Remote",
            apply_url="https://himalayas.app/jobs/acme-backend",
        )
    )
    assert one.dedupe_hash == two.dedupe_hash


# -- salary ----------------------------------------------------------------

def test_salary_periods_are_annualised() -> None:
    assert annualise_salary(50, "hourly") == 104_000
    assert annualise_salary(5_000, "monthly") == 60_000
    assert annualise_salary(2_000, "weekly") == 104_000
    assert annualise_salary(90_000, "yearly") == 90_000
    assert annualise_salary(90_000, None) == 90_000


def test_non_usd_salary_is_dropped_rather_than_guessed() -> None:
    """Doc 02 rule 4: unknown is not a pass. A fake conversion is worse."""
    assert annualise_salary(90_000, "yearly", "EUR") is None
    assert annualise_salary(90_000, "yearly", "USD") == 90_000


def test_implausible_salaries_are_rejected() -> None:
    assert annualise_salary(12, "yearly") is None       # a unit we misread
    assert annualise_salary(50_000_000, "yearly") is None
    assert annualise_salary(0, "hourly") is None
    assert annualise_salary(None, "hourly") is None


# -- html ------------------------------------------------------------------

def test_sanitise_strips_scripts_and_event_handlers() -> None:
    hostile = (
        '<p onclick="steal()">Great role</p>'
        "<script>fetch('http://evil')</script>"
        '<img src=x onerror="alert(1)">'
        '<a href="https://example.com/apply">Apply</a>'
    )
    clean = sanitise_html(hostile)
    assert "script" not in clean.lower()
    assert "onclick" not in clean.lower()
    assert "onerror" not in clean.lower()
    assert "Great role" in clean
    assert 'href="https://example.com/apply"' in clean


def test_greenhouse_double_escaped_html_is_decoded() -> None:
    escaped = "&lt;p&gt;We are hiring&lt;/p&gt;"
    assert "We are hiring" in html_to_text(escaped)
    assert "&lt;" not in sanitise_html(escaped)


def test_html_to_text_keeps_structure_readable() -> None:
    text = html_to_text("<h3>Requirements</h3><ul><li>Python</li><li>Docker</li></ul>")
    assert "Requirements" in text
    assert "- Python" in text
    assert "- Docker" in text
    assert "<" not in text


def test_empty_html_is_handled() -> None:
    assert html_to_text("") == ""
    assert sanitise_html("") == ""


# -- timestamps ------------------------------------------------------------

def test_epoch_accepts_seconds_and_milliseconds() -> None:
    assert epoch_to_datetime(1_700_000_000) == datetime.fromtimestamp(
        1_700_000_000, tz=UTC
    )
    assert epoch_to_datetime(1_700_000_000_000) == datetime.fromtimestamp(
        1_700_000_000, tz=UTC
    )
    assert epoch_to_datetime(0) is None
    assert epoch_to_datetime(None) is None
    assert epoch_to_datetime("not a number") is None
