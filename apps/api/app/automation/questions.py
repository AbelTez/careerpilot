"""Screening-question matching (doc 14).

Doc 14 asks for an AI-gateway pass that reads a question label and returns the
approved answer that fits, or null. The point of the null is the whole feature:
a question the model is not sure about stays with the user.

Three stages, cheapest first, same shape as the fact check:

  1. Regex patterns catch the handful of questions every ATS asks.
  2. A sensitive field is refused outright and never reaches the model.
  3. Anything left goes to the fast model, which may only choose from the keys
     the user has already approved, or answer null.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from app.automation.fields import is_sensitive, known_question_key, normalise_label
from app.llm.base import LLMError, Purpose
from app.llm.gateway import LLMGateway

logger = logging.getLogger("careerpilot.assist.questions")

MATCH_SYSTEM = (
    "You match a job application question to one of the candidate's "
    "pre-approved answers.\n"
    "Choose a key only if it clearly answers the question. "
    "If none of them fits, or you are unsure, return null. "
    "Never invent an answer and never guess."
)


class QuestionMatch(BaseModel):
    """Doc 14: returns an answer key, or null."""

    answer_key: str | None = Field(
        default=None,
        description="One of the offered keys, or null if none clearly fits",
    )
    confident: bool = Field(
        default=False, description="False whenever there is any doubt"
    )


async def match_question(
    gateway: LLMGateway | None,
    label: str,
    approved_answers: dict[str, str],
) -> tuple[str | None, str]:
    """Pick an approved answer key for a question label.

    Returns (key_or_None, reason). The reason is shown to the user when the
    question is handed back, so it has to be readable.
    """
    if is_sensitive(label):
        # Voluntary self-identification. Never answered on the user's behalf.
        return None, "This is a voluntary disclosure, so it is left for you."

    if not approved_answers:
        return None, "You have no saved answers yet."

    direct = known_question_key(label)
    if direct and direct in approved_answers:
        return direct, "matched a known question"

    if gateway is None:
        return None, "This needs your own words."

    offered = sorted(approved_answers)
    prompt = (
        f"Question from the form:\n{normalise_label(label)}\n\n"
        f"Approved answer keys available:\n"
        + "\n".join(f"- {k}: {approved_answers[k][:120]}" for k in offered)
        + "\n\nWhich key answers this question? Return null if none clearly does."
    )

    try:
        result = await gateway.complete_json(
            Purpose.MATCH_EXPLANATION, prompt, QuestionMatch, system=MATCH_SYSTEM
        )
    except LLMError as exc:
        logger.info("question matching failed for %r: %s", label[:60], exc)
        return None, "Could not be matched automatically."

    key = (result.answer_key or "").strip()
    # The model may only choose from what the user approved. Anything else --
    # an invented key, or a hedge -- is treated as "leave it to the user".
    if not key or key not in approved_answers:
        return None, "This needs your own words."
    if not result.confident:
        return None, "The match was uncertain, so it is left for you."
    return key, "matched by the assistant"
