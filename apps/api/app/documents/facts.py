"""The verified fact list (doc 06 section 4).

Document generation is given *only* this list, as numbered facts, and must cite
the ids it used. That is what makes "generated documents only contain verified
facts" (doc 02 rule 5) checkable rather than aspirational: every sentence can
be traced back to a profile row, and anything that cannot is flagged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.intelligence.eligibility import country_name
from app.profiles.models import (
    CandidateProfile,
    Education,
    Experience,
    Project,
)

CITATION = re.compile(r"\[(F\d+(?:\s*,\s*F\d+)*)\]")


@dataclass(frozen=True, slots=True)
class Fact:
    """One verified statement the generator may use."""

    id: str
    kind: str  # profile | experience | project | education | skill
    text: str
    source_id: str | None = None


def build_facts(
    profile: CandidateProfile,
    *,
    experiences: list[Experience],
    projects: list[Project],
    educations: list[Education],
    skills: list[str],
) -> list[Fact]:
    """Flatten a profile into F1..Fn, in the order a CV would present it."""
    facts: list[Fact] = []

    def add(kind: str, text: str, source_id: str | None = None) -> None:
        cleaned = " ".join((text or "").split())
        if cleaned:
            facts.append(
                Fact(
                    id=f"F{len(facts) + 1}",
                    kind=kind,
                    text=cleaned,
                    source_id=source_id,
                )
            )

    if profile.headline:
        add("profile", f"Presents as: {profile.headline}")
    if profile.summary:
        add("profile", f"Summary: {profile.summary}")
    if profile.location_country:
        # Spell the country out. A bare code is ambiguous to a model writing
        # prose: "Based in ET" came back as "based in Eastern Time".
        name = country_name(profile.location_country) or profile.location_country
        add("profile", f"Lives in {name} (country code {profile.location_country})")
    if profile.years_experience is not None:
        add("profile", f"{profile.years_experience:g} years of professional experience")
    if profile.seniority:
        add("profile", f"Seniority level: {profile.seniority}")

    for exp in experiences:
        parts = [p for p in (exp.title, exp.company) if p]
        when = ""
        if exp.start_date:
            when = f" from {exp.start_date.isoformat()}"
            when += f" to {exp.end_date.isoformat()}" if exp.end_date else " to present"
        if parts:
            add("experience", f"{' at '.join(parts)}{when}", str(exp.id))
        for bullet in exp.bullets or []:
            add("experience", f"In the {exp.title or 'role'} role: {bullet}", str(exp.id))

    for proj in projects:
        if not proj.name:
            continue
        detail = proj.description or ""
        tech = ", ".join(proj.tech or [])
        text = f"Project {proj.name}"
        if detail:
            text += f": {detail}"
        if tech:
            text += f" (built with {tech})"
        add("project", text, str(proj.id))

    for edu in educations:
        # Extraction often puts the whole qualification in `degree` and repeats
        # the subject in `field` ("BSc Software Engineering" + "Software
        # Engineering"), which reads as a duplicate in the fact list.
        bits = [b for b in (edu.degree, edu.field) if b]
        if (
            len(bits) == 2
            and bits[1].lower() in bits[0].lower()
        ):
            bits = [bits[0]]
        text = ", ".join(bits) if bits else "Studied"
        if edu.institution:
            text += f" at {edu.institution}"
        if edu.end_year:
            text += f", {edu.end_year}"
        add("education", text, str(edu.id))

    if skills:
        add("skill", f"Skills listed on the profile: {', '.join(sorted(skills))}")

    return facts


def render_fact_block(facts: list[Fact]) -> str:
    """The numbered list handed to the model, exactly as doc 06 shows it."""
    return "\n".join(f"{f.id}: {f.text}" for f in facts)


def cited_ids(text: str) -> list[str]:
    """Every fact id cited in a line, e.g. "[F2, F5]" -> ["F2", "F5"]."""
    found: list[str] = []
    for group in CITATION.findall(text or ""):
        for part in group.split(","):
            fid = part.strip()
            if fid and fid not in found:
                found.append(fid)
    return found


def strip_citations(text: str) -> str:
    """Remove [F#] markers for display and for the PDF (doc 06).

    The citations are kept in the stored markdown so the fact check and the
    review screen can still see them; only the rendered output drops them.
    """
    without = CITATION.sub("", text or "")
    without = re.sub(r"[ \t]{2,}", " ", without)
    without = re.sub(r" +([.,;:!?])", r"\1", without)
    return "\n".join(line.rstrip() for line in without.splitlines()).strip()
