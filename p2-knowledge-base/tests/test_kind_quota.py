"""Source-kind quota in the final top-k (ADR 0005), tested with fakes and the in-memory store."""

from __future__ import annotations

import pytest
from vh_core.contracts import SourceKind

from tests.conftest import make_chunk
from vh_kb.embeddings.hash import HashEmbedder
from vh_kb.models import Hit
from vh_kb.retrieval.quota import enforce_kind_quota
from vh_kb.retrieval.retriever import (
    LAW_QUOTA_CONFIG_NAME,
    NAMED_CONFIGS,
    RetrievalConfig,
    RetrievalMode,
    Retriever,
)
from vh_kb.store.memory import InMemoryChunkStore


def _hit(chunk_id: str, kind: SourceKind) -> Hit:
    return Hit(make_chunk(chunk_id, kind=kind), 0.0)


def _ids(hits) -> list[str]:
    return [hit.chunk.chunk_id for hit in hits]


def _ranked() -> list[Hit]:
    kinds = [
        ("p1", SourceKind.POLICY),
        ("p2", SourceKind.POLICY),
        ("f1", SourceKind.FAQ),
        ("p3", SourceKind.POLICY),
        ("p4", SourceKind.POLICY),
        ("l1", SourceKind.LAW),
        ("p5", SourceKind.POLICY),
        ("l2", SourceKind.LAW),
    ]
    return [_hit(chunk_id, kind) for chunk_id, kind in kinds]


def test_quota_pulls_the_best_ranked_law_chunk_into_the_top_k():
    result = enforce_kind_quota(_ranked(), top_k=5, kind=SourceKind.LAW, minimum=1)

    assert _ids(result) == ["p1", "p2", "f1", "p3", "l1"]


def test_quota_drops_the_lowest_ranked_non_law_chunks_first():
    result = enforce_kind_quota(_ranked(), top_k=5, kind=SourceKind.LAW, minimum=2)

    assert _ids(result) == ["p1", "p2", "f1", "l1", "l2"]


def test_quota_leaves_the_ranking_untouched_when_it_is_already_met():
    ranked = [_hit("l1", SourceKind.LAW), *_ranked()]

    result = enforce_kind_quota(ranked, top_k=5, kind=SourceKind.LAW, minimum=1)

    assert _ids(result) == _ids(ranked[:5])


def test_quota_takes_what_exists_when_the_candidates_hold_fewer_law_chunks_than_asked():
    ranked = [_hit(f"p{i}", SourceKind.POLICY) for i in range(6)] + [_hit("l1", SourceKind.LAW)]

    result = enforce_kind_quota(ranked, top_k=5, kind=SourceKind.LAW, minimum=3)

    assert _ids(result) == ["p0", "p1", "p2", "p3", "l1"]


def test_quota_changes_nothing_when_no_candidate_is_law():
    ranked = [_hit(f"p{i}", SourceKind.POLICY) for i in range(7)]

    result = enforce_kind_quota(ranked, top_k=5, kind=SourceKind.LAW, minimum=2)

    assert _ids(result) == _ids(ranked[:5])


def test_quota_with_minimum_zero_is_a_plain_truncation():
    result = enforce_kind_quota(_ranked(), top_k=5, kind=SourceKind.LAW, minimum=0)

    assert _ids(result) == ["p1", "p2", "f1", "p3", "p4"]


def test_quota_does_not_mutate_its_input():
    ranked = _ranked()
    before = list(ranked)

    enforce_kind_quota(ranked, top_k=5, kind=SourceKind.LAW, minimum=2)

    assert ranked == before


def test_config_rejects_a_quota_larger_than_top_k():
    with pytest.raises(ValueError):
        RetrievalConfig(RetrievalMode.HYBRID, top_k=3, candidates=10, min_law=4)


def test_config_rejects_a_negative_quota():
    with pytest.raises(ValueError):
        RetrievalConfig(RetrievalMode.HYBRID, min_law=-1)


def test_the_law_quota_config_is_added_and_the_old_configs_have_no_quota():
    assert LAW_QUOTA_CONFIG_NAME in NAMED_CONFIGS
    assert NAMED_CONFIGS[LAW_QUOTA_CONFIG_NAME].min_law >= 1
    assert NAMED_CONFIGS[LAW_QUOTA_CONFIG_NAME].rerank is True
    for name in ("vector", "hybrid", "hybrid+rerank"):
        assert NAMED_CONFIGS[name].min_law == 0


class _PolicyFirst:
    """Fake reranker: puts every non-law chunk above every law chunk, like the measured failure."""

    def rerank(self, query, hits, top_k):
        ordered = sorted(hits, key=lambda hit: hit.chunk.kind is SourceKind.LAW)
        return ordered[:top_k]


def _retriever(chunks) -> Retriever:
    embedder = HashEmbedder()
    store = InMemoryChunkStore()
    store.replace_all(chunks, embedder.embed_documents([c.search_text for c in chunks]))
    return Retriever(store, embedder, _PolicyFirst())


def _mixed_chunks():
    policies = [
        make_chunk(f"pol#{i}", f"prazo de desistência compra internet política {i}")
        for i in range(8)
    ]
    laws = [
        make_chunk(
            "cdc#art-49",
            "prazo de desistência compra internet sete dias",
            SourceKind.LAW,
            "Art. 49",
            "CDC",
        )
    ]
    return policies + laws


def test_without_a_quota_the_policy_first_ranking_hides_the_law():
    retriever = _retriever(_mixed_chunks())

    result = retriever.retrieve("prazo de desistência compra internet", NAMED_CONFIGS["hybrid+rerank"])

    assert "cdc#art-49" not in _ids(result.hits)


def test_with_a_quota_the_law_chunk_reaches_the_final_top_k():
    retriever = _retriever(_mixed_chunks())

    result = retriever.retrieve(
        "prazo de desistência compra internet", NAMED_CONFIGS[LAW_QUOTA_CONFIG_NAME]
    )

    assert "cdc#art-49" in _ids(result.hits)
    assert len(result.hits) == NAMED_CONFIGS[LAW_QUOTA_CONFIG_NAME].top_k


def test_quota_does_not_override_a_kind_filter():
    retriever = _retriever(_mixed_chunks())

    result = retriever.retrieve(
        "prazo de desistência compra internet",
        NAMED_CONFIGS[LAW_QUOTA_CONFIG_NAME],
        kinds=[SourceKind.POLICY],
    )

    assert {hit.chunk.kind for hit in result.hits} == {SourceKind.POLICY}


def test_quota_without_rerank_also_applies_to_the_fused_order():
    retriever = _retriever(_mixed_chunks())
    config = RetrievalConfig(RetrievalMode.VECTOR, rerank=False, top_k=2, candidates=9, min_law=1)

    result = retriever.retrieve("política", config)

    assert any(hit.chunk.kind is SourceKind.LAW for hit in result.hits)
