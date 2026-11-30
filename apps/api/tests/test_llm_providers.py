"""Ollama adapter, driven by a mocked HTTP transport (no daemon needed)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.llm.base import LLMError
from app.llm.providers.ollama import OllamaProvider

# A real /api/chat body, trimmed to the fields the adapter reads.
CHAT_BODY: dict[str, Any] = {
    "model": "llama3.2:3b",
    "message": {"role": "assistant", "content": '{"capital": "Tokyo"}'},
    "done_reason": "stop",
    "prompt_eval_count": 26,
    "eval_count": 8,
    "total_duration": 2_818_181_828,
    "load_duration": 2_067_112_328,
}


def provider_with(handler: Any) -> OllamaProvider:
    return OllamaProvider("http://ollama:11434", transport=httpx.MockTransport(handler))


async def test_complete_json_sends_schema_and_parses_telemetry() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json=CHAT_BODY)

    p = provider_with(handler)
    result = await p.complete_json(
        model="llama3.2:3b",
        prompt="Country Japan, capital?",
        schema={"type": "object", "properties": {"capital": {"type": "string"}}},
        system="be terse",
    )
    await p.aclose()

    assert seen["url"].endswith("/api/chat")
    # The schema must reach Ollama's `format` field: that is what constrains
    # decoding, rather than hoping a 3B model obeys a prompt.
    assert seen["payload"]["format"]["properties"]["capital"]["type"] == "string"
    assert seen["payload"]["stream"] is False
    assert seen["payload"]["messages"][0] == {"role": "system", "content": "be terse"}

    assert result.text == '{"capital": "Tokyo"}'
    assert result.input_tokens == 26
    assert result.output_tokens == 8
    assert result.total_tokens == 34
    assert result.latency_ms == 2818  # nanoseconds -> milliseconds


async def test_complete_omits_format_when_no_schema() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json=CHAT_BODY)

    p = provider_with(handler)
    await p.complete(model="llama3.2:3b", prompt="hi")
    await p.aclose()

    assert "format" not in seen["payload"]
    assert seen["payload"]["messages"] == [{"role": "user", "content": "hi"}]


async def test_embed_pads_768_to_1536() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embedding": [0.5] * 768})

    p = provider_with(handler)
    result = await p.embed(model="nomic-embed-text", text="backend engineer")
    await p.aclose()

    assert result.native_dim == 768
    assert len(result.vector) == 1536
    assert result.vector[767] == 0.5
    assert result.vector[768:] == [0.0] * 768


async def test_http_error_becomes_llm_error() -> None:
    p = provider_with(lambda _: httpx.Response(500, text="boom"))
    with pytest.raises(LLMError, match="500"):
        await p.complete(model="llama3.2:3b", prompt="hi")
    await p.aclose()


async def test_connection_failure_becomes_llm_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    p = provider_with(handler)
    with pytest.raises(LLMError, match="Could not reach Ollama"):
        await p.complete(model="llama3.2:3b", prompt="hi")
    await p.aclose()


async def test_missing_content_becomes_llm_error() -> None:
    p = provider_with(lambda _: httpx.Response(200, json={"model": "x", "message": {}}))
    with pytest.raises(LLMError, match="no message content"):
        await p.complete(model="llama3.2:3b", prompt="hi")
    await p.aclose()


async def test_empty_embedding_becomes_llm_error() -> None:
    p = provider_with(lambda _: httpx.Response(200, json={"embedding": []}))
    with pytest.raises(LLMError, match="no embedding"):
        await p.embed(model="nomic-embed-text", text="x")
    await p.aclose()
