"""Local multilingual sentence embeddings (optional ``[models]`` extra).

Anthropic offers no embeddings endpoint (see docs/adr/0002-embeddings.md), so vectors
come from a local sentence-transformers model. The import is lazy: the base install and
the test suite never load torch.

Not exercised by the unit tests (they never load torch); exercised for real by the eval run
(see evals/results/).
"""

from __future__ import annotations

from collections.abc import Sequence

from vh_kb.embeddings.base import EMBEDDING_DIMENSION

DEFAULT_MODEL = "intfloat/multilingual-e5-small"
QUERY_PREFIX = "query: "
PASSAGE_PREFIX = "passage: "
MODELS_EXTRA_HINT = 'Install the optional extra: pip install -e ".[models]"'


class LocalEmbedder:
    def __init__(self, model_name: str = DEFAULT_MODEL, batch_size: int = 32):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                f"sentence-transformers is not installed. {MODELS_EXTRA_HINT}"
            ) from exc
        self._model = SentenceTransformer(model_name)
        self._batch_size = batch_size
        # Renamed in sentence-transformers 5; keep working with older releases.
        get_dimension = getattr(
            self._model, "get_embedding_dimension", None
        ) or self._model.get_sentence_embedding_dimension
        dimension = get_dimension()
        if dimension != EMBEDDING_DIMENSION:
            raise ValueError(
                f"Model '{model_name}' has dimension {dimension}, but the database column is "
                f"vector({EMBEDDING_DIMENSION}). Pick a {EMBEDDING_DIMENSION}-dim model or "
                "change the migration."
            )
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        return self._dimension

    def _encode(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(
            texts, batch_size=self._batch_size, normalize_embeddings=True, show_progress_bar=False
        )
        return [list(map(float, vector)) for vector in vectors]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._encode([PASSAGE_PREFIX + text for text in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._encode([QUERY_PREFIX + text])[0]
