"""Eligibility rules (doc 06 section 2).

The governing rule is doc 02 number 4: unknown is not a pass. These tests exist
because an exclusion shown to a candidate has to be correct and explainable.
"""

from __future__ import annotations

from typing import Any

from app.intelligence.eligibility import (
    ELIGIBLE,
    INELIGIBLE,
    REVIEW,
    check_eligibility,
    to_country_code,
)
from app.intelligence.schemas import EligibilityResult


def check(**kw: Any) -> EligibilityResult:
    base: dict[str, Any] = {
        "profile_country": "ET",
        "profile_seniority": "junior",
        "allowed_countries": None,
        "work_authorization": None,
        "required_seniority": None,
    }
    base.update(kw)
    return check_eligibility(**base)


# -- country codes ---------------------------------------------------------

def test_country_names_and_codes_both_resolve() -> None:
    assert to_country_code("Ethiopia") == "ET"
    assert to_country_code("ET") == "ET"
    assert to_country_code("et") == "ET"
    assert to_country_code("United States") == "US"
    assert to_country_code("USA") == "US"
    assert to_country_code("united kingdom") == "GB"
    assert to_country_code(None) is None
    assert to_country_code("  ") is None
    assert to_country_code("Atlantis") is None


# -- explicit country lists ------------------------------------------------

def test_listed_country_is_eligible_with_a_reason() -> None:
    result = check(allowed_countries=["Ethiopia", "Kenya", "Nigeria"])
    assert result.status == ELIGIBLE
    assert "ET" in result.reasons[0]


def test_unlisted_country_is_ineligible_and_says_what_is_allowed() -> None:
    result = check(allowed_countries=["United States", "Canada"])
    assert result.status == INELIGIBLE
    assert "not ET" in result.reasons[0]
    assert "US" in result.reasons[0]


def test_a_long_allow_list_is_summarised_not_dumped() -> None:
    """A 105-country list must not become a 105-item sentence."""
    countries = ["United States", "Canada", "Germany", "France", "Spain",
                 "Italy", "Poland", "Japan", "Brazil", "India"]
    result = check(profile_country="ET", allowed_countries=countries)
    assert result.status == INELIGIBLE
    assert "more" in result.reasons[0]
    assert len(result.reasons[0]) < 120


def test_listed_countries_with_no_profile_country_needs_review() -> None:
    """We cannot answer without knowing where the candidate is."""
    result = check(profile_country=None, allowed_countries=["Ethiopia"])
    assert result.status == REVIEW
    assert "no country set" in result.reasons[0]


# -- regional wording ------------------------------------------------------

def test_us_only_excludes_a_non_us_candidate() -> None:
    result = check(work_authorization="US only")
    assert result.status == INELIGIBLE
    assert "US only" in result.reasons[0]


def test_us_only_admits_a_us_candidate() -> None:
    assert check(profile_country="US", work_authorization="US only").status == ELIGIBLE


def test_eu_only_uses_eu_membership_not_just_the_word() -> None:
    assert check(profile_country="DE", work_authorization="EU only").status == ELIGIBLE
    assert check(profile_country="ET", work_authorization="EU only").status == INELIGIBLE
    # The UK is not in the EU, so EU-only must exclude it.
    assert check(profile_country="GB", work_authorization="EU only").status == INELIGIBLE


def test_uk_only_is_recognised() -> None:
    assert check(profile_country="GB", work_authorization="UK only").status == ELIGIBLE
    assert check(profile_country="ET", work_authorization="UK only").status == INELIGIBLE


# -- worldwide -------------------------------------------------------------

def test_worldwide_wording_is_eligible() -> None:
    for phrasing in ("worldwide", "Open worldwide", "anywhere", "fully remote globally"):
        assert check(work_authorization=phrasing).status == ELIGIBLE, phrasing


# -- seniority -------------------------------------------------------------

def test_senior_role_excludes_a_junior_candidate() -> None:
    result = check(
        profile_seniority="junior",
        required_seniority="senior",
        work_authorization="worldwide",
    )
    assert result.status == INELIGIBLE
    assert "Senior role" in result.reasons[0]


def test_a_junior_role_does_not_exclude_a_senior_candidate() -> None:
    """Over-qualification scores lower; it is not an exclusion."""
    result = check(
        profile_seniority="senior",
        required_seniority="junior",
        work_authorization="worldwide",
    )
    assert result.status == ELIGIBLE


def test_an_explicit_country_match_beats_a_seniority_mismatch() -> None:
    """Order matters: report the real blocker, not an incidental one."""
    result = check(
        profile_country="ET",
        allowed_countries=["Ethiopia"],
        profile_seniority="junior",
        required_seniority="senior",
    )
    # The country list is checked first and is satisfied.
    assert result.status == ELIGIBLE


# -- unknown ---------------------------------------------------------------

def test_nothing_stated_is_review_never_eligible() -> None:
    """Doc 02 rule 4. This is the whole reason the Excluded list is credible."""
    result = check(allowed_countries=None, work_authorization=None)
    assert result.status == REVIEW
    assert "not stated" in result.reasons[0]


def test_the_literal_string_unknown_is_also_review() -> None:
    assert check(work_authorization="unknown").status == REVIEW


def test_every_verdict_carries_at_least_one_reason() -> None:
    """A verdict with no reason is useless in the Excluded section."""
    cases: list[dict[str, Any]] = [
        {"allowed_countries": ["Ethiopia"]},
        {"allowed_countries": ["United States"]},
        {"work_authorization": "US only"},
        {"work_authorization": "worldwide"},
        {"work_authorization": None},
        {"profile_country": None, "allowed_countries": ["Kenya"]},
        {"required_seniority": "senior", "work_authorization": "worldwide"},
    ]
    for case in cases:
        result = check(**case)
        assert result.reasons, case
        assert all(r.strip() for r in result.reasons), case
        assert result.status in (ELIGIBLE, INELIGIBLE, REVIEW)


# -- deterministic posting scan --------------------------------------------
#
# Measured on real postings, llama3.2:3b returned work_authorization="unknown"
# for a body that said "Open to candidates worldwide" in bold. Scanning the
# text is free, exact and supplies the evidence sentence, so it overrides the
# model wherever the posting is explicit.

def test_scan_finds_an_explicit_worldwide_statement() -> None:
    from app.intelligence.eligibility import scan_posting_eligibility

    result = scan_posting_eligibility(
        "We are hiring a junior backend engineer. Open to candidates worldwide. "
        "Requirements: Python, FastAPI."
    )
    assert result is not None
    verdict, quote = result
    assert verdict == "worldwide"
    assert quote == "Open to candidates worldwide."


def test_scan_finds_region_restrictions() -> None:
    from app.intelligence.eligibility import scan_posting_eligibility

    for text, expected in [
        ("Senior SRE role. US only due to compliance requirements.", "US only"),
        ("Candidates must be based in the UK only.", "UK only"),
        ("This role requires work authorization in the United States.", "US only"),
        ("Fully remote. Work from anywhere.", "worldwide"),
    ]:
        result = scan_posting_eligibility(text)
        assert result is not None, text
        assert result[0] == expected, text


def test_scan_returns_nothing_when_the_posting_is_silent() -> None:
    """Doc 02 rule 4: silence must stay unknown, not become eligible."""
    from app.intelligence.eligibility import scan_posting_eligibility

    assert scan_posting_eligibility("Build our data platform with Python and dbt.") is None
    assert scan_posting_eligibility("We hire across Africa and Europe.") is None
    assert scan_posting_eligibility("") is None
    assert scan_posting_eligibility(None) is None


def test_a_restriction_wins_over_the_word_remote() -> None:
    from app.intelligence.eligibility import scan_posting_eligibility

    result = scan_posting_eligibility("Fully remote position. US only.")
    assert result is not None
    assert result[0] == "US only"


def test_the_scanned_quote_is_short_enough_to_display() -> None:
    from app.intelligence.eligibility import scan_posting_eligibility

    result = scan_posting_eligibility("Great role. " + "Open worldwide. " + "x" * 50)
    assert result is not None
    assert len(result[1]) <= 200


def test_country_codes_render_as_names_for_the_fact_list() -> None:
    """A bare code is ambiguous to a model writing prose.

    Asked to write from the fact "Based in ET", a 7B model produced "based in
    Eastern Time" and the fact check accepted it, because the claim did match
    the (terse) fact. Spelling the country out removes the ambiguity at source.
    """
    from app.intelligence.eligibility import country_name

    assert country_name("ET") == "Ethiopia"
    assert country_name("GB") == "United Kingdom"
    assert country_name("US") == "United States of America"
    assert country_name("DE") == "Germany"
    # Unknown codes pass through rather than being invented.
    assert country_name("ZZ") == "ZZ"
    assert country_name(None) is None
    assert country_name("  ") is None
