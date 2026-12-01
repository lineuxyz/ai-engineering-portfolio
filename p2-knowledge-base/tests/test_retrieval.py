from __future__ import annotations

import pytest
from vh_core.contracts import SourceKind

from tests.conftest import make_chunk
from vh_kb.models import Hit
from vh_kb.retrieval.fusion import reciprocal_rank_fusion
from vh_kb.retrieval.retriever import (
    NAMED_CONFIGS,
    RetrievalConfig,
    RetrievalMode,
    RetrievalResult,
    Retriever,
)


def _hit(chunk_id: str, **signals) -> Hit:
    return Hit(make_chunk(chunk_id), 0.0, **signals)


def test_rrf_rewards_chunks_found_by_both_rankings():
    vector = [_hit("a", vector_score=0.9), _hit("b", vector_score=0.8), _hit("c", vector_score=0.1)]
    keyword = [_hit("c", keyword_score=5.0), _hit("a", keyword_score=1.0)]

    fused = reciprocal_rank_fusion([vector, keyword])

    assert [h.chunk.chunk_id for h in fused] == ["a", "c", "b"]
    assert fused[0].score == pytest.approx(1 / 61 + 1 / 62)


def test_rrf_keeps_signals_from_both_lists_on_the_merged_hit():
    fused = reciprocal_rank_fusion(
        [[_hit("a", vector_score=0.7)], [_hit("a", keyword_score=2.0)]]
    )

    assert fused[0].vector_score == 0.7
    assert fused[0].keyword_score == 2.0


def test_rrf_breaks_ties_deterministically():
    fused = reciprocal_rank_fusion([[_hit("b")], [_hit("a")]])

    assert [h.chunk.chunk_id for h in fused] == ["a", "b"]


def test_rrf_of_nothing_is_empty():
    assert reciprocal_rank_fusion([[], []]) == []


def test_retrieval_config_validates_k_against_candidates():
    with pytest.raises(ValueError):
        RetrievalConfig(RetrievalMode.VECTOR, top_k=10, candidates=5)


def test_named_configs_are_the_systems_of_the_evolution_table():
    assert list(NAMED_CONFIGS) == ["vector", "hybrid", "hybrid+rerank", "hybrid+rerank+law-quota"]
    assert NAMED_CONFIGS["hybrid+rerank"].rerank is True
    assert NAMED_CONFIGS["vector"].mode is RetrievalMode.VECTOR


def test_vector_only_retrieval_finds_the_withdrawal_policy(hash_retriever):
    result = hash_retriever.retrieve(
        "prazo para desistir da compra feita pela internet", NAMED_CONFIGS["vector"]
    )

    sections = {(h.chunk.doc_id, h.chunk.section) for h in result.hits}
    assert ("politica-troca", "2. Desistência de compra feita pela internet") in sections
    assert len(result.hits) == 5
    assert result.max_vector_score is not None


def test_hybrid_retrieval_surfaces_exact_keyword_matches(hash_retriever):
    result = hash_retriever.retrieve("cupom de R$ 20,00 atraso", NAMED_CONFIGS["hybrid"])

    assert any(h.chunk.section == "4. Atraso na entrega" for h in result.hits)


def test_keyword_only_mode_reports_no_vector_score(hash_retriever):
    config = RetrievalConfig(RetrievalMode.KEYWORD)

    result = hash_retriever.retrieve("rastreio", config)

    assert result.max_vector_score is None
    assert result.hits and result.has_relevant(min_vector_score=0.99)


def test_kind_filter_restricts_results_in_every_mode(hash_retriever):
    for config in NAMED_CONFIGS.values():
        result = hash_retriever.retrieve("desistir da compra", config, kinds=[SourceKind.FAQ])

        assert result.hits
        assert {h.chunk.kind for h in result.hits} == {SourceKind.FAQ}


def test_rerank_config_uses_the_injected_reranker(structure_chunks):
    from vh_kb.embeddings.hash import HashEmbedder
    from vh_kb.store.memory import InMemoryChunkStore

    class Reverse:
        def rerank(self, query, hits, top_k):
            return list(reversed(hits))[:top_k]

    embedder = HashEmbedder()
    store = InMemoryChunkStore()
    store.replace_all(
        structure_chunks, embedder.embed_documents([c.search_text for c in structure_chunks])
    )
    plain = Retriever(store, embedder).retrieve("frete grátis", NAMED_CONFIGS["hybrid"])
    reranked = Retriever(store, embedder, Reverse()).retrieve(
        "frete grátis", NAMED_CONFIGS["hybrid+rerank"]
    )

    assert reranked.hits[0].chunk.chunk_id != plain.hits[0].chunk.chunk_id


def test_relevance_gate():
    hit = _hit("a")

    assert RetrievalResult((), 0.9).has_relevant(0.2) is False
    assert RetrievalResult((hit,), 0.1).has_relevant(0.2) is False
    assert RetrievalResult((hit,), 0.5).has_relevant(0.2) is True
    assert RetrievalResult((hit,), None).has_relevant(0.2) is True
