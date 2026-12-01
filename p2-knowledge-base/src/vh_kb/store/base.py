"""The ``ChunkStore`` protocol: everything retrieval needs from storage."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from vh_core.contracts import SourceKind

from vh_kb.models import Chunk, Hit


class ChunkStore(Protocol):
    def replace_all(
        self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]
    ) -> None:
        """Atomically swap the stored chunks (of this store's strategy) for ``chunks``."""
        ...

    def vector_search(
        self, embedding: Sequence[float], limit: int, kinds: Sequence[SourceKind] | None = None
    ) -> list[Hit]:
        """Nearest chunks by cosine similarity, best first."""
        ...

    def keyword_search(
        self, query: str, limit: int, kinds: Sequence[SourceKind] | None = None
    ) -> list[Hit]:
        """Chunks matching the query words, best first. Chunks without a match are omitted."""
        ...

    def get(self, chunk_id: str) -> Chunk | None: ...

    def count(self) -> int: ...
