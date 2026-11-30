"""Record/replay cassettes -- the demo's offline guarantee (docs 00 and 10)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.llm.base import EmbeddingResult, LLMError, LLMResult
from app.llm.embeddings import pad_embedding
from app.llm.providers.replay import CassetteProvider, cassette_key


class CountingProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, *, model: str, prompt: str, system: str | None = None) -> LLMResult:
        self.calls += 1
        return LLMResult(text=f"reply {self.calls}", model=model, input_tokens=5, output_tokens=2)

    async def complete_json(
        self, *, model: str, prompt: str, schema: dict[str, Any], system: str | None = None
    ) -> LLMResult:
        self.calls += 1
        return LLMResult(text='{"ok": true}', model=model)

    async def embed(self, *, model: str, text: str) -> EmbeddingResult:
        self.calls += 1
        return EmbeddingResult(vector=pad_embedding([0.25] * 768), model=model, native_dim=768)

    async def aclose(self) -> None:
        return None


async def test_record_then_replay_without_touching_the_provider(tmp_path: Path) -> None:
    inner = CountingProvider()
    recorder = CassetteProvider(tmp_path, inner=inner, record=True)

    first = await recorder.complete(model="llama3.2:3b", prompt="hello")
    assert inner.calls == 1
    assert list(tmp_path.glob("*.json"))

    # Same inputs again: served from disk, provider untouched.
    second = await recorder.complete(model="llama3.2:3b", prompt="hello")
    assert inner.calls == 1
    assert second.text == first.text
    assert second.input_tokens == 5

    # A pure replay provider (what DEMO_MODE uses) also serves it with no inner.
    offline = CassetteProvider(tmp_path, inner=None, record=False)
    assert (await offline.complete(model="llama3.2:3b", prompt="hello")).text == first.text


async def test_replay_miss_is_a_loud_error_not_a_silent_call(tmp_path: Path) -> None:
    offline = CassetteProvider(tmp_path, inner=None, record=False)
    with pytest.raises(LLMError, match="No cassette"):
        await offline.complete(model="llama3.2:3b", prompt="never recorded")


async def test_changed_prompt_is_a_different_cassette(tmp_path: Path) -> None:
    inner = CountingProvider()
    recorder = CassetteProvider(tmp_path, inner=inner, record=True)

    await recorder.complete(model="llama3.2:3b", prompt="one")
    await recorder.complete(model="llama3.2:3b", prompt="two")

    assert inner.calls == 2
    assert len(list(tmp_path.glob("*.json"))) == 2


def test_key_depends_on_every_input_that_changes_the_output() -> None:
    base = cassette_key("complete", "m", "p", system="s", schema={"a": 1})
    assert base == cassette_key("complete", "m", "p", system="s", schema={"a": 1})
    assert base != cassette_key("complete", "m", "p", system="s", schema={"a": 2})
    assert base != cassette_key("complete", "m", "p", system="other", schema={"a": 1})
    assert base != cassette_key("complete", "other", "p", system="s", schema={"a": 1})
    assert base != cassette_key("complete_json", "m", "p", system="s", schema={"a": 1})


async def test_embeddings_round_trip_through_a_cassette(tmp_path: Path) -> None:
    inner = CountingProvider()
    recorder = CassetteProvider(tmp_path, inner=inner, record=True)

    recorded = await recorder.embed(model="nomic-embed-text", text="engineer")
    replayed = await CassetteProvider(tmp_path).embed(
        model="nomic-embed-text", text="engineer"
    )

    assert inner.calls == 1
    assert replayed.native_dim == 768
    assert len(replayed.vector) == 1536
    assert replayed.vector == recorded.vector
