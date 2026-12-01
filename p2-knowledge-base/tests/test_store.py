from __future__ import annotations

from datetime import date

import pytest
from vh_core.contracts import SourceKind

from tests.conftest import make_chunk
from vh_kb.embeddings.hash import HashEmbedder
from vh_kb.models import ChunkStrategy
from vh_kb.store.memory import InMemoryChunkStore
from vh_kb.store.pg import PgChunkStore, tsquery_from, vector_literal

CHUNKS = [
    make_chunk("d#troca", "desistir da compra em três dias após o recebimento", SourceKind.POLICY),
    make_chunk("d#frete", "frete grátis acima de duzentos reais", SourceKind.POLICY),
    make_chunk("d#lei", "Art. 49. O consumidor pode desistir do contrato", SourceKind.LAW),
]


@pytest.fixture
def store() -> InMemoryChunkStore:
    embedder = HashEmbedder()
    memory = InMemoryChunkStore()
    memory.replace_all(CHUNKS, embedder.embed_documents([c.search_text for c in CHUNKS]))
    return memory


def test_vector_search_returns_best_match_first_with_cosine_scores(store):
    query = HashEmbedder().embed_query("desistir da compra")

    hits = store.vector_search(query, limit=3)

    assert hits[0].chunk.chunk_id in {"d#troca", "d#lei"}
    assert hits[0].vector_score == hits[0].score
    assert hits[0].score >= hits[-1].score


def test_vector_search_respects_limit_and_kind_filter(store):
    query = HashEmbedder().embed_query("desistir")

    hits = store.vector_search(query, limit=5, kinds=[SourceKind.LAW])

    assert [h.chunk.chunk_id for h in hits] == ["d#lei"]
    assert len(store.vector_search(query, limit=1)) == 1


def test_keyword_search_matches_only_chunks_containing_query_words(store):
    hits = store.keyword_search("frete grátis", limit=5)

    assert [h.chunk.chunk_id for h in hits] == ["d#frete"]
    assert hits[0].keyword_score and hits[0].keyword_score > 0


def test_keyword_search_ignores_stopword_only_queries_and_applies_filters(store):
    assert store.keyword_search("de a o", limit=5) == []
    assert store.keyword_search("desistir", limit=5, kinds=[SourceKind.POLICY])[0].chunk.chunk_id == "d#troca"


def test_empty_store_returns_nothing():
    empty = InMemoryChunkStore()

    assert empty.vector_search([0.1, 0.2], 3) == []
    assert empty.keyword_search("prazo", 3) == []
    assert empty.count() == 0


def test_replace_all_rejects_mismatched_embeddings():
    with pytest.raises(ValueError, match="embeddings"):
        InMemoryChunkStore().replace_all(CHUNKS, [[0.0]])


def test_get_and_count(store):
    assert store.count() == 3
    assert store.get("d#lei") == CHUNKS[2]
    assert store.get("missing") is None


def test_replace_all_swaps_the_content(store):
    store.replace_all([CHUNKS[0]], [[1.0, 0.0]])

    assert store.count() == 1


# --- Postgres store: SQL plumbing checked with a fake connection --------------------------


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _FakeCursor:
    def __init__(self, log):
        self._log = log

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def executemany(self, sql, rows):
        self._log.append(("executemany", sql, rows))


class _FakeTransaction:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class _FakeConnection:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.log: list[tuple] = []

    def execute(self, sql, params=None):
        self.log.append(("execute", sql, params))
        return _FakeResult(self.rows)

    def cursor(self):
        return _FakeCursor(self.log)

    def transaction(self):
        return _FakeTransaction()


def _row(**overrides):
    base = {
        "chunk_id": "d#a", "doc_id": "d", "source": "S", "section": "1. A", "kind": "policy",
        "valid_from": date(2025, 1, 1), "text": "t", "ordinal": 0, "score": 0.5, "n": 4,
    }
    return base | overrides


def test_vector_literal_formats_a_pgvector_text_value():
    assert vector_literal([0.5, -1.0, 0.0]) == "[0.5,-1,0]"


def test_tsquery_joins_unique_stemmable_tokens_with_or():
    assert tsquery_from("Prazo do prazo, troca!") == "prazo | troca"
    assert tsquery_from("de a o") is None


def test_pg_vector_search_passes_everything_as_parameters():
    connection = _FakeConnection([_row()])
    store = PgChunkStore(connection, ChunkStrategy.STRUCTURE)

    hits = store.vector_search([0.1, 0.2], limit=3, kinds=[SourceKind.LAW])

    _, sql, params = connection.log[0]
    assert "%(vec)s" in sql and "%(strategy)s" in sql
    assert params == {"vec": "[0.1,0.2]", "strategy": "structure", "kinds": ["law"], "limit": 3}
    assert hits[0].chunk.kind is SourceKind.POLICY
    assert hits[0].vector_score == 0.5


def test_pg_keyword_search_builds_or_query_and_skips_empty_queries():
    connection = _FakeConnection([_row(score=0.2)])
    store = PgChunkStore(connection, ChunkStrategy.FIXED)

    hits = store.keyword_search("prazo de troca", limit=4)
    nothing = store.keyword_search("de a o", limit=4)

    assert connection.log[0][2]["query"] == "prazo | troca"
    assert connection.log[0][2]["strategy"] == "fixed"
    assert hits[0].keyword_score == 0.2
    assert nothing == []
    assert len(connection.log) == 1


def test_pg_replace_all_deletes_then_inserts_in_one_transaction():
    connection = _FakeConnection()
    store = PgChunkStore(connection, ChunkStrategy.STRUCTURE)

    store.replace_all(CHUNKS[:2], [[0.1], [0.2]])

    assert connection.log[0][0] == "execute" and "DELETE FROM kb_chunks" in connection.log[0][1]
    kind, sql, rows = connection.log[1]
    assert kind == "executemany" and "INSERT INTO kb_chunks" in sql
    assert rows[0]["embedding"] == "[0.1]" and rows[1]["chunk_id"] == "d#frete"
    assert rows[0]["strategy"] == "structure"


def test_pg_replace_all_rejects_mismatched_lengths():
    store = PgChunkStore(_FakeConnection(), ChunkStrategy.STRUCTURE)

    with pytest.raises(ValueError):
        store.replace_all(CHUNKS, [[0.1]])


def test_pg_get_and_count():
    connection = _FakeConnection([_row()])
    store = PgChunkStore(connection, ChunkStrategy.STRUCTURE)

    assert store.get("d#a").chunk_id == "d#a"
    assert store.count() == 4
    assert PgChunkStore(_FakeConnection(), ChunkStrategy.FIXED).get("x") is None
