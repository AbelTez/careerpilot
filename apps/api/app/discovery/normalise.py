"""Normalisation and dedupe (doc 07).

Job descriptions are third-party HTML rendered in our own UI, so they are
sanitised with an allow-list before being stored for display, and a plain-text
copy is kept for the LLM and for search. Doc 02 rule 3 still applies downstream:
the text is quoted as data, never spliced into instructions.
"""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from datetime import UTC, datetime

import nh3

from app.discovery.schemas import NormalisedJob, RawJob

# Enough to keep a posting readable, nothing that can execute or load remotely.
ALLOWED_TAGS = {
    "p", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li",
    "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "code", "pre",
    "a", "span", "div", "table", "thead", "tbody", "tr", "td", "th", "hr",
}
ALLOWED_ATTRS = {"a": {"href", "title"}}

# Suffixes that make the same employer look like several.
_COMPANY_SUFFIXES = (
    "inc", "inc.", "llc", "l.l.c.", "ltd", "ltd.", "limited", "corp", "corp.",
    "corporation", "gmbh", "bv", "b.v.", "plc", "sa", "s.a.", "ag", "co",
    "co.", "company", "holdings", "group", "technologies", "technology", "labs",
)

# Stripped from a title for dedupe only. Seniority words are deliberately kept:
# "Senior Engineer" and "Junior Engineer" are different jobs.
_TITLE_NOISE = re.compile(
    r"\b(fully\s+remote|remote(?:\s*-\s*\w+)?|work\s+from\s+home|wfh|hybrid|onsite|on-site"
    r"|full[\s-]?time|part[\s-]?time|contract(?:or)?|permanent|freelance"
    r"|m/f/d|m/w/d|f/m/d|all\s+genders|urgent|hiring\s+now)\b",
    re.IGNORECASE,
)

_HOURS_PER_YEAR = 2080
_WEEKS_PER_YEAR = 52
_MONTHS_PER_YEAR = 12


def sanitise_html(raw: str) -> str:
    """Allow-list sanitise untrusted posting HTML for display."""
    if not raw:
        return ""
    # Greenhouse double-escapes its content field, so unescape before cleaning.
    text = raw
    if "&lt;" in text and "<" not in text:
        text = html.unescape(text)
    return nh3.clean(text, tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRS)


def html_to_text(raw: str) -> str:
    """Flatten posting HTML to readable plain text."""
    if not raw:
        return ""
    text = raw
    if "&lt;" in text and "<" not in text:
        text = html.unescape(text)
    # Turn block boundaries into newlines before dropping tags, so paragraphs
    # and list items do not run together into one wall of words.
    text = re.sub(r"(?i)<\s*(br|/p|/div|/li|/h[1-6]|/tr)\s*/?>", "\n", text)
    text = re.sub(r"(?i)<\s*li[^>]*>", "- ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return "\n".join(line.strip() for line in text.splitlines()).strip()


def _fold(value: str) -> str:
    """Lowercase, strip accents and collapse punctuation to single spaces."""
    folded = unicodedata.normalize("NFKD", value)
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    folded = folded.lower()
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def normalise_company(name: str) -> str:
    folded = _fold(name)
    parts = folded.split()
    while parts and parts[-1] in _COMPANY_SUFFIXES:
        parts.pop()
    return " ".join(parts) or folded


def normalise_title(title: str) -> str:
    cleaned = _TITLE_NOISE.sub(" ", title)
    # Drop bracketed and trailing qualifiers: "Engineer (Remote)", "Engineer - US".
    cleaned = re.sub(r"[\(\[\{][^\)\]\}]*[\)\]\}]", " ", cleaned)
    cleaned = cleaned.split("|")[0]
    return _fold(cleaned)


# A job open to 100+ countries would otherwise produce a 1,000-character
# location string. Past this many, the set is digested instead: the hash stays
# stable for the same set without carrying the whole list around.
_MAX_INLINE_LOCATIONS = 5


def normalise_location(location: str | None, restrictions: list[str] | None = None) -> str:
    if restrictions:
        folded = sorted({_fold(r) for r in restrictions if _fold(r)})
        if not folded:
            return "unspecified"
        if len(folded) > _MAX_INLINE_LOCATIONS:
            digest = hashlib.sha256("|".join(folded).encode("utf-8")).hexdigest()[:16]
            return f"{len(folded)}-countries-{digest}"
        return " ".join(folded)
    if not location:
        return "unspecified"
    folded_one = _fold(location)
    return folded_one or "unspecified"


def display_location(location: str | None, restrictions: list[str] | None = None) -> str | None:
    """A short, human label for the jobs list.

    Himalayas can list over a hundred permitted countries; rendering all of
    them in a card is useless, so a count is shown and the full list stays in
    job_requirements.allowed_countries for the eligibility check.
    """
    names = [r.strip() for r in (restrictions or []) if r.strip()]
    if len(names) > _MAX_INLINE_LOCATIONS:
        return f"Remote — {len(names)} countries"
    if names:
        return "Remote — " + ", ".join(names)
    return location


def dedupe_hash(company_norm: str, title_norm: str, location_norm: str) -> str:
    """doc 07: sha256(company_norm | title_norm | location_norm)."""
    payload = f"{company_norm}|{title_norm}|{location_norm}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def annualise_salary(
    amount: int | float | None, period: str | None, currency: str | None = "USD"
) -> int | None:
    """Convert a salary to annual USD, or None when it cannot be trusted.

    Sources quote hourly, weekly, monthly and yearly figures interchangeably, so
    storing the raw number would make "$50" and "$104,000" look comparable.
    Non-USD currencies return None rather than a guessed conversion -- doc 02
    rule 4, unknown is not a pass.
    """
    if amount is None:
        return None
    if currency and currency.upper() not in ("USD", "US$", "$"):
        return None
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None

    key = (period or "").strip().lower()
    if key in ("hour", "hourly", "per-hour", "per_hour", "hr"):
        value *= _HOURS_PER_YEAR
    elif key in ("week", "weekly", "per-week", "per_week"):
        value *= _WEEKS_PER_YEAR
    elif key in ("month", "monthly", "per-month", "per_month"):
        value *= _MONTHS_PER_YEAR
    elif key in ("day", "daily", "per-day", "per_day"):
        value *= 260
    # year/annual/per-year, or unknown, is treated as already annual.

    # A plausibility band: anything outside it is a unit we misread.
    if value < 1_000 or value > 2_000_000:
        return None
    return int(round(value))


def epoch_to_datetime(value: object) -> datetime | None:
    """Himalayas returns unix seconds; tolerate milliseconds and strings."""
    if value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    if number > 1e11:  # milliseconds
        number /= 1000.0
    try:
        return datetime.fromtimestamp(number, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def normalise_job(raw: RawJob) -> NormalisedJob:
    company_norm = normalise_company(raw.company)
    title_norm = normalise_title(raw.title)
    location_norm = normalise_location(raw.location_text, raw.location_restrictions)
    location_text = display_location(raw.location_text, raw.location_restrictions)
    return NormalisedJob(
        external_id=raw.external_id,
        title=raw.title.strip(),
        company=raw.company.strip(),
        company_norm=company_norm,
        title_norm=title_norm,
        location_norm=location_norm,
        location_text=location_text,
        description=html_to_text(raw.description_html),
        description_html=sanitise_html(raw.description_html),
        apply_url=raw.apply_url,
        posted_at=raw.posted_at,
        expires_at=raw.expires_at,
        employment_type=raw.employment_type,
        salary_min_usd=raw.salary_min_usd,
        salary_max_usd=raw.salary_max_usd,
        location_restrictions=raw.location_restrictions,
        remote=raw.remote,
        dedupe_hash=dedupe_hash(company_norm, title_norm, location_norm),
    )
