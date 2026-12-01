-- P2 knowledge base: chunk storage with vector and full-text search.
-- Applied after the core migrations by vh_core.db.apply_migrations(extra_dirs=[migrations/]).
-- Both chunking strategies live in the same table, separated by `strategy`, so the eval can
-- compare them on one database.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS kb_chunks (
    strategy    TEXT    NOT NULL CHECK (strategy IN ('structure', 'fixed')),
    chunk_id    TEXT    NOT NULL,
    doc_id      TEXT    NOT NULL,
    source      TEXT    NOT NULL,
    section     TEXT    NOT NULL,
    kind        TEXT    NOT NULL CHECK (kind IN ('law', 'policy', 'faq')),
    valid_from  DATE    NOT NULL,
    ordinal     INTEGER NOT NULL,
    text        TEXT    NOT NULL,
    search_text TEXT    NOT NULL,
    -- 384 dimensions: multilingual-e5-small (see docs/adr/0002-embeddings.md).
    embedding   vector(384) NOT NULL,
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('portuguese', search_text)) STORED,
    PRIMARY KEY (strategy, chunk_id)
);

CREATE INDEX IF NOT EXISTS kb_chunks_tsv_idx ON kb_chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS kb_chunks_embedding_idx
    ON kb_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS kb_chunks_kind_idx ON kb_chunks (strategy, kind);
