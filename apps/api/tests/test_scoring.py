"""Weighted scoring and bands (doc 06 section 3)."""

from __future__ import annotations

from typing import Any

from app.intelligence.scoring import (
    WEIGHTS,
    CandidateFacts,
    JobFacts,
    band_for,
    canonical_skill,
    cosine_similarity,
    score_match,
)


def candidate(**kw: Any) -> CandidateFacts:
    base: dict[str, Any] = {
        "skills": ["Python", "FastAPI", "PostgreSQL", "Docker"],
        "years_experience": 3.0,
        "seniority": "junior",
        "target_roles": ["Backend Engineer"],
        "min_salary_usd": 30_000,
        "employment_types": ["full_time"],
        "timezone": "Africa/Addis_Ababa",
        "country": "ET",
        "project_similarity": 0.7,
        "title_similarity": 0.8,
    }
    base.update(kw)
    return CandidateFacts(**base)


def job(**kw: Any) -> JobFacts:
    base: dict[str, Any] = {
        "title": "Backend Engineer",
        "required_skills": ["Python", "FastAPI", "PostgreSQL"],
        "nice_skills": ["Kubernetes"],
        "min_years": 2.0,
        "seniority": "junior",
        "employment_type": "full_time",
        "salary_min_usd": 40_000,
        "salary_max_usd": 60_000,
        "remote": True,
    }
    base.update(kw)
    return JobFacts(**base)


# -- weights and bands -----------------------------------------------------

def test_weights_match_doc_06_and_sum_to_100() -> None:
    assert WEIGHTS["technical_skills"] == 30
    assert WEIGHTS["experience"] == 20
    assert WEIGHTS["projects"] == 15
    assert WEIGHTS["seniority_education"] == 10
    assert WEIGHTS["career_direction"] == 10
    assert sum(WEIGHTS.values()) == 100


def test_band_boundaries_follow_doc_06() -> None:
    assert band_for(100) == "excellent"
    assert band_for(85) == "excellent"
    assert band_for(84) == "strong"
    assert band_for(75) == "strong"
    assert band_for(74) == "potential"
    assert band_for(60) == "potential"
    assert band_for(59) == "low"
    assert band_for(0) == "low"


def test_score_is_always_within_range_and_matches_its_breakdown() -> None:
    result = score_match(candidate(), job())
    assert 0 <= result.score <= 100
    assert result.score == min(100, result.breakdown.total)
    assert result.band == band_for(result.score)


# -- skills ----------------------------------------------------------------

def test_synonyms_fold_so_postgres_counts_as_postgresql() -> None:
    assert canonical_skill("Postgres") == canonical_skill("PostgreSQL")
    assert canonical_skill("K8s") == canonical_skill("Kubernetes")
    assert canonical_skill("node.js") == canonical_skill("NodeJS")
    assert canonical_skill("  REST APIs ") == canonical_skill("rest")


def test_a_candidate_using_synonyms_still_matches() -> None:
    result = score_match(
        candidate(skills=["python", "Postgres", "fast api"]),
        job(required_skills=["Python", "PostgreSQL", "FastAPI"], nice_skills=[]),
    )
    assert result.breakdown.technical_skills == WEIGHTS["technical_skills"]
    assert result.missing_skills == []


def test_missing_skills_are_reported_for_the_explanation() -> None:
    result = score_match(
        candidate(skills=["Python"]),
        job(required_skills=["Python", "Kubernetes", "Terraform"], nice_skills=[]),
    )
    assert set(result.missing_skills) == {"kubernetes", "terraform"}
    assert result.matched_skills == ["python"]
    assert result.breakdown.technical_skills < WEIGHTS["technical_skills"]


def test_nice_to_have_skills_add_only_partial_credit() -> None:
    without = score_match(
        candidate(skills=["Python", "FastAPI", "PostgreSQL"]), job()
    ).breakdown.technical_skills
    with_nice = score_match(
        candidate(skills=["Python", "FastAPI", "PostgreSQL", "Kubernetes"]), job()
    ).breakdown.technical_skills
    # All required skills already held, so the nice-to-have cannot push past the cap.
    assert without == with_nice == WEIGHTS["technical_skills"]


def test_a_posting_with_no_extracted_skills_scores_neutral() -> None:
    """A vague posting must not be punished as though the candidate failed."""
    result = score_match(candidate(), job(required_skills=[], nice_skills=[]))
    assert result.breakdown.technical_skills == WEIGHTS["technical_skills"] // 2


# -- experience ------------------------------------------------------------

def test_meeting_the_year_bar_scores_the_same_as_far_exceeding_it() -> None:
    """No extra credit for over-qualification; it is not a better fit."""
    at_bar = score_match(candidate(years_experience=2.0), job(min_years=2.0))
    way_over = score_match(candidate(years_experience=25.0), job(min_years=2.0))
    assert at_bar.breakdown.experience == way_over.breakdown.experience


def test_falling_short_on_years_scores_proportionally() -> None:
    short = score_match(candidate(years_experience=1.0), job(min_years=4.0))
    met = score_match(candidate(years_experience=4.0), job(min_years=4.0))
    assert short.breakdown.experience < met.breakdown.experience


def test_unknown_years_is_neither_rewarded_nor_punished() -> None:
    unknown = score_match(candidate(years_experience=None), job(min_years=5.0))
    failed = score_match(candidate(years_experience=0.0), job(min_years=5.0))
    assert unknown.breakdown.experience > failed.breakdown.experience


# -- projects --------------------------------------------------------------

def test_project_similarity_drives_the_project_score() -> None:
    low = score_match(candidate(project_similarity=0.1), job())
    high = score_match(candidate(project_similarity=0.95), job())
    assert high.breakdown.projects > low.breakdown.projects
    assert high.breakdown.projects <= WEIGHTS["projects"]


def test_missing_embeddings_fall_back_rather_than_scoring_zero() -> None:
    none = score_match(candidate(project_similarity=None), job())
    assert none.breakdown.projects > 0


# -- seniority, direction, comp, type, prefs --------------------------------

def test_exact_seniority_match_scores_full_and_a_big_gap_scores_little() -> None:
    exact = score_match(candidate(seniority="junior"), job(seniority="junior"))
    near = score_match(candidate(seniority="junior"), job(seniority="mid"))
    far = score_match(candidate(seniority="intern"), job(seniority="senior"))
    assert exact.breakdown.seniority_education == WEIGHTS["seniority_education"]
    assert exact.breakdown.seniority_education > near.breakdown.seniority_education
    assert near.breakdown.seniority_education > far.breakdown.seniority_education


def test_career_direction_rewards_a_title_matching_a_target_role() -> None:
    on_target = score_match(
        candidate(target_roles=["Backend Engineer"]), job(title="Backend Engineer")
    )
    off_target = score_match(
        candidate(target_roles=["Backend Engineer"]), job(title="Dentist")
    )
    assert on_target.breakdown.career_direction > off_target.breakdown.career_direction


def test_salary_below_the_minimum_loses_the_compensation_points() -> None:
    good = score_match(candidate(min_salary_usd=30_000), job(salary_max_usd=60_000))
    bad = score_match(candidate(min_salary_usd=90_000), job(salary_max_usd=30_000))
    assert good.breakdown.compensation == WEIGHTS["compensation"]
    assert bad.breakdown.compensation == 0


def test_unknown_salary_is_neutral_per_doc_06() -> None:
    result = score_match(
        candidate(min_salary_usd=50_000), job(salary_min_usd=None, salary_max_usd=None)
    )
    assert 0 < result.breakdown.compensation < WEIGHTS["compensation"]


def test_employment_type_matches_despite_messy_source_wording() -> None:
    """Lever writes "Regular Full Time (Salary)"; the profile says "full_time"."""
    result = score_match(
        candidate(employment_types=["full_time"]),
        job(employment_type="Regular Full Time (Salary)"),
    )
    assert result.breakdown.employment_type == WEIGHTS["employment_type"]


def test_a_contract_role_scores_zero_for_a_full_time_seeker() -> None:
    result = score_match(
        candidate(employment_types=["full_time"]), job(employment_type="Contractor")
    )
    assert result.breakdown.employment_type == 0


def test_remote_roles_score_better_on_preferences() -> None:
    remote = score_match(candidate(), job(remote=True))
    onsite = score_match(candidate(), job(remote=False))
    assert remote.breakdown.preferences > onsite.breakdown.preferences


# -- end to end ------------------------------------------------------------

def test_a_strong_fit_lands_in_a_high_band() -> None:
    result = score_match(
        candidate(
            skills=["Python", "FastAPI", "PostgreSQL", "Docker", "REST"],
            years_experience=3.0,
            seniority="junior",
            target_roles=["Backend Engineer"],
            project_similarity=0.9,
            title_similarity=0.95,
        ),
        job(),
    )
    assert result.score >= 75
    assert result.band in ("strong", "excellent")


def test_a_poor_fit_lands_low() -> None:
    result = score_match(
        candidate(
            skills=["Photoshop"],
            years_experience=0.0,
            seniority="intern",
            target_roles=["Graphic Designer"],
            min_salary_usd=200_000,
            employment_types=["part_time"],
            project_similarity=0.05,
            title_similarity=0.05,
        ),
        job(),
    )
    assert result.score < 60
    assert result.band == "low"


# -- cosine ----------------------------------------------------------------

def test_cosine_similarity_basics() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine_similarity(None, [1.0]) is None
    assert cosine_similarity([1.0], None) is None
    assert cosine_similarity([1.0, 2.0], [1.0]) is None  # mismatched widths
    assert cosine_similarity([0.0, 0.0], [1.0, 1.0]) is None  # zero vector


def test_cosine_is_unchanged_by_zero_padding() -> None:
    """Why padding 768-dim embeddings into vector(1536) is safe."""
    a, b = [0.3, 0.5, 0.1], [0.2, 0.4, 0.9]
    plain = cosine_similarity(a, b)
    padded = cosine_similarity(a + [0.0] * 5, b + [0.0] * 5)
    assert plain is not None and padded is not None
    assert abs(plain - padded) < 1e-12
