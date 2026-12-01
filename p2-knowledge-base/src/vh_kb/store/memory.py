"""In-memory ``ChunkStore``: cosine similarity plus a small BM25 keyword score.

Used by unit tests, offline smoke runs and the retrieval-only eval harness.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence

import numpy as np
from vh_core.contracts import SourceKind

from vh_kb.models import Chunk, Hit
from vh_kb.textutil import tokenize

BM25_K1 = 1.5
BM25_B = 0.75


class InMemoryChunkStore:
    def __init__(self) -> None:
        self._chunks: tuple[Chunk, ...] = ()
        self._matrix = np.zeros((0, 0), dtype=float)
        self._term_counts: tuple[Counter[str], ...] = ()
        self._doc_freq: Counter[str] = Counter()
        self._avg_length = 0.0

    def replace_all(
        self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]
    ) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError(f"{len(chunks)} chunks but {len(embeddings)} embeddings.")
        counts = tuple(Counter(tokenize(chunk.search_text)) for chunk in chunks)
        doc_freq: Counter[str] = Counter()
        for count in counts:
            doc_freq.update(count.keys())
        lengths = [sum(count.values()) for count in counts]
        self._chunks = tuple(chunks)
        self._matrix = np.asarray(embeddings, dtype=float).reshape(len(chunks), -1)
        self._term_counts = counts
        self._doc_freq = doc_freq
        self._avg_length = sum(lengths) / len(lengths) if lengths else 0.0

    def _allowed(self, index: int, kinds: Sequence[SourceKind] | None) -> bool:
        return kinds is None or self._chunks[index].kind in kinds

    def vector_search(
        self, embedding: Sequence[float], limit: int, kinds: Sequence[SourceKind] | None = None
    ) -> list[Hit]:
        if not self._chunks:
            return []
        query = np.asarray(embedding, dtype=float)
        norms = np.linalg.norm(self._matrix, axis=1) * (np.linalg.norm(query) or 1.0)
        norms[norms == 0.0] = 1.0
        scores = (self._matrix @ query) / norms
        order = np.argsort(-scores, kind="stable")
        hits = [
            Hit(self._chunks[i], float(scores[i]), vector_score=float(scores[i]))
            for i in order
            if self._allowed(int(i), kinds)
        ]
        return hits[:limit]

    def _bm25(self, index: int, query_terms: Sequence[str]) -> float:
        counts = self._term_counts[index]
        length = sum(counts.values()) or 1
        total = len(self._chunks)
        score = 0.0
        for term in set(query_terms):
            frequency = counts.get(term, 0)
            if not frequency:
                continue
            idf = math.log(1 + (total - self._doc_freq[term] + 0.5) / (self._doc_freq[term] + 0.5))
            norm = frequency + BM25_K1 * (1 - BM25_B + BM25_B * length / (self._avg_length or 1.0))
            score += idf * frequency * (BM25_K1 + 1) / norm
        return score

    def keyword_search(
        self, query: str, limit: int, kinds: Sequence[SourceKind] | None = None
    ) -> list[Hit]:
        terms = tokenize(query)
        if not terms or not self._chunks:
            return []
        scored = [
            (self._bm25(i, terms), i) for i in range(len(self._chunks)) if self._allowed(i, kinds)
        ]
        ranked = sorted((pair for pair in scored if pair[0] > 0), key=lambda pair: -pair[0])
        return [
            Hit(self._chunks[i], score, keyword_score=score) for score, i in ranked[:limit]
        ]

    def get(self, chunk_id: str) -> Chunk | None:
        return next((chunk for chunk in self._chunks if chunk.chunk_id == chunk_id), None)

    def count(self) -> int:
        return len(self._chunks)
