"""The ``Embedder`` protocol. Documents and queries are embedded separately because
several retrieval models (e5, bge) expect different prefixes for each."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

# Must match the vector(N) column in migrations/p2_001_kb.sql.
EMBEDDING_DIMENSION = 384


class Embedder(Protocol):
    @property
    def dimension(self) -> int: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...
