"""P2-specific settings (prefix ``VH_KB_``). Shared settings stay in ``vh_core.config``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from vh_kb.answering.service import DEFAULT_MIN_VECTOR_SCORE
from vh_kb.embeddings.local import DEFAULT_MODEL
from vh_kb.models import ChunkStrategy
from vh_kb.retrieval.cross_encoder import DEFAULT_RERANKER_MODEL

API_PORT = 8002


class KBSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VH_KB_", extra="ignore", frozen=True)

    corpus_dir: Path = Path("corpus")
    migrations_dir: Path = Path("migrations")
    strategy: ChunkStrategy = ChunkStrategy.STRUCTURE
    # "hash" exists for offline smoke runs only; it has no semantic quality.
    embedder: Literal["local", "hash"] = "local"
    embedding_model: str = DEFAULT_MODEL
    # One of vh_kb.retrieval.NAMED_CONFIGS: vector | hybrid | hybrid+rerank
    retrieval: str = "hybrid+rerank"
    reranker_model: str = DEFAULT_RERANKER_MODEL
    min_vector_score: float = DEFAULT_MIN_VECTOR_SCORE


@lru_cache
def get_kb_settings() -> KBSettings:
    return KBSettings()
