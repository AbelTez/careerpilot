"""Grounded document generation and fact check (doc 06 jobs 4 and 5).

The generator never sees the raw profile, only the numbered fact list, and is
required to cite the ids it used. The fact check is a separate pass that
re-reads each claim against the facts it cited. Together they make doc 02 rule
5 enforceable: anything not found in the profile is flagged rather than
silently shipped.
"""

from __future__ import annotations

import logging
import re

from pydantic import BaseModel, Field

from app.documents.facts import Fact, cited_ids, render_fact_block
from app.documents.schemas import (
    Claim,
    FactCheckResult,
    GeneratedCoverLetter,
    GeneratedCv,
    GeneratedCvExperience,
    GeneratedCvHeader,
    GeneratedCvProjects,
    GeneratedCvSkills,
)
from app.llm.base import LLMError, Purpose
from app.llm.gateway import LLMGateway

logger = logging.getLogger("careerpilot.documents")

# Doc 06's instruction list, close to the wording it specifies.
GENERATION_SYSTEM = (
    "You write factual CVs and cover letters from a numbered list of verified "
    "facts.\n"
    "Rules you must follow:\n"
    "- Use only facts F1..Fn. Reorder and rephrase to emphasise what the job needs.\n"
    "- After each bullet or sentence, cite the fact ids in brackets, e.g. [F2].\n"
    "- Do not invent metrics, employers, dates, titles or skills.\n"
    "- If the job needs something the candidate lacks, do not claim it.\n"
    "- Never state years of experience, team sizes or percentages that are not "
    "in the facts."
)

FACT_CHECK_SYSTEM = (
    "You verify whether each claim is supported by the facts it cites. "
    "A claim is supported only if the cited facts state it. "
    "If the claim adds a number, employer, date or skill the facts do not "
    'contain, mark it "unsupported". Be strict.'
)


def _job_block(
    job_title: str,
    company: str | None,
    required_skills: list[str],
    nice_skills: list[str],
    description: str | None,
) -> str:
    """The job side of the prompt. Untrusted, but short and skills-focused."""
    lines = [f"Target role: {job_title}"]
    if company:
        lines.append(f"Company: {company}")
    if required_skills:
        lines.append(f"Required skills: {', '.join(required_skills[:15])}")
    if nice_skills:
        lines.append(f"Nice to have: {', '.join(nice_skills[:10])}")
    if description:
        lines.append(f"Role summary: {' '.join(description.split())[:700]}")
    return "\n".join(lines)


async def generate_cv(
    gateway: LLMGateway,
    *,
    facts: list[Fact],
    job_title: str,
    company: str | None,
    required_skills: list[str],
    nice_skills: list[str],
    description: str | None = None,
) -> GeneratedCv:
    """Build the CV from focused passes, one section at a time.

    A pass is only run when the facts can actually support it, so the model is
    never asked for projects a candidate does not have. A section whose pass
    fails is left empty rather than failing the whole document.
    """
    base = (
        f"{_job_block(job_title, company, required_skills, nice_skills, description)}\n\n"
        f"Verified facts about the candidate:\n{render_fact_block(facts)}\n\n"
    )
    kinds = {f.kind for f in facts}
    cv = GeneratedCv()

    header = await gateway.complete_json(
        Purpose.DOCUMENT_GENERATION,
        base + "Write the headline and a short professional summary for this role, "
        "using only those facts. Cite the fact ids in the summary.",
        GeneratedCvHeader,
        system=GENERATION_SYSTEM,
    )
    cv.headline = header.headline.strip()
    cv.summary = header.summary.strip()

    if "experience" in kinds:
        try:
            section = await gateway.complete_json(
                Purpose.DOCUMENT_GENERATION,
                base + "Write the Experience section as bullets, using only those "
                "facts. Cite the fact ids after each bullet.",
                GeneratedCvExperience,
                system=GENERATION_SYSTEM,
            )
            cv.experience_bullets = [b.strip() for b in section.experience_bullets if b.strip()]
        except LLMError as exc:
            logger.warning("experience section failed: %s", exc)

    if "project" in kinds:
        try:
            projects = await gateway.complete_json(
                Purpose.DOCUMENT_GENERATION,
                base + "Write the Projects section as bullets, using only those "
                "facts. Cite the fact ids after each bullet.",
                GeneratedCvProjects,
                system=GENERATION_SYSTEM,
            )
            cv.project_bullets = [b.strip() for b in projects.project_bullets if b.strip()]
        except LLMError as exc:
            logger.warning("projects section failed: %s", exc)

    if "skill" in kinds:
        try:
            skills = await gateway.complete_json(
                Purpose.DOCUMENT_GENERATION,
                base + "List the candidate's skills that are relevant to this role, "
                "using only those facts. Short names only.",
                GeneratedCvSkills,
                system=GENERATION_SYSTEM,
            )
            cv.skills = [sk.strip() for sk in skills.skills if sk.strip()]
        except LLMError as exc:
            logger.warning("skills section failed: %s", exc)

    return cv


async def generate_cover_letter(
    gateway: LLMGateway,
    *,
    facts: list[Fact],
    job_title: str,
    company: str | None,
    required_skills: list[str],
    description: str | None = None,
) -> GeneratedCoverLetter:
    prompt = (
        f"{_job_block(job_title, company, required_skills, [], description)}\n\n"
        f"Verified facts about the candidate:\n{render_fact_block(facts)}\n\n"
        "Write a cover letter of 3 or 4 short paragraphs for this role using "
        "only those facts. Cite the fact ids in each paragraph. Do not invent "
        "enthusiasm about products you were not told about."
    )
    return await gateway.complete_json(
        Purpose.DOCUMENT_GENERATION,
        prompt,
        GeneratedCoverLetter,
        system=GENERATION_SYSTEM,
    )


def check_citations(claims: list[str], facts: list[Fact]) -> list[Claim]:
    """Deterministic first pass: did the claim cite anything real?

    This runs before the model-based check because two failure modes need no
    model at all: a claim with no citation, and a claim citing a fact id that
    does not exist. Both are unsupported by definition.
    """
    known = {f.id for f in facts}
    out: list[Claim] = []
    for text in claims:
        ids = cited_ids(text)
        if not ids:
            out.append(
                Claim(
                    text=text,
                    facts=[],
                    verdict="unsupported",
                    note="No fact cited.",
                )
            )
            continue
        unknown = [i for i in ids if i not in known]
        if unknown:
            out.append(
                Claim(
                    text=text,
                    facts=ids,
                    verdict="unsupported",
                    note=f"Cites unknown fact id {', '.join(unknown)}.",
                )
            )
            continue
        out.append(Claim(text=text, facts=ids, verdict="supported"))
    return out


class _ClaimVerdict(BaseModel):
    """One claim, one answer. A tight schema per claim, not a list of them."""

    supported: bool = Field(
        description="True only if the cited facts state this claim"
    )
    reason: str = Field(default="", description="Short reason when not supported")


# Words carrying no evidential weight, ignored when measuring overlap.
_STOPWORDS = frozenset(
    """a an and are as at be been building built by for from had has have in
    into is it its of on or overper that the their this to using with within
    i my me our we""".split()
)


def _content_words(text: str) -> set[str]:
    cleaned = re.sub(r"\[F\d+(?:\s*,\s*F\d+)*\]", " ", text.lower())
    cleaned = re.sub(r"[^a-z0-9+#./ ]", " ", cleaned)
    return {w for w in cleaned.split() if w and w not in _STOPWORDS and len(w) > 2}


# A claim whose content words are almost entirely present in the facts it cites
# is supported, and asking a small model about it only invites a false positive.
OVERLAP_THRESHOLD = 0.75


def overlap_supported(claim: str, fact_texts: list[str]) -> bool:
    """True when the cited facts already contain the claim's content words."""
    claim_words = _content_words(claim)
    if not claim_words:
        return False
    fact_words: set[str] = set()
    for text in fact_texts:
        fact_words |= _content_words(text)
    covered = len(claim_words & fact_words) / len(claim_words)
    return covered >= OVERLAP_THRESHOLD


async def _judge_claim(
    gateway: LLMGateway, claim: Claim, fact_texts: list[str]
) -> None:
    """Ask about one claim, with a one-field schema. Mutates the claim."""
    cited = "\n".join(f"- {t}" for t in fact_texts)
    prompt = (
        f"Facts:\n{cited}\n\n"
        f"Claim: {claim.text}\n\n"
        "Do the facts above state this claim? Answer supported true or false."
    )
    try:
        verdict = await gateway.complete_json(
            Purpose.FACT_CHECK, prompt, _ClaimVerdict, system=FACT_CHECK_SYSTEM
        )
    except LLMError as exc:
        logger.info("could not verify a claim, leaving it flagged: %s", exc)
        claim.verdict = "unsupported"
        claim.note = "Could not be verified automatically. Please review."
        return
    if not verdict.supported:
        claim.verdict = "unsupported"
        claim.note = verdict.reason.strip() or "The cited facts do not state this."


async def fact_check(
    gateway: LLMGateway, *, claims: list[str], facts: list[Fact]
) -> FactCheckResult:
    """Doc 06 job 5: verify every claim against the facts it cites.

    Three stages, cheapest first:

      1. A claim citing nothing, or citing a fact id that does not exist, is
         unsupported by definition. No model needed.
      2. A claim whose content words are already present in the facts it cites
         is supported. This matters for accuracy as much as cost: asked about a
         claim quoting its fact almost verbatim, a 3B model still said
         "unsupported", and a false positive here makes Approve unreachable.
      3. Only genuinely uncertain claims reach the model, one call each with a
         single-boolean schema. An earlier version sent them as one list and
         mapped verdicts back by position, which silently misaligned whenever
         the model returned a different number of entries.

    A model failure leaves a claim flagged rather than passing it: silently
    approving an unchecked claim is the one outcome to avoid.
    """
    deterministic = check_citations(claims, facts)
    by_id = {f.id: f.text for f in facts}

    for claim in deterministic:
        if claim.verdict != "supported":
            continue  # already decided by stage 1
        fact_texts = [by_id[f] for f in claim.facts if f in by_id]
        if overlap_supported(claim.text, fact_texts):
            claim.note = None
            continue
        await _judge_claim(gateway, claim, fact_texts)

    return FactCheckResult(claims=deterministic)
