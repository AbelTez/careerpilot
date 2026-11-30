"""The AI gateway: one door for every model call (doc 06).

Responsibilities, none of which belong in calling code:

* route a Purpose to a model tier and a configured model name;
* constrain and validate structured output, retrying once with the validation
  errors appended before giving up;
* record tokens and latency in ai_generations, which is what the Week 7
  "cost per application" view reads;
* wrap third-party text as quoted data (doc 02 rule 3).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.llm.base import (
    PURPOSE_TIERS,
    EmbeddingResult,
    LLMError,
    LLMProvider,
    LLMResult,
    ModelTier,
    Purpose,
    SchemaValidationError,
)
from app.llm.models import AIGeneration
from app.llm.prompts import retry_suffix
from app.llm.providers.free_api import FreeApiProvider
from app.llm.providers.ollama import OllamaProvider
from app.llm.providers.replay import CassetteProvider

logger = logging.getLogger("careerpilot.llm")

TModel = TypeVar("TModel", bound=BaseModel)

_REPO_ROOT = Path(__file__).resolve().parents[4]
CASSETTE_DIR = _REPO_ROOT / "seed" / "llm_cassettes"

JSON_SYSTEM_PROMPT = (
    "You return only JSON that matches the provided schema. "
    "Use null when a value is unknown. Never guess."
)


def build_provider(
    provider_name: str | None = None,
    *,
    cassette_dir: Path | None = None,
) -> LLMProvider:
    """Construct the provider named by LLM_PROVIDER (ollama | free_api | replay)."""
    name = (provider_name or settings.llm_provider).strip().lower()
    cassettes = cassette_dir or CASSETTE_DIR

    if name == "ollama":
        base: LLMProvider = OllamaProvider(settings.ollama_base_url)
    elif name == "free_api":
        base = FreeApiProvider(settings.llm_api_base_url, settings.llm_api_key)
    elif name == "replay":
        # Pure replay: no inner provider, so a missing cassette is a loud error
        # rather than a silent network call during a demo.
        return CassetteProvider(cassettes, inner=None, record=False)
    else:
        raise LLMError(f"Unknown LLM_PROVIDER {name!r}; expected ollama, free_api or replay")

    if settings.llm_record:
        return CassetteProvider(cassettes, inner=base, record=True)
    return base


class LLMGateway:
    """Every model call in CareerPilot goes through an instance of this."""

    def __init__(
        self,
        provider: LLMProvider | None = None,
        *,
        db: AsyncSession | None = None,
    ) -> None:
        self._provider = provider or build_provider()
        self._db = db

    async def aclose(self) -> None:
        await self._provider.aclose()

    # -- model selection ---------------------------------------------------

    def tier_for(self, purpose: Purpose) -> ModelTier:
        return PURPOSE_TIERS[purpose]

    def model_for(self, purpose: Purpose) -> str:
        if purpose is Purpose.EMBEDDING:
            return settings.embedding_model
        if self.tier_for(purpose) is ModelTier.SMART:
            return settings.llm_model_smart
        return settings.llm_model_fast

    # -- telemetry ---------------------------------------------------------

    async def _log(self, purpose: Purpose, result: LLMResult | EmbeddingResult) -> None:
        """Record one provider call. Telemetry must never break a request."""
        if self._db is None:
            return
        row = AIGeneration(
            purpose=purpose.value,
            model=result.model,
            input_tokens=getattr(result, "input_tokens", None),
            output_tokens=getattr(result, "output_tokens", None),
            latency_ms=result.latency_ms,
        )
        try:
            self._db.add(row)
            await self._db.flush()
        except Exception:  # pragma: no cover - telemetry is best effort
            logger.warning("Could not record ai_generations row", exc_info=True)

    # -- calls -------------------------------------------------------------

    async def complete(
        self, purpose: Purpose, prompt: str, *, system: str | None = None
    ) -> LLMResult:
        model = self.model_for(purpose)
        result = await self._provider.complete(model=model, prompt=prompt, system=system)
        await self._log(purpose, result)
        return result

    async def complete_json(
        self,
        purpose: Purpose,
        prompt: str,
        schema_model: type[TModel],
        *,
        system: str | None = None,
    ) -> TModel:
        """Return a validated model instance, retrying once on a schema failure."""
        model = self.model_for(purpose)
        schema = schema_model.model_json_schema()
        system_prompt = system or JSON_SYSTEM_PROMPT
        attempt_prompt = prompt
        last_error: ValidationError | ValueError | None = None

        # Doc 06: validate with Pydantic; on failure retry once with the
        # validation error appended; then give up.
        for attempt in (1, 2):
            result = await self._provider.complete_json(
                model=model, prompt=attempt_prompt, schema=schema, system=system_prompt
            )
            await self._log(purpose, result)
            try:
                return schema_model.model_validate_json(result.text)
            except (ValidationError, ValueError) as exc:
                last_error = exc
                logger.info(
                    "Schema validation failed for %s on attempt %d", purpose.value, attempt
                )
                attempt_prompt = prompt + retry_suffix(str(exc))

        raise SchemaValidationError(
            f"{purpose.value}: model output failed {schema_model.__name__} validation "
            f"twice. Last error: {last_error}"
        )

    async def embed(self, text: str) -> EmbeddingResult:
        """Embed one string, padded to the width the schema stores."""
        model = self.model_for(Purpose.EMBEDDING)
        result = await self._provider.embed(model=model, text=text)
        await self._log(Purpose.EMBEDDING, result)
        return result

    async def embed_many(self, texts: list[str]) -> list[EmbeddingResult]:
        return [await self.embed(t) for t in texts]
