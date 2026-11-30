"""Embedding width conversion.

nomic-embed-text returns 768 dimensions; the schema stores vector(1536).
"""

from __future__ import annotations

import math

import pytest

from app.llm.base import LLMError
from app.llm.embeddings import STORED_EMBEDDING_DIM, pad_embedding


def test_pads_768_to_the_stored_width() -> None:
    padded = pad_embedding([1.0] * 768)
    assert len(padded) == STORED_EMBEDDING_DIM == 1536
    assert padded[:768] == [1.0] * 768
    assert set(padded[768:]) == {0.0}


def test_native_width_is_returned_unchanged() -> None:
    v = [0.3] * 1536
    assert pad_embedding(v) == v


def test_oversized_embedding_is_refused_rather_than_truncated() -> None:
    # Truncating would silently corrupt similarity; widening the column is the
    # correct response, so this must be an error.
    with pytest.raises(LLMError, match="more than the stored width"):
        pad_embedding([0.1] * 2048)


def test_padding_preserves_cosine_similarity() -> None:
    """The whole justification for padding: cosine is unchanged by zeros."""
    a = [0.1 * i for i in range(768)]
    b = [0.2 * i - 1 for i in range(768)]

    def cosine(x: list[float], y: list[float]) -> float:
        dot = sum(p * q for p, q in zip(x, y, strict=True))
        return dot / (math.sqrt(sum(p * p for p in x)) * math.sqrt(sum(q * q for q in y)))

    assert cosine(pad_embedding(a), pad_embedding(b)) == pytest.approx(cosine(a, b))
