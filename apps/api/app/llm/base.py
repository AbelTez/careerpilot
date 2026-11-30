"""Provider-agnostic contract for every LLM call in CareerPilot.

Nothing outside app/llm imports a provider directly: callers depend on
LLMClient and on Purpose, and the gateway decides which model tier and which
provider actually serve the request.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class ModelTier(StrEnum):
    """Which configured model a call should use."""

    FAST = "fast"
    SMART = "smart"


class Purpose(StrEnum):
    """The five AI jobs of doc 06, plus their model tier (see PURPOSE_TIERS)."""

    CV_PARSING = "cv_parsing"
    REQUIREMENT_EXTRACTION = "requirement_extraction"
    MATCH_EXPLANATION = "match_explanation"
    DOCUMENT_GENERATION = "document_generation"
    FACT_CHECK = "fact_check"
    EMBEDDING = "embedding"


# Doc 06: scoring is deterministic code; only document generation needs the
# expensive tier. Keeping this as data makes the routing testable.
PURPOSE_TIERS: dict[Purpose, ModelTier] = {
    # Doc 06 puts CV parsing on the fast tier, but measured against a real CV
    # llama3.2:3b returned zero experiences and zero projects, which empties the
    # whole onboarding screen. qwen2.5:7b-instruct extracts both correctly.
    # Onboarding happens once per candidate, so ~60s instead of ~25s is a fair
    # trade for a profile that is actually populated.
    Purpose.CV_PARSING: ModelTier.SMART,
    Purpose.REQUIREMENT_EXTRACTION: ModelTier.FAST,
    Purpose.MATCH_EXPLANATION: ModelTier.FAST,
    Purpose.DOCUMENT_GENERATION: ModelTier.SMART,
    Purpose.FACT_CHECK: ModelTier.FAST,
    Purpose.EMBEDDING: ModelTier.FAST,
}


@dataclass(frozen=True, slots=True)
class LLMResult:
    """One completed model call, with the telemetry ai_generations records."""

    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None

    @property
    def total_tokens(self) -> int | None:
        if self.input_tokens is None and self.output_tokens is None:
            return None
        return (self.input_tokens or 0) + (self.output_tokens or 0)


@dataclass(frozen=True, slots=True)
class EmbeddingResult:
    """An embedding, already padded to the dimension the schema stores."""

    vector: list[float]
    model: str
    native_dim: int
    latency_ms: int | None = None


class LLMError(RuntimeError):
    """A provider call failed, or its output could not be used."""


class SchemaValidationError(LLMError):
    """The model's JSON did not satisfy the requested schema, twice."""


@runtime_checkable
class LLMProvider(Protocol):
    """What every adapter (Ollama, free API, replay) must implement."""

    async def complete(
        self, *, model: str, prompt: str, system: str | None = None
    ) -> LLMResult: ...

    async def complete_json(
        self,
        *,
        model: str,
        prompt: str,
        schema: dict[str, Any],
        system: str | None = None,
    ) -> LLMResult: ...

    async def embed(self, *, model: str, text: str) -> EmbeddingResult: ...

    async def aclose(self) -> None: ...
