from __future__ import annotations

import math
import sys
import types

import pytest

from tests.conftest import make_chunk
from vh_kb.embeddings.hash import HashEmbedder
from vh_kb.embeddings.local import PASSAGE_PREFIX, QUERY_PREFIX, LocalEmbedder
from vh_kb.models import Hit
from vh_kb.retrieval.cross_encoder import CrossEncoderReranker
from vh_kb.retrieval.rerank import NoOpReranker


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_hash_embedder_is_deterministic_and_normalised():
    embedder = HashEmbedder(dimension=64)

    first = embedder.embed_query("prazo de troca de produto")
    second = embedder.embed_query("prazo de troca de produto")

    assert first == second
    assert math.isclose(math.sqrt(sum(v * v for v in first)), 1.0)
    assert len(first) == 64


def test_hash_embedder_ranks_overlapping_text_above_unrelated_text():
    embedder = HashEmbedder()
    query = embedder.embed_query("prazo para desistir da compra")
    close, far = embedder.embed_documents(
        ["desistir da compra no prazo de sete dias", "frete grátis para a região sul"]
    )

    assert _cosine(query, close) > _cosine(query, far)


def test_hash_embedder_returns_zero_vector_for_text_with_only_stopwords():
    assert set(HashEmbedder(dimension=8).embed_query("de a o")) == {0.0}


def test_hash_embedder_rejects_non_positive_dimension():
    with pytest.raises(ValueError):
        HashEmbedder(dimension=0)


class _FakeSentenceModel:
    def __init__(self, name: str, dimension: int = 384):
        self.name = name
        self.dimension = dimension
        self.encoded: list[list[str]] = []

    def get_sentence_embedding_dimension(self) -> int:
        return self.dimension

    def encode(self, texts, **_kwargs):
        self.encoded.append(list(texts))
        return [[1.0] + [0.0] * (self.dimension - 1) for _ in texts]


@pytest.fixture
def fake_sentence_transformers(monkeypatch):
    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = _FakeSentenceModel
    module.CrossEncoder = lambda name: types.SimpleNamespace(
        predict=lambda pairs: [float(len(pair[1])) for pair in pairs]
    )
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    return module


def test_local_embedder_prefixes_queries_and_passages(fake_sentence_transformers):
    embedder = LocalEmbedder("any-model")

    query = embedder.embed_query("pergunta")
    documents = embedder.embed_documents(["a", "b"])

    assert len(query) == embedder.dimension == 384
    assert len(documents) == 2
    assert embedder._model.encoded == [[QUERY_PREFIX + "pergunta"], [PASSAGE_PREFIX + "a", PASSAGE_PREFIX + "b"]]


def test_local_embedder_rejects_a_model_with_the_wrong_dimension(monkeypatch):
    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = lambda name: _FakeSentenceModel(name, dimension=768)
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)

    with pytest.raises(ValueError, match="vector\\(384\\)"):
        LocalEmbedder("big-model")


def test_local_embedder_explains_how_to_install_the_extra(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)

    with pytest.raises(RuntimeError, match=r"\[models\]"):
        LocalEmbedder()


def test_cross_encoder_reranker_reorders_by_model_score(fake_sentence_transformers):
    reranker = CrossEncoderReranker("any-model")
    short = Hit(make_chunk("d#a", "curto"), 0.9)
    long = Hit(make_chunk("d#b", "texto bem mais longo que o outro"), 0.1)

    reranked = reranker.rerank("pergunta", [short, long], top_k=1)

    assert [h.chunk.chunk_id for h in reranked] == ["d#b"]
    assert reranker.rerank("pergunta", [], top_k=3) == []


def test_cross_encoder_reranker_explains_how_to_install_the_extra(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)

    with pytest.raises(RuntimeError, match=r"\[models\]"):
        CrossEncoderReranker()


def test_noop_reranker_keeps_order_and_truncates():
    hits = [Hit(make_chunk(f"d#{i}"), 1.0 - i / 10) for i in range(4)]

    assert NoOpReranker().rerank("q", hits, top_k=2) == hits[:2]
