"""Ollama adapter -- the default provider (doc 00: free, local, offline).

Two things worth knowing about this backend:

* It constrains decoding to a JSON schema when `format` is given a schema
  object, so structured output does not depend on a 3B model obeying a
  "return only JSON" instruction. Validation still runs, but it rarely fails.
* Responses carry prompt_eval_count / eval_count and nanosecond durations,
  which is exactly the telemetry ai_generations wants.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.llm.base import EmbeddingResult, LLMError, LLMResult
from app.llm.embeddings import pad_embedding

_NS_PER_MS = 1_000_000


class OllamaProvider:
    """Talks to a local Ollama daemon over its HTTP API."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 300.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        # Generation on CPU is slow; the default httpx timeout is far too short.
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _chat(
        self,
        *,
        model: str,
        prompt: str,
        system: str | None,
        schema: dict[str, Any] | None,
    ) -> LLMResult:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": False}
        if schema is not None:
            payload["format"] = schema

        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            raise LLMError(
                f"Ollama returned {exc.response.status_code} for model {model}: "
                f"{exc.response.text[:200]}"
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach Ollama at {self._client.base_url}: {exc}") from exc
        except ValueError as exc:
            raise LLMError(f"Ollama returned a non-JSON body: {exc}") from exc

        content = (data.get("message") or {}).get("content")
        if not isinstance(content, str):
            raise LLMError("Ollama response contained no message content")

        total_ns = data.get("total_duration")
        return LLMResult(
            text=content,
            model=str(data.get("model", model)),
            input_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"),
            latency_ms=int(total_ns / _NS_PER_MS) if isinstance(total_ns, int) else None,
        )

    async def complete(
        self, *, model: str, prompt: str, system: str | None = None
    ) -> LLMResult:
        return await self._chat(model=model, prompt=prompt, system=system, schema=None)

    async def complete_json(
        self,
        *,
        model: str,
        prompt: str,
        schema: dict[str, Any],
        system: str | None = None,
    ) -> LLMResult:
        return await self._chat(model=model, prompt=prompt, system=system, schema=schema)

    async def embed(self, *, model: str, text: str) -> EmbeddingResult:
        try:
            response = await self._client.post(
                "/api/embeddings", json={"model": model, "prompt": text}
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            raise LLMError(
                f"Ollama embeddings returned {exc.response.status_code} for {model}"
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach Ollama at {self._client.base_url}: {exc}") from exc
        except ValueError as exc:
            raise LLMError(f"Ollama returned a non-JSON body: {exc}") from exc

        raw = data.get("embedding")
        if not isinstance(raw, list) or not raw:
            raise LLMError(f"Ollama returned no embedding for model {model}")

        vector = [float(x) for x in raw]
        return EmbeddingResult(
            vector=pad_embedding(vector),
            model=model,
            native_dim=len(vector),
        )
