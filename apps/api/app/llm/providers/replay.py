"""Record/replay cassettes -- the demo's offline guarantee.

Doc 00 lists "record/replay cassettes, then Ollama" as the fallback for the AI
model during a pitch, and doc 10 wants the demo to work with Wi-Fi off. This
provider wraps a real one: with LLM_RECORD=true it passes calls through and
writes the response to seed/llm_cassettes/; with LLM_PROVIDER=replay it serves
only from disk and never touches the network.

Cassette keys hash the inputs that change the output (provider kind, model,
system, prompt, schema), so an unchanged call replays and a changed one is a
visible miss rather than a stale answer.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

from app.llm.base import EmbeddingResult, LLMError, LLMProvider, LLMResult

T = TypeVar("T")


def cassette_key(
    kind: str,
    model: str,
    prompt: str,
    *,
    system: str | None = None,
    schema: dict[str, Any] | None = None,
) -> str:
    payload = json.dumps(
        {
            "kind": kind,
            "model": model,
            "system": system,
            "prompt": prompt,
            "schema": schema,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


class CassetteProvider:
    """Serves recorded responses, optionally recording through to an inner provider."""

    def __init__(
        self,
        cassette_dir: Path,
        *,
        inner: LLMProvider | None = None,
        record: bool = False,
    ) -> None:
        self._dir = Path(cassette_dir)
        self._inner = inner
        self._record = record
        if self._record:
            self._dir.mkdir(parents=True, exist_ok=True)

    async def aclose(self) -> None:
        if self._inner is not None:
            await self._inner.aclose()

    def _path(self, key: str) -> Path:
        return self._dir / f"{key}.json"

    def _read(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        if not path.is_file():
            return None
        try:
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            return data
        except (OSError, ValueError) as exc:
            raise LLMError(f"Cassette {path.name} is unreadable: {exc}") from exc

    def _write(self, key: str, data: dict[str, Any]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path(key).write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    async def _serve(
        self,
        kind: str,
        key: str,
        produce: Callable[[], Awaitable[T]],
        to_dict: Callable[[T], dict[str, Any]],
        from_dict: Callable[[dict[str, Any]], T],
    ) -> T:
        cached = self._read(key)
        if cached is not None:
            return from_dict(cached)
        if self._inner is None or not self._record:
            raise LLMError(
                f"No cassette for this {kind} call (key {key}). Re-record with "
                "LLM_RECORD=true and a reachable provider."
            )
        result = await produce()
        self._write(key, to_dict(result))
        return result

    async def complete(
        self, *, model: str, prompt: str, system: str | None = None
    ) -> LLMResult:
        key = cassette_key("complete", model, prompt, system=system)

        async def produce() -> LLMResult:
            assert self._inner is not None
            return await self._inner.complete(model=model, prompt=prompt, system=system)

        return await self._serve(
            "completion", key, produce, _result_to_dict, _result_from_dict
        )

    async def complete_json(
        self,
        *,
        model: str,
        prompt: str,
        schema: dict[str, Any],
        system: str | None = None,
    ) -> LLMResult:
        key = cassette_key("complete_json", model, prompt, system=system, schema=schema)

        async def produce() -> LLMResult:
            assert self._inner is not None
            return await self._inner.complete_json(
                model=model, prompt=prompt, schema=schema, system=system
            )

        return await self._serve(
            "json completion", key, produce, _result_to_dict, _result_from_dict
        )

    async def embed(self, *, model: str, text: str) -> EmbeddingResult:
        key = cassette_key("embed", model, text)

        async def produce() -> EmbeddingResult:
            assert self._inner is not None
            return await self._inner.embed(model=model, text=text)

        return await self._serve(
            "embedding", key, produce, _embedding_to_dict, _embedding_from_dict
        )


def _result_to_dict(r: LLMResult) -> dict[str, Any]:
    return {
        "text": r.text,
        "model": r.model,
        "input_tokens": r.input_tokens,
        "output_tokens": r.output_tokens,
        "latency_ms": r.latency_ms,
    }


def _result_from_dict(d: dict[str, Any]) -> LLMResult:
    return LLMResult(
        text=d["text"],
        model=d["model"],
        input_tokens=d.get("input_tokens"),
        output_tokens=d.get("output_tokens"),
        latency_ms=d.get("latency_ms"),
    )


def _embedding_to_dict(r: EmbeddingResult) -> dict[str, Any]:
    return {
        "vector": r.vector,
        "model": r.model,
        "native_dim": r.native_dim,
        "latency_ms": r.latency_ms,
    }


def _embedding_from_dict(d: dict[str, Any]) -> EmbeddingResult:
    return EmbeddingResult(
        vector=[float(x) for x in d["vector"]],
        model=d["model"],
        native_dim=int(d["native_dim"]),
        latency_ms=d.get("latency_ms"),
    )
