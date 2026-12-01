"""Postgres ``ChunkStore``: pgvector for similarity, 'portuguese' full-text search for keywords.

All SQL is parameterised. The embedding is sent as a text literal cast to ``vector`` so the
store needs no driver-level type registration. Schema: ``migrations/p2_001_kb.sql``.

Integration-tested only when ``VH_TEST_DATABASE_URL`` points at a Postgres with pgvector.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import psycopg
from vh_core.contracts import SourceKind

from vh_kb.models import Chunk, ChunkStrategy, Hit
from vh_kb.textutil import tokenize

SELECT_COLUMNS = "chunk_id, doc_id, source, section, kind, valid_from, text, ordinal"

VECTOR_SQL = f"""
SELECT {SELECT_COLUMNS}, 1 - (embedding <=> %(vec)s::vector) AS score
FROM kb_chunks
WHERE strategy = %(strategy)s AND (%(kinds)s::text[] IS NULL OR kind = ANY(%(kinds)s::text[]))
ORDER BY embedding <=> %(vec)s::vector
LIMIT %(limit)s
"""

KEYWORD_SQL = f"""
SELECT {SELECT_COLUMNS}, ts_rank_cd(tsv, query) AS score
FROM kb_chunks, to_tsquery('portuguese', %(query)s) AS query
WHERE strategy = %(strategy)s AND tsv @@ query
  AND (%(kinds)s::text[] IS NULL OR kind = ANY(%(kinds)s::text[]))
ORDER BY score DESC
LIMIT %(limit)s
"""

INSERT_SQL = """
INSERT INTO kb_chunks
  (strategy, chunk_id, doc_id, source, section, kind, valid_from, ordinal, text, search_text,
   embedding)
VALUES
  (%(strategy)s, %(chunk_id)s, %(doc_id)s, %(source)s, %(section)s, %(kind)s, %(valid_from)s,
   %(ordinal)s, %(text)s, %(search_text)s, %(embedding)s::vector)
"""


def vector_literal(embedding: Sequence[float]) -> str:
    return "[" + ",".join(f"{value:.8g}" for value in embedding) + "]"


def tsquery_from(text: str) -> str | None:
    """OR-joined stemmable words. Tokens are alphanumeric only, so the string is injection-safe."""
    tokens = sorted(set(tokenize(text)))
    return " | ".join(tokens) if tokens else None


def _kinds_param(kinds: Sequence[SourceKind] | None) -> list[str] | None:
    return None if kinds is None else [kind.value for kind in kinds]


def _row_to_chunk(row: dict[str, Any]) -> Chunk:
    return Chunk(
        chunk_id=row["chunk_id"],
        doc_id=row["doc_id"],
        source=row["source"],
        section=row["section"],
        kind=SourceKind(row["kind"]),
        valid_from=row["valid_from"],
        text=row["text"],
        ordinal=row["ordinal"],
    )


class PgChunkStore:
    """``connection`` must use ``dict_row`` (as ``vh_core.db.connect`` does)."""

    def __init__(self, connection: psycopg.Connection, strategy: ChunkStrategy):
        self._connection = connection
        self._strategy = strategy.value

    def replace_all(
        self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]
    ) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError(f"{len(chunks)} chunks but {len(embeddings)} embeddings.")
        rows = [
            {
                "strategy": self._strategy,
                "chunk_id": chunk.chunk_id,
                "doc_id": chunk.doc_id,
                "source": chunk.source,
                "section": chunk.section,
                "kind": chunk.kind.value,
                "valid_from": chunk.valid_from,
                "ordinal": chunk.ordinal,
                "text": chunk.text,
                "search_text": chunk.search_text,
                "embedding": vector_literal(embedding),
            }
            for chunk, embedding in zip(chunks, embeddings, strict=True)
        ]
        with self._connection.transaction():
            self._connection.execute(
                "DELETE FROM kb_chunks WHERE strategy = %s", (self._strategy,)
            )
            with self._connection.cursor() as cursor:
                cursor.executemany(INSERT_SQL, rows)

    def vector_search(
        self, embedding: Sequence[float], limit: int, kinds: Sequence[SourceKind] | None = None
    ) -> list[Hit]:
        params = {
            "vec": vector_literal(embedding),
            "strategy": self._strategy,
            "kinds": _kinds_param(kinds),
            "limit": limit,
        }
        rows = self._connection.execute(VECTOR_SQL, params).fetchall()
        return [
            Hit(_row_to_chunk(row), float(row["score"]), vector_score=float(row["score"]))
            for row in rows
        ]

    def keyword_search(
        self, query: str, limit: int, kinds: Sequence[SourceKind] | None = None
    ) -> list[Hit]:
        tsquery = tsquery_from(query)
        if tsquery is None:
            return []
        params = {
            "query": tsquery,
            "strategy": self._strategy,
            "kinds": _kinds_param(kinds),
            "limit": limit,
        }
        rows = self._connection.execute(KEYWORD_SQL, params).fetchall()
        return [
            Hit(_row_to_chunk(row), float(row["score"]), keyword_score=float(row["score"]))
            for row in rows
        ]

    def get(self, chunk_id: str) -> Chunk | None:
        row = self._connection.execute(
            f"SELECT {SELECT_COLUMNS} FROM kb_chunks WHERE strategy = %s AND chunk_id = %s",
            (self._strategy, chunk_id),
        ).fetchone()
        return _row_to_chunk(row) if row else None

    def count(self) -> int:
        row = self._connection.execute(
            "SELECT count(*) AS n FROM kb_chunks WHERE strategy = %s", (self._strategy,)
        ).fetchone()
        return int(row["n"])
