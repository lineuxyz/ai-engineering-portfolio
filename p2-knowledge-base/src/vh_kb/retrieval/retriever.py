"""Retrieval configurations (vector / hybrid / hybrid+rerank) behind one entry point."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from vh_core.contracts import SourceKind

from vh_kb.embeddings.base import Embedder
from vh_kb.models import Hit
from vh_kb.retrieval.fusion import reciprocal_rank_fusion
from vh_kb.retrieval.quota import enforce_kind_quota
from vh_kb.retrieval.rerank import NoOpReranker, Reranker
from vh_kb.store.base import ChunkStore

DEFAULT_TOP_K = 5
DEFAULT_CANDIDATES = 20


class RetrievalMode(StrEnum):
    VECTOR = "vector"
    KEYWORD = "keyword"
    HYBRID = "hybrid"


@dataclass(frozen=True)
class RetrievalConfig:
    mode: RetrievalMode
    rerank: bool = False
    top_k: int = DEFAULT_TOP_K
    candidates: int = DEFAULT_CANDIDATES
    # Minimum number of law chunks in the final top-k when the candidates hold that many.
    min_law: int = 0

    def __post_init__(self) -> None:
        if self.top_k <= 0 or self.candidates < self.top_k:
            raise ValueError("Need 0 < top_k <= candidates.")
        if not 0 <= self.min_law <= self.top_k:
            raise ValueError("Need 0 <= min_law <= top_k.")


LAW_QUOTA_CONFIG_NAME = "hybrid+rerank+law-quota"
LAW_QUOTA_MIN_LAW = 1

# The systems the eval compares, in order of evolution. Older entries stay unchanged so their
# measured numbers remain reproducible.
NAMED_CONFIGS: dict[str, RetrievalConfig] = {
    "vector": RetrievalConfig(RetrievalMode.VECTOR),
    "hybrid": RetrievalConfig(RetrievalMode.HYBRID),
    "hybrid+rerank": RetrievalConfig(RetrievalMode.HYBRID, rerank=True),
    LAW_QUOTA_CONFIG_NAME: RetrievalConfig(
        RetrievalMode.HYBRID, rerank=True, min_law=LAW_QUOTA_MIN_LAW
    ),
}


@dataclass(frozen=True)
class RetrievalResult:
    hits: tuple[Hit, ...]
    # Best cosine similarity among all candidates; None when no vector search ran.
    max_vector_score: float | None

    def has_relevant(self, min_vector_score: float) -> bool:
        """Relevance gate used before spending an LLM call (see answering.service)."""
        if not self.hits:
            return False
        if self.max_vector_score is None:
            return True  # keyword-only: every returned hit matched a query word
        return self.max_vector_score >= min_vector_score


class Retriever:
    def __init__(
        self, store: ChunkStore, embedder: Embedder, reranker: Reranker | None = None
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._reranker: Reranker = reranker or NoOpReranker()

    def retrieve(
        self,
        query: str,
        config: RetrievalConfig,
        kinds: Sequence[SourceKind] | None = None,
    ) -> RetrievalResult:
        vector_hits: list[Hit] = []
        keyword_hits: list[Hit] = []
        if config.mode in (RetrievalMode.VECTOR, RetrievalMode.HYBRID):
            embedding = self._embedder.embed_query(query)
            vector_hits = self._store.vector_search(embedding, config.candidates, kinds)
        if config.mode in (RetrievalMode.KEYWORD, RetrievalMode.HYBRID):
            keyword_hits = self._store.keyword_search(query, config.candidates, kinds)
        candidates = self._merge(config.mode, vector_hits, keyword_hits)
        final = self._select(query, candidates, config)
        max_vector = max((hit.vector_score for hit in vector_hits), default=None)
        return RetrievalResult(tuple(final), max_vector)

    def _select(self, query: str, candidates: list[Hit], config: RetrievalConfig) -> list[Hit]:
        """Order the candidates and cut to top-k, applying the law quota when configured."""
        keep = len(candidates) if config.min_law else config.top_k
        ranked = (
            self._reranker.rerank(query, candidates, keep) if config.rerank else candidates[:keep]
        )
        if not config.min_law:
            return ranked
        return enforce_kind_quota(ranked, config.top_k, SourceKind.LAW, config.min_law)

    @staticmethod
    def _merge(mode: RetrievalMode, vector: list[Hit], keyword: list[Hit]) -> list[Hit]:
        if mode is RetrievalMode.VECTOR:
            return vector
        if mode is RetrievalMode.KEYWORD:
            return keyword
        return reciprocal_rank_fusion([vector, keyword])
