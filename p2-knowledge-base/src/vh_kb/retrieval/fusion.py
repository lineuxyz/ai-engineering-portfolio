"""Reciprocal rank fusion of ranked hit lists."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from vh_kb.models import Hit

RRF_K = 60  # standard constant from Cormack et al. (2009)


def reciprocal_rank_fusion(rankings: Sequence[Sequence[Hit]], k: int = RRF_K) -> list[Hit]:
    """Merge rankings: score(chunk) = sum over lists of 1 / (k + rank), rank starting at 1.

    The merged hit keeps the vector and keyword signals from whichever list had them.
    """
    scores: dict[str, float] = {}
    merged: dict[str, Hit] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            chunk_id = hit.chunk.chunk_id
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
            previous = merged.get(chunk_id)
            merged[chunk_id] = _combine(previous, hit) if previous else hit
    ordered = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
    return [replace(merged[chunk_id], score=scores[chunk_id]) for chunk_id in ordered]


def _combine(first: Hit, second: Hit) -> Hit:
    return replace(
        first,
        vector_score=first.vector_score if first.vector_score is not None else second.vector_score,
        keyword_score=(
            first.keyword_score if first.keyword_score is not None else second.keyword_score
        ),
    )
