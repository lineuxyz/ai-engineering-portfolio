"""Deterministic bag-of-hashed-words embedder.

TESTS AND OFFLINE SMOKE RUNS ONLY. It has no semantic understanding (synonyms are
unrelated), so retrieval numbers computed with it say nothing about the real system.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence

from vh_kb.embeddings.base import EMBEDDING_DIMENSION
from vh_kb.textutil import tokenize

BYTES_FOR_BUCKET = 4


class HashEmbedder:
    def __init__(self, dimension: int = EMBEDDING_DIMENSION):
        if dimension <= 0:
            raise ValueError("dimension must be positive.")
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        return self._dimension

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self._dimension
        for token in tokenize(text):
            digest = hashlib.md5(token.encode("utf-8"), usedforsecurity=False).digest()
            bucket = int.from_bytes(digest[:BYTES_FOR_BUCKET], "big") % self._dimension
            sign = 1.0 if digest[BYTES_FOR_BUCKET] % 2 == 0 else -1.0
            vector[bucket] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            return vector
        return [value / norm for value in vector]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)
