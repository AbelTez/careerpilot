"""Field mapping for ATS forms (doc 14).

Labels first, CSS second. Selectors change whenever an ATS ships a redesign,
but the words next to a box ("First Name") are what the form is *for*, so they
are far more stable. Each field therefore carries a list of label patterns and
a list of CSS fallbacks, tried in that order.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """One form field we know how to fill."""

    key: str
    labels: tuple[str, ...]
    css: tuple[str, ...] = ()
    kind: str = "text"  # text | file | select | url


# Ordered most-specific-first: "Last Name" must not be matched by a loose
# pattern for "Name".
TEXT_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(
        "first_name",
        ("first name", "given name", "forename"),
        ("input#first_name", "input[name='first_name']", "input[autocomplete='given-name']"),
    ),
    FieldSpec(
        "last_name",
        ("last name", "family name", "surname"),
        ("input#last_name", "input[name='last_name']", "input[autocomplete='family-name']"),
    ),
    FieldSpec(
        "full_name",
        ("full name", "your name", "name"),
        ("input#name", "input[name='name']"),
    ),
    FieldSpec(
        "email",
        ("email address", "email", "e-mail"),
        ("input#email", "input[type='email']", "input[name='email']"),
    ),
    FieldSpec(
        "phone",
        ("phone number", "phone", "mobile", "telephone"),
        ("input#phone", "input[type='tel']", "input[name='phone']"),
    ),
    FieldSpec(
        "location",
        ("current location", "location", "city", "where are you based"),
        ("input#location", "input[name='location']"),
    ),
    FieldSpec(
        "linkedin",
        ("linkedin profile", "linkedin url", "linkedin"),
        ("input#linkedin", "input[name='linkedin']",
         "input[autocomplete='custom-question-linkedin-profile']"),
        kind="url",
    ),
    FieldSpec(
        "github",
        ("github profile", "github url", "github"),
        ("input#github", "input[name='github']"),
        kind="url",
    ),
    FieldSpec(
        "website",
        ("website", "portfolio", "personal site"),
        ("input#website", "input[name='website']"),
        kind="url",
    ),
)

FILE_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(
        "resume",
        ("resume/cv", "resume", "cv", "upload resume"),
        ("input[type='file']#resume", "input[type='file'][name='resume']"),
        kind="file",
    ),
    FieldSpec(
        "cover_letter",
        ("cover letter", "covering letter"),
        ("input[type='file']#cover_letter", "input[type='file'][name='cover_letter']"),
        kind="file",
    ),
)

# Questions a profile can answer without judgement. Anything else is handed to
# the user (doc 14 rule 5), which is the behaviour the demo is built around.
KNOWN_QUESTIONS: tuple[tuple[str, str], ...] = (
    (r"legally\s+authori[sz]ed\s+to\s+work", "work_authorization"),
    (r"require\s+(visa|sponsorship)", "needs_sponsorship"),
    (r"notice\s+period", "notice_period"),
    (r"salary\s+expectation", "salary_expectation"),
    (r"years\s+of\s+experience", "years_experience"),
    (r"how\s+did\s+you\s+hear", "referral_source"),
)

# Signals that a person must take over (doc 14 rule 5).
CAPTCHA_MARKERS: tuple[str, ...] = (
    "i'm not a robot",
    "i am not a robot",
    "recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "verify you are human",
)

LOGIN_MARKERS: tuple[str, ...] = (
    "sign in to continue",
    "log in to apply",
    "create an account to apply",
    "password",
)


def normalise_label(text: str) -> str:
    """Fold a label for comparison: lowercase, no required marker, no padding."""
    cleaned = text.replace("*", " ").replace(" ", " ")
    cleaned = re.sub(r"\(.*?\)", " ", cleaned)
    cleaned = re.sub(r"[^a-z0-9/'\- ]", " ", cleaned.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def match_field(label: str, specs: tuple[FieldSpec, ...]) -> FieldSpec | None:
    """Find the spec whose label patterns best fit this label.

    Exact matches win outright; otherwise the longest matching pattern wins, so
    "linkedin profile" beats a bare "linkedin" and "last name" is never taken
    by a loose "name".
    """
    folded = normalise_label(label)
    if not folded:
        return None

    best: tuple[int, FieldSpec] | None = None
    for spec in specs:
        for pattern in spec.labels:
            if folded == pattern:
                return spec
            if pattern in folded:
                score = len(pattern)
                if best is None or score > best[0]:
                    best = (score, spec)
    return best[1] if best else None


def known_question_key(label: str) -> str | None:
    """Map a custom question to an approved-answer key, or None."""
    folded = normalise_label(label)
    for pattern, key in KNOWN_QUESTIONS:
        if re.search(pattern, folded):
            return key
    return None


def looks_like_captcha(text: str) -> bool:
    lowered = (text or "").lower()
    return any(marker in lowered for marker in CAPTCHA_MARKERS)


def looks_like_login_wall(text: str) -> bool:
    lowered = (text or "").lower()
    return any(marker in lowered for marker in LOGIN_MARKERS)


def profile_values(
    *,
    full_name: str | None,
    email: str | None,
    phone: str | None,
    location: str | None,
    links: dict[str, str] | None,
) -> dict[str, str]:
    """The values the assistant is allowed to type, from the profile only."""
    first, _, last = (full_name or "").partition(" ")
    out: dict[str, str] = {
        "first_name": first.strip(),
        "last_name": last.strip(),
        "full_name": (full_name or "").strip(),
        "email": (email or "").strip(),
        "phone": (phone or "").strip(),
        "location": (location or "").strip(),
    }
    for key in ("linkedin", "github", "website"):
        value = (links or {}).get(key)
        if value:
            out[key] = str(value).strip()
    return {k: v for k, v in out.items() if v}
