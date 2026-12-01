"""Cross-encoder reranker (optional ``[models]`` extra, lazy import).

Not exercised by the unit tests; exercised for real by the eval run (see evals/results/).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from vh_kb.models import Hit

DEFAULT_RERANKER_MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
MODELS_EXTRA_HINT = 'Install the optional extra: pip install -e ".[models]"'


class CrossEncoderReranker:
    def __init__(self, model_name: str = DEFAULT_RERANKER_MODEL):
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as exc:
            raise RuntimeError(
                f"sentence-transformers is not installed. {MODELS_EXTRA_HINT}"
            ) from exc
        self._model = CrossEncoder(model_name)

    def rerank(self, query: str, hits: Sequence[Hit], top_k: int) -> list[Hit]:
        if not hits:
            return []
        pairs = [(query, hit.chunk.search_text) for hit in hits]
        scores = self._model.predict(pairs)
        rescored = [
            replace(hit, score=float(score)) for hit, score in zip(hits, scores, strict=True)
        ]
        return sorted(rescored, key=lambda hit: -hit.score)[:top_k]
