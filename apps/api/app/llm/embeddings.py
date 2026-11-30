"""Embedding dimension handling.

The schema stores vector(1536) (doc 04), but the default local model,
nomic-embed-text, returns 768 dimensions. Zero-padding is exact for cosine
similarity -- the dot product and both norms are unchanged by appended zeros --
so a padded 768-dim vector ranks identically to the original. It costs index
space, nothing else.

Every conversion goes through this module so switching embedding models later
means changing one file.
"""

from __future__ import annotations

from app.llm.base import LLMError

# Must match the vector(...) width in the migrations.
STORED_EMBEDDING_DIM = 1536


def pad_embedding(vector: list[float], target_dim: int = STORED_EMBEDDING_DIM) -> list[float]:
    """Zero-pad an embedding up to the stored width."""
    native = len(vector)
    if native == target_dim:
        return list(vector)
    if native > target_dim:
        raise LLMError(
            f"Embedding has {native} dimensions, more than the stored width "
            f"{target_dim}; change the column width rather than truncating."
        )
    return list(vector) + [0.0] * (target_dim - native)
