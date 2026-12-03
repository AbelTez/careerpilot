"""Eligibility rules (doc 06 section 2).

Deliberately plain code, not an LLM call: an exclusion has to be explainable,
reproducible and unit-testable. The demo's strongest moment is a list of jobs
excluded *with reasons*, and a model that occasionally changes its mind cannot
carry that.

Doc 02 rule 4 is the governing principle here: unknown is not a pass. A posting
that does not state where it hires from produces "review", never "eligible".
"""

from __future__ import annotations

import re

from app.intelligence.schemas import EligibilityResult

ELIGIBLE = "eligible"
INELIGIBLE = "ineligible"
REVIEW = "review"

_SENIORITY_ORDER = {"intern": 0, "junior": 1, "mid": 2, "senior": 3}

# Postings write seniority however they like: "entry-level", "Mid-Level",
# "Senior Engineer", "contract". Without folding these, a rule comparing
# against "senior" silently never fires.
_SENIORITY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(intern(ship)?|trainee|student)\b", re.I), "intern"),
    (re.compile(r"\b(junior|jr|entry[\s-]?level|graduate|grad|associate)\b", re.I), "junior"),
    (re.compile(r"\b(mid[\s-]?level|mid|intermediate|regular)\b", re.I), "mid"),
    (re.compile(r"\b(senior|snr|sr|staff|principal|lead|head|director)\b", re.I), "senior"),
]


def normalise_seniority(value: str | None) -> str | None:
    """Fold a posting's seniority wording to intern/junior/mid/senior.

    Checked most-senior-first so "Senior Associate" reads as senior rather than
    junior. Returns None for wording that says nothing about level, such as
    "contract", so it stays unknown instead of being guessed.
    """
    if not value:
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.lower() in _SENIORITY_ORDER:
        return raw.lower()
    for pattern, label in reversed(_SENIORITY_PATTERNS):
        if pattern.search(raw):
            return label
    return None

# Common country spellings mapped to ISO 3166-1 alpha-2, since postings write
# whatever they like and a profile stores a code.
_COUNTRY_ALIASES: dict[str, str] = {
    "united states": "US", "united states of america": "US", "usa": "US", "u.s.": "US",
    "u.s.a.": "US", "us": "US", "america": "US",
    "united kingdom": "GB", "uk": "GB", "great britain": "GB", "england": "GB",
    "britain": "GB", "gb": "GB",
    "ethiopia": "ET", "et": "ET",
    "kenya": "KE", "nigeria": "NG", "ghana": "GH", "rwanda": "RW", "uganda": "UG",
    "tanzania": "TZ", "south africa": "ZA", "egypt": "EG", "morocco": "MA",
    "germany": "DE", "france": "FR", "spain": "ES", "portugal": "PT",
    "netherlands": "NL", "belgium": "BE", "poland": "PL", "ireland": "IE",
    "italy": "IT", "sweden": "SE", "norway": "NO", "denmark": "DK",
    "finland": "FI", "switzerland": "CH", "austria": "AT",
    "canada": "CA", "mexico": "MX", "brazil": "BR", "argentina": "AR",
    "india": "IN", "pakistan": "PK", "bangladesh": "BD", "philippines": "PH",
    "indonesia": "ID", "vietnam": "VN", "singapore": "SG", "japan": "JP",
    "australia": "AU", "new zealand": "NZ", "united arab emirates": "AE",
}

# Phrases that mean "anywhere", so an explicit country list is not needed.
_WORLDWIDE = re.compile(
    r"\b(worldwide|world[\s-]?wide|anywhere|global(?:ly)?|any\s+country"
    r"|no\s+location\s+restriction|fully\s+remote\s+globally)\b",
    re.IGNORECASE,
)

# Regional restrictions a profile country must satisfy.
_REGION_BLOCKS: dict[str, re.Pattern[str]] = {
    "US": re.compile(r"\b(us|u\.s\.|usa|united\s+states)[\s-]*(only|based|residents?)\b", re.I),
    "GB": re.compile(r"\b(uk|united\s+kingdom)[\s-]*(only|based|residents?)\b", re.I),
}

_EU_COUNTRIES = {
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR",
    "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK",
    "SI", "ES", "SE",
}
_EU_ONLY = re.compile(r"\b(eu|european\s+union|eea|europe)[\s-]*(only|based|residents?)\b", re.I)


# Reverse of the alias map, for rendering a code back as a name. The fact list
# is the generator's only source of truth, so a bare code is dangerous: asked
# to write from "Based in ET", a model rendered it as "based in Eastern Time".
_CODE_TO_NAME: dict[str, str] = {}
for _name, _code in _COUNTRY_ALIASES.items():
    # Prefer the longest spelling, which is the real country name rather than
    # an abbreviation like "usa" or "uk".
    if _code not in _CODE_TO_NAME or len(_name) > len(_CODE_TO_NAME[_code]):
        _CODE_TO_NAME[_code] = _name


def country_name(code: str | None) -> str | None:
    """A human country name for an ISO code, or the code if we do not know it."""
    if not code:
        return None
    cleaned = code.strip()
    if not cleaned:
        return None
    name = _CODE_TO_NAME.get(cleaned.upper())
    if not name:
        return cleaned
    # Title case, but leave connecting words lowercase so a CV does not read
    # "United States Of America".
    small = {"of", "and", "the"}
    words = name.split()
    return " ".join(
        w.title() if i == 0 or w not in small else w for i, w in enumerate(words)
    )


def to_country_code(value: str | None) -> str | None:
    """Best-effort ISO alpha-2 for a country name or code."""
    if not value:
        return None
    raw = value.strip()
    if not raw:
        return None
    if len(raw) == 2 and raw.isalpha():
        return raw.upper()
    return _COUNTRY_ALIASES.get(raw.lower())


def _allowed_codes(countries: list[str] | None) -> set[str]:
    codes: set[str] = set()
    for name in countries or []:
        code = to_country_code(name)
        if code:
            codes.add(code)
    return codes


def check_eligibility(
    *,
    profile_country: str | None,
    profile_seniority: str | None,
    allowed_countries: list[str] | None,
    work_authorization: str | None,
    required_seniority: str | None = None,
) -> EligibilityResult:
    """Decide whether a candidate may apply, and say why.

    Order matters: a hard exclusion is reported before a soft one, so the
    reason a candidate sees is the real blocker rather than an incidental
    mismatch.
    """
    auth = (work_authorization or "").strip()
    profile_code = to_country_code(profile_country)
    allowed = _allowed_codes(allowed_countries)

    worldwide = bool(_WORLDWIDE.search(auth)) or "worldwide" in {
        c.lower() for c in (allowed_countries or [])
    }

    # 1. An explicit country list is the strongest signal either way.
    if allowed:
        if profile_code is None:
            return EligibilityResult(
                status=REVIEW,
                reasons=[
                    "This role lists specific hiring countries, but your profile "
                    "has no country set. Add it to get an accurate answer."
                ],
            )
        if profile_code in allowed:
            return EligibilityResult(
                status=ELIGIBLE,
                reasons=[f"Listing hires from your country ({profile_code})."],
            )
        shown = ", ".join(sorted(allowed)[:6])
        more = f" and {len(allowed) - 6} more" if len(allowed) > 6 else ""
        return EligibilityResult(
            status=INELIGIBLE,
            reasons=[f"Hires from {shown}{more} — not {profile_code}."],
        )

    # 2. Regional "X only" wording, with no list to check against.
    for code, pattern in _REGION_BLOCKS.items():
        if pattern.search(auth):
            if profile_code == code:
                return EligibilityResult(
                    status=ELIGIBLE, reasons=[f"Requires {code}, which matches your profile."]
                )
            return EligibilityResult(
                status=INELIGIBLE,
                reasons=[f"Requires {auth} work authorisation."],
            )

    if _EU_ONLY.search(auth):
        if profile_code in _EU_COUNTRIES:
            return EligibilityResult(
                status=ELIGIBLE, reasons=["Requires EU authorisation, which you have."]
            )
        return EligibilityResult(
            status=INELIGIBLE, reasons=[f"Requires {auth} work authorisation."]
        )

    # 3. Seniority is a hard gate only in the direction doc 06 states: a senior
    #    role is closed to an intern or junior. The reverse is not an exclusion,
    #    it just scores lower.
    required = normalise_seniority(required_seniority) or ""
    candidate = normalise_seniority(profile_seniority) or ""
    if (
        required == "senior"
        and candidate in ("intern", "junior")
        and candidate in _SENIORITY_ORDER
    ):
        return EligibilityResult(
            status=INELIGIBLE,
            reasons=[f"Senior role; your profile is {candidate}."],
        )

    # 4. Stated as open to everyone.
    if worldwide:
        return EligibilityResult(
            status=ELIGIBLE, reasons=["Listing is open to candidates worldwide."]
        )

    # 5. Nothing stated. Doc 02 rule 4: unknown is not a pass.
    return EligibilityResult(
        status=REVIEW,
        reasons=["Hiring location not stated — check before applying."],
    )


# ---------------------------------------------------------------------------
# Deterministic text scan
#
# Measured on real postings, llama3.2:3b returned work_authorization="unknown"
# for a posting whose body said "Open to candidates worldwide" in bold. A
# regex over the text is free, exact, reproducible, and hands back the sentence
# itself as the evidence quote doc 06 asks for. The model only has to answer
# where the wording is genuinely ambiguous.

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?\n])\s+")

_ELIGIBILITY_PHRASES: list[tuple[re.Pattern[str], str]] = [
    # Most specific first: "US only" must win over a bare "remote".
    (re.compile(r"\b(?:must\s+be\s+)?(?:located|based|resident|authori[sz]ed)\s+"
                r"in\s+the\s+(?:us|u\.s\.|usa|united\s+states)\b", re.I), "US only"),
    (
        re.compile(
            r"\b(us|u\.s\.|usa|united\s+states)[\s-]*(only|based|residents?\s+only)\b", re.I
        ),
        "US only",
    ),
    (
        re.compile(r"\b(uk|united\s+kingdom)[\s-]*(only|based|residents?\s+only)\b", re.I),
        "UK only",
    ),
    (
        re.compile(r"\b(eu|european\s+union|eea)[\s-]*(only|based|residents?\s+only)\b", re.I),
        "EU only",
    ),
    (
        re.compile(r"\bwork\s+authori[sz]ation\s+in\s+the\s+(us|united\s+states)\b", re.I),
        "US only",
    ),
    (
        re.compile(
            r"\b(open\s+to\s+(?:candidates\s+)?(?:from\s+)?)?(worldwide|world[\s-]?wide)\b",
            re.I,
        ),
        "worldwide",
    ),
    (re.compile(r"\bremote\s*[-\u2013\u2014]\s*worldwide\b", re.I), "worldwide"),
    (re.compile(r"\bhire\s+(?:from\s+)?anywhere\b", re.I), "worldwide"),
    (re.compile(r"\bwork\s+from\s+anywhere\b", re.I), "worldwide"),
    (re.compile(r"\bany\s+country\b", re.I), "worldwide"),
    (re.compile(r"\bglobally\s+remote\b", re.I), "worldwide"),
]


def scan_posting_eligibility(text: str | None) -> tuple[str, str] | None:
    """Find an explicit eligibility statement in a posting.

    Returns (work_authorization, evidence_sentence), or None when the posting
    says nothing we can rely on -- which leaves the verdict at "review", per
    doc 02 rule 4.
    """
    if not text:
        return None
    body = text[:12_000]
    for sentence in _SENTENCE_SPLIT.split(body):
        trimmed = " ".join(sentence.split())
        if not trimmed or len(trimmed) > 400:
            continue
        for pattern, verdict in _ELIGIBILITY_PHRASES:
            if pattern.search(trimmed):
                return verdict, trimmed[:200]
    return None
