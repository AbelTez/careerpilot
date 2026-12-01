"""Weighted scoring (doc 06 section 3).

Deterministic code, not an LLM: doc 06 is explicit that this makes the score
explainable, cheap and testable. Weights live in one place so they can be tuned
after real usage without touching the logic.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from app.intelligence.schemas import ScoreBreakdown, ScoreResult

# Doc 06's table, summing to 100.
WEIGHTS = {
    "technical_skills": 30,
    "experience": 20,
    "projects": 15,
    "seniority_education": 10,
    "career_direction": 10,
    "compensation": 5,
    "employment_type": 5,
    "preferences": 5,
}

# Bands from doc 06. Ineligible is handled before scoring and becomes "excluded".
BAND_EXCELLENT = 85
BAND_STRONG = 75
BAND_POTENTIAL = 60
EXCLUDED_BAND = "excluded"

_SENIORITY_ORDER = {"intern": 0, "junior": 1, "mid": 2, "senior": 3}

# Doc 06 asks for a synonym map so "Postgres" and "PostgreSQL" are one skill.
_SKILL_SYNONYMS: dict[str, str] = {
    "postgres": "postgresql", "psql": "postgresql", "postgre": "postgresql",
    "js": "javascript", "node": "nodejs", "node.js": "nodejs",
    "ts": "typescript",
    "py": "python", "python3": "python",
    "k8s": "kubernetes",
    "golang": "go",
    "reactjs": "react", "react.js": "react",
    "vuejs": "vue", "vue.js": "vue",
    "restful": "rest", "rest api": "rest", "rest apis": "rest",
    "aws cloud": "aws", "amazon web services": "aws",
    "gcp": "google cloud", "google cloud platform": "google cloud",
    "ms sql": "sql server", "mssql": "sql server",
    "ci cd": "ci/cd", "cicd": "ci/cd", "continuous integration": "ci/cd",
    "ml": "machine learning", "ai": "artificial intelligence",
    "tf": "tensorflow",
    "fast api": "fastapi",
    "github actions": "ci/cd",
}


def canonical_skill(name: str) -> str:
    """Fold a skill to a comparable form."""
    cleaned = re.sub(r"[^a-z0-9+#./ ]", " ", name.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return _SKILL_SYNONYMS.get(cleaned, cleaned)


def canonical_skills(names: list[str] | None) -> set[str]:
    return {canonical_skill(n) for n in (names or []) if canonical_skill(n)}


@dataclass(frozen=True, slots=True)
class CandidateFacts:
    """What scoring needs from a profile, so it stays independent of the ORM."""

    skills: list[str]
    years_experience: float | None
    seniority: str | None
    target_roles: list[str]
    min_salary_usd: int | None
    employment_types: list[str]
    timezone: str | None = None
    country: str | None = None
    project_similarity: float | None = None
    title_similarity: float | None = None


@dataclass(frozen=True, slots=True)
class JobFacts:
    """What scoring needs from a job and its extracted requirements."""

    title: str
    required_skills: list[str]
    nice_skills: list[str]
    min_years: float | None
    seniority: str | None
    employment_type: str | None
    salary_min_usd: int | None
    salary_max_usd: int | None
    remote: bool | None = None


def _score_skills(c: CandidateFacts, j: JobFacts) -> tuple[int, list[str], list[str]]:
    """Share of required skills held, with partial credit for nice-to-haves."""
    weight = WEIGHTS["technical_skills"]
    have = canonical_skills(c.skills)
    required = canonical_skills(j.required_skills)
    nice = canonical_skills(j.nice_skills) - required

    if not required and not nice:
        # Nothing extracted: award the midpoint rather than punishing the
        # candidate for a vague posting.
        return weight // 2, [], []

    matched_required = required & have
    missing_required = required - have
    matched_nice = nice & have

    if required:
        core = len(matched_required) / len(required)
    else:
        core = 0.5
    bonus = (len(matched_nice) / len(nice) * 0.15) if nice else 0.0
    share = min(1.0, core + bonus)

    matched_names = sorted(matched_required | matched_nice)
    return round(weight * share), matched_names, sorted(missing_required)


def _score_experience(c: CandidateFacts, j: JobFacts) -> int:
    """Years against the minimum, plus title similarity when available."""
    weight = WEIGHTS["experience"]
    years_part = weight * 0.7
    title_part = weight * 0.3

    if j.min_years is None or c.years_experience is None:
        years_score = years_part * 0.6  # unknown: neither reward nor punish
    elif c.years_experience >= j.min_years:
        # Full marks at the bar; no extra credit for being far past it.
        years_score = years_part
    else:
        needed = max(j.min_years, 0.5)
        years_score = years_part * max(0.0, c.years_experience / needed)

    similarity = c.title_similarity
    title_score = title_part * (similarity if similarity is not None else 0.5)
    return round(years_score + title_score)


def _score_projects(c: CandidateFacts, j: JobFacts) -> int:
    """Cosine similarity between project embeddings and the job embedding."""
    weight = WEIGHTS["projects"]
    if c.project_similarity is None:
        return round(weight * 0.4)  # no embeddings yet
    # Cosine runs -1..1 but real text pairs sit around 0..1; clamp and scale.
    return round(weight * min(1.0, max(0.0, c.project_similarity)))


def _score_seniority(c: CandidateFacts, j: JobFacts) -> int:
    weight = WEIGHTS["seniority_education"]
    want = _SENIORITY_ORDER.get((j.seniority or "").lower())
    have = _SENIORITY_ORDER.get((c.seniority or "").lower())
    if want is None or have is None:
        return round(weight * 0.5)
    gap = abs(want - have)
    if gap == 0:
        return weight
    if gap == 1:
        return round(weight * 0.6)
    return round(weight * 0.2)


def _score_direction(c: CandidateFacts, j: JobFacts) -> int:
    """Does this job point where the candidate says they want to go?"""
    weight = WEIGHTS["career_direction"]
    if not c.target_roles:
        return round(weight * 0.5)
    title = canonical_skill(j.title)
    title_words = set(title.split())
    best = 0.0
    for role in c.target_roles:
        role_words = set(canonical_skill(role).split())
        if not role_words:
            continue
        overlap = len(role_words & title_words) / len(role_words)
        best = max(best, overlap)
    return round(weight * min(1.0, best))


def _score_compensation(c: CandidateFacts, j: JobFacts) -> int:
    """Neutral when unknown, per doc 06."""
    weight = WEIGHTS["compensation"]
    if c.min_salary_usd is None or (j.salary_min_usd is None and j.salary_max_usd is None):
        return round(weight * 0.6)
    offered = j.salary_max_usd or j.salary_min_usd or 0
    if offered >= c.min_salary_usd:
        return weight
    if offered >= c.min_salary_usd * 0.8:
        return round(weight * 0.5)
    return 0


def _score_employment_type(c: CandidateFacts, j: JobFacts) -> int:
    weight = WEIGHTS["employment_type"]
    if not c.employment_types or not j.employment_type:
        return round(weight * 0.6)
    wanted = {t.strip().lower().replace(" ", "_") for t in c.employment_types}
    offered = j.employment_type.strip().lower().replace("-", "_").replace(" ", "_")
    # "Regular Full Time (Salary)" should still match "full_time".
    if any(w in offered or offered in w for w in wanted):
        return weight
    return 0


def _score_preferences(c: CandidateFacts, j: JobFacts) -> int:
    """Remote and timezone fit."""
    weight = WEIGHTS["preferences"]
    score = 0.0
    if j.remote:
        score += weight * 0.7
    elif j.remote is None:
        score += weight * 0.35
    if c.timezone:
        score += weight * 0.3
    else:
        score += weight * 0.15
    return round(min(float(weight), score))


def band_for(score: int) -> str:
    if score >= BAND_EXCELLENT:
        return "excellent"
    if score >= BAND_STRONG:
        return "strong"
    if score >= BAND_POTENTIAL:
        return "potential"
    return "low"


def score_match(candidate: CandidateFacts, job: JobFacts) -> ScoreResult:
    """Score one candidate against one job, and show the working."""
    skills_points, matched, missing = _score_skills(candidate, job)
    breakdown = ScoreBreakdown(
        technical_skills=skills_points,
        experience=_score_experience(candidate, job),
        projects=_score_projects(candidate, job),
        seniority_education=_score_seniority(candidate, job),
        career_direction=_score_direction(candidate, job),
        compensation=_score_compensation(candidate, job),
        employment_type=_score_employment_type(candidate, job),
        preferences=_score_preferences(candidate, job),
    )
    total = min(100, max(0, breakdown.total))
    return ScoreResult(
        score=total,
        band=band_for(total),
        breakdown=breakdown,
        matched_skills=matched,
        missing_skills=missing,
    )


def cosine_similarity(a: list[float] | None, b: list[float] | None) -> float | None:
    """Cosine similarity, or None when either vector is missing."""
    if not a or not b or len(a) != len(b):
        return None
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return None
    return dot / (na * nb)
