"""Builds the real object graph (Postgres store, embedder, reranker, LLM) from settings."""

from __future__ import annotations

import psycopg
from psycopg.rows import dict_row
from vh_core.config import Settings, get_settings
from vh_core.llm.base import LLMClient
from vh_core.llm.factory import build_llm

from vh_kb.answering.service import AnswerConfig, AnswerService
from vh_kb.embeddings.base import Embedder
from vh_kb.embeddings.hash import HashEmbedder
from vh_kb.retrieval.rerank import NoOpReranker, Reranker
from vh_kb.retrieval.retriever import NAMED_CONFIGS, Retriever
from vh_kb.settings import KBSettings, get_kb_settings
from vh_kb.store.pg import PgChunkStore


def build_embedder(settings: KBSettings) -> Embedder:
    if settings.embedder == "hash":
        return HashEmbedder()
    from vh_kb.embeddings.local import LocalEmbedder

    return LocalEmbedder(settings.embedding_model)


def build_reranker(settings: KBSettings) -> Reranker:
    if not NAMED_CONFIGS[settings.retrieval].rerank:
        return NoOpReranker()
    from vh_kb.retrieval.cross_encoder import CrossEncoderReranker

    return CrossEncoderReranker(settings.reranker_model)


def build_service(
    kb_settings: KBSettings | None = None,
    core_settings: Settings | None = None,
    llm: LLMClient | None = None,
) -> AnswerService:
    """Wire the production service. Raises on a bad config so the app fails at startup."""
    kb = kb_settings or get_kb_settings()
    core = core_settings or get_settings()
    if kb.retrieval not in NAMED_CONFIGS:
        raise ValueError(
            f"VH_KB_RETRIEVAL='{kb.retrieval}' is not one of {sorted(NAMED_CONFIGS)}."
        )
    connection = psycopg.connect(core.database_url, row_factory=dict_row, autocommit=True)
    store = PgChunkStore(connection, kb.strategy)
    retriever = Retriever(store, build_embedder(kb), build_reranker(kb))
    config = AnswerConfig(
        model=core.llm_model_small,
        retrieval=NAMED_CONFIGS[kb.retrieval],
        min_vector_score=kb.min_vector_score,
    )
    return AnswerService(retriever, llm or build_llm(core), config)
