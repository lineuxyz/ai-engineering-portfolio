"""The ``Reranker`` protocol and the no-op implementation."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from vh_kb.models import Hit


class Reranker(Protocol):
    def rerank(self, query: str, hits: Sequence[Hit], top_k: int) -> list[Hit]:
        """Reorder ``hits`` by relevance to ``query`` and keep the best ``top_k``."""
        ...


class NoOpReranker:
    """Keeps the incoming order; the baseline the cross-encoder is compared against."""

    def rerank(self, query: str, hits: Sequence[Hit], top_k: int) -> list[Hit]:
        return list(hits[:top_k])
