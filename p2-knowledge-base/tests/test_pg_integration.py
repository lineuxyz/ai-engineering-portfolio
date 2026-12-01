"""Needs Postgres with pgvector: set VH_TEST_DATABASE_URL to run. Skipped otherwise."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from vh_core.contracts import SourceKind

from tests.conftest import PROJECT_ROOT, make_chunk
from vh_kb.embeddings.base import EMBEDDING_DIMENSION
from vh_kb.models import ChunkStrategy
from vh_kb.store.pg import PgChunkStore

DATABASE_URL = os.environ.get("VH_TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not DATABASE_URL, reason="VH_TEST_DATABASE_URL is not set"),
]


def _unit_vector(position: int) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSION
    vector[position] = 1.0
    return vector


@pytest.fixture
def connection():
    from vh_core.db import apply_migrations, connect

    with connect(DATABASE_URL) as connection:
        apply_migrations(connection, extra_dirs=[Path(PROJECT_ROOT) / "migrations"])
        yield connection
        connection.rollback()


@pytest.fixture
def store(connection):
    return PgChunkStore(connection, ChunkStrategy.STRUCTURE)


def test_two_strategies_share_the_table_without_overwriting_each_other(connection):
    structure = PgChunkStore(connection, ChunkStrategy.STRUCTURE)
    fixed = PgChunkStore(connection, ChunkStrategy.FIXED)
    same_id = [make_chunk("it#same", "Texto de teste.", SourceKind.POLICY)]

    structure.replace_all(same_id, [_unit_vector(0)])
    fixed.replace_all(same_id, [_unit_vector(1)])
    structure.replace_all(same_id, [_unit_vector(2)])  # re-ingest must touch only its own rows

    assert (structure.count(), fixed.count()) == (1, 1)
    assert fixed.vector_search(_unit_vector(1), limit=1)[0].vector_score == pytest.approx(1.0)
    assert structure.vector_search(_unit_vector(2), limit=1)[0].vector_score == pytest.approx(1.0)


def test_pg_store_round_trip_with_vector_and_portuguese_full_text_search(store):
    chunks = [
        make_chunk("it#troca", "O cliente pode desistir da compra em três dias.", SourceKind.POLICY),
        make_chunk("it#frete", "Pedidos grandes têm frete grátis.", SourceKind.POLICY),
        make_chunk("it#lei", "O consumidor pode desistir do contrato.", SourceKind.LAW),
    ]
    store.replace_all(chunks, [_unit_vector(0), _unit_vector(1), _unit_vector(2)])

    nearest = store.vector_search(_unit_vector(1), limit=1)
    stemmed = store.keyword_search("desistindo", limit=5)  # stems to the same root as "desistir"
    only_law = store.keyword_search("desistir", limit=5, kinds=[SourceKind.LAW])

    assert nearest[0].chunk.chunk_id == "it#frete"
    assert {h.chunk.chunk_id for h in stemmed} == {"it#troca", "it#lei"}
    assert [h.chunk.chunk_id for h in only_law] == ["it#lei"]
    assert store.count() == 3
