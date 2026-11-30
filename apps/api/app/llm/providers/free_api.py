"""OpenAI-compatible adapter for an optional free API tier (doc 17).

Used only to speed up rehearsals: a 7B model on CPU takes minutes to write a
CV, which is too slow to demo live. Groq and Gemini both expose an
OpenAI-compatible /chat/completions endpoint, so one adapter covers them.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.llm.base import EmbeddingResult, LLMError, LLMResult
from app.llm.embeddings import pad_embedding


class FreeApiProvider:
    """Any OpenAI-compatible chat-completions endpoint."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._client.post(path, json=payload)
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            return data
        except httpx.HTTPStatusError as exc:
            raise LLMError(
                f"Free API tier returned {exc.response.status_code}: {exc.response.text[:200]}"
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach the free API tier: {exc}") from exc
        except ValueError as exc:
            raise LLMError(f"Free API tier returned a non-JSON body: {exc}") from exc

    async def _chat(
        self,
        *,
        model: str,
        prompt: str,
        system: str | None,
        json_mode: bool,
    ) -> LLMResult:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {"model": model, "messages": messages}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        data = await self._post("/chat/completions", payload)
        choices = data.get("choices") or []
        if not choices:
            raise LLMError("Free API tier returned no choices")
        content = (choices[0].get("message") or {}).get("content")
        if not isinstance(content, str):
            raise LLMError("Free API tier returned no message content")

        usage = data.get("usage") or {}
        return LLMResult(
            text=content,
            model=str(data.get("model", model)),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
        )

    async def complete(
        self, *, model: str, prompt: str, system: str | None = None
    ) -> LLMResult:
        return await self._chat(model=model, prompt=prompt, system=system, json_mode=False)

    async def complete_json(
        self,
        *,
        model: str,
        prompt: str,
        schema: dict[str, Any],
        system: str | None = None,
    ) -> LLMResult:
        # Most OpenAI-compatible tiers accept only a coarse json_object mode, so
        # the schema is restated in the prompt and the gateway still validates.
        return await self._chat(model=model, prompt=prompt, system=system, json_mode=True)

    async def embed(self, *, model: str, text: str) -> EmbeddingResult:
        data = await self._post("/embeddings", {"model": model, "input": text})
        items = data.get("data") or []
        if not items:
            raise LLMError("Free API tier returned no embedding")
        vector = [float(x) for x in items[0].get("embedding", [])]
        if not vector:
            raise LLMError("Free API tier returned an empty embedding")
        return EmbeddingResult(
            vector=pad_embedding(vector), model=model, native_dim=len(vector)
        )
