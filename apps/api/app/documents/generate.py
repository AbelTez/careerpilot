"""Grounded document generation and fact check (doc 06 jobs 4 and 5).

The generator never sees the raw profile, only the numbered fact list, and is
required to cite the ids it used. The fact check is a separate pass that
re-reads each claim against the facts it cited. Together they make doc 02 rule
5 enforceable: anything not found in the profile is flagged rather than
silently shipped.
"""

from __future__ import annotations

import logging

from app.documents.facts import Fact, cited_ids, render_fact_block
from app.documents.schemas import (
    Claim,
    FactCheckResult,
    GeneratedCoverLetter,
    GeneratedCv,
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
    prompt = (
        f"{_job_block(job_title, company, required_skills, nice_skills, description)}\n\n"
        f"Verified facts about the candidate:\n{render_fact_block(facts)}\n\n"
        "Write a tailored CV for this role using only those facts. "
        "Cite the fact ids after every bullet and every summary sentence."
    )
    return await gateway.complete_json(
        Purpose.DOCUMENT_GENERATION, prompt, GeneratedCv, system=GENERATION_SYSTEM
    )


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
        "Write a short cover letter (3 to 4 paragraphs) for this role using "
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


async def fact_check(
    gateway: LLMGateway, *, claims: list[str], facts: list[Fact]
) -> FactCheckResult:
    """Doc 06 job 5: verify every claim against the facts it cites.

    The deterministic pass decides the easy cases; the model only re-reads
    claims that cite real facts, which is where judgement is actually needed.
    A model failure leaves those claims flagged rather than passing them, since
    silently approving an unchecked claim is the one outcome to avoid.
    """
    deterministic = check_citations(claims, facts)
    by_text = {f.id: f.text for f in facts}

    checkable = [c for c in deterministic if c.verdict == "supported"]
    if not checkable:
        return FactCheckResult(claims=deterministic)

    lines = []
    for i, claim in enumerate(checkable, start=1):
        cited = "\n".join(f"    {fid}: {by_text.get(fid, '')}" for fid in claim.facts)
        lines.append(f"{i}. Claim: {claim.text}\n   Cited facts:\n{cited}")

    prompt = (
        "For each numbered claim, decide whether the cited facts support it.\n"
        'Return one entry per claim with "text", "facts", and "verdict" of '
        '"supported" or "unsupported".\n\n' + "\n\n".join(lines)
    )

    try:
        result = await gateway.complete_json(
            Purpose.FACT_CHECK, prompt, FactCheckResult, system=FACT_CHECK_SYSTEM
        )
    except LLMError as exc:
        logger.warning("fact check failed, flagging the claims it could not read: %s", exc)
        for claim in checkable:
            claim.verdict = "unsupported"
            claim.note = "Could not be verified automatically. Please review."
        return FactCheckResult(claims=deterministic)

    # Map the model's verdicts back by position, keeping our own for the rest.
    verdicts = {i: c for i, c in enumerate(result.claims)}
    for i, claim in enumerate(checkable):
        judged = verdicts.get(i)
        if judged is not None and judged.verdict != "supported":
            claim.verdict = "unsupported"
            claim.note = judged.note or "The cited facts do not state this."
    return FactCheckResult(claims=deterministic)
