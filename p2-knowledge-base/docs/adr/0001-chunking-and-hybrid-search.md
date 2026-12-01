# ADR 0001: Chunking strategy and hybrid search

Status: accepted. Update 2026-12-01: the retrieval eval ran (real embeddings, Postgres; AI-drafted
unreviewed labels). Structure chunking beat fixed chunking on recall@5 for all three retrieval
configurations (0.88/0.84/0.92 vs 0.74/0.74/0.82, see the README table), so `structure` stays the
default. Hybrid without rerank was not better than vector alone (0.84 vs 0.88 for structure);
hybrid with rerank was best. Answer-stage quality is not measured yet.

## Context

The corpus has two very different shapes. Statutes are naturally cut into articles (`Art. 49`)
with paragraphs and items that only make sense together. Policies and FAQ entries are short
documents divided by headings. Questions are of two kinds: conceptual ("can the customer
still withdraw?") and literal ("R$ 20,00 coupon", "art. 26"). Conceptual questions favour
semantic vectors; literal ones favour exact words.

We must compare at least two chunking strategies and show the evolution
vector-only, then hybrid, then hybrid with rerank, with numbers.

## Options

Chunking:

1. **Fixed-size window with overlap.** Simple and uniform, but blind to structure: it cuts
   articles in half and glues the end of one to the start of the next.
2. **Structure-aware**: one chunk per article (law) or per heading (policy, FAQ). Chunks line up
   with what a human cites, so the citation can name an article or section.
3. Semantic chunking by embedding similarity. More moving parts and non-deterministic; rejected.

Search:

1. Vector only.
2. Keyword only (Postgres full-text search with the `portuguese` configuration: stemming and
   stopwords).
3. **Hybrid**: run both and merge with reciprocal rank fusion (RRF, k = 60). RRF needs no score
   calibration between cosine similarity and `ts_rank_cd`.
4. Hybrid, then a **cross-encoder reranker** over the fused top 20 candidates.

## Decision

- Implement both chunking strategies behind one function and keep them selectable
  (`--strategy structure|fixed`); store both in the same table, separated by a `strategy` column.
  The default is `structure`, on the expectation that it wins, **which the eval has to confirm**;
  we do not claim it before.
- Every chunk, whichever the strategy, carries the label of the section it starts in, so
  recall@5 is scored by reference section for both. A section that exceeds 1800 characters is
  split on line boundaries and keeps its label.
- The text that is embedded and indexed is `source + section + text`, so a query such as
  "art. 49" matches the label as well as the body. The stored `text` stays pure, because
  citation verification quotes against it.
- Retrieval exposes three named configurations (`vector`, `hybrid`, `hybrid+rerank`) plus
  keyword-only and a `kinds` metadata filter (law / policy / faq).
- Storage sits behind a `ChunkStore` protocol: `PgChunkStore` (pgvector `vector(384)` with an
  HNSW cosine index, a generated `tsvector` column with a GIN index) and `InMemoryChunkStore`
  (cosine plus BM25) so tests and offline runs need no database.
- The Postgres keyword query is the OR of the stemmed question words (`to_tsquery`), not AND:
  natural-language questions would otherwise match almost nothing.

## Consequences

- Fixed chunking is kept as a baseline; if it ties with structure on the real run, the simpler
  pipeline wins and this ADR will be updated.
- The in-memory BM25 and Postgres `ts_rank_cd` are different rankers: the eval must run against
  `--store pg` to say anything about the product. Memory-store numbers are for tests only.
- The reranker adds latency and a ~100M-parameter model to the deployment; whether it earns its
  place is exactly what the evolution table measures.
- Chunk boundaries are a hard limit on recall: if the answer spans two articles, both must be
  retrieved. The `alt_sections` field of the dataset accounts for duplicated knowledge (FAQ
  repeating a policy), not for multi-article answers.
