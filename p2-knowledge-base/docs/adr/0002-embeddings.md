# ADR 0002: Embeddings come from a local model

Status: accepted. Update 2026-12-01: the model was downloaded and run for real. Its output
dimension is 384, matching the migration; `model.safetensors` is about 470 MB. Retrieval
results with it are in the README (preliminary, AI-drafted labels). The reranker default,
`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, is also about 470 MB (below the 1.5 GB limit set
for this run), so it was kept. Observed side effect: cosine scores are compressed (0.83 to 0.95),
see ADR 0004.

## Context

Retrieval needs dense vectors for Portuguese legal and commercial text. The LLM provider used by
this engagement, Anthropic, **does not offer an embeddings endpoint**. Embeddings therefore need
another source, and the choice affects cost, privacy, deployment size and quality.

## Options

1. **A third-party embeddings API** (another vendor). Strong quality, no local weights, but a
   second vendor, a second key, per-token cost on every ingest and every query, and customer
   questions leaving the deployment.
2. **A local multilingual sentence-transformers model.** No per-call cost, no data leaves the
   deployment, deterministic given the weights; costs a model download and CPU/RAM at runtime.
3. Postgres full-text search only. No embeddings at all, but then the "vector" side of the
   required comparison disappears and conceptual questions suffer.

## Decision

Use **option 2** behind an `Embedder` protocol with two implementations:

- `LocalEmbedder`: `sentence-transformers`, default `intfloat/multilingual-e5-small`
  (multilingual, 384 dimensions). Documents and queries are embedded with different prefixes
  (`passage: ` / `query: `) because that model family expects them. The import is lazy and the
  library lives in the optional `[models]` extra, so the base install and the test suite never
  pull torch.
- `HashEmbedder`: deterministic hashed bag-of-words, **for tests and offline smoke runs only**.
  It understands no synonyms; retrieval numbers computed with it say nothing about the product.

The vector dimension (384) is fixed in `migrations/p2_001_kb.sql` and checked when a model is
loaded; a model with another dimension fails at startup with a clear message instead of
corrupting the index. Changing model means changing the migration and re-ingesting.

## Consequences

- Fine-tuning embeddings is out of scope; the model is used as published.
- The model must be downloaded on first use (Docker image size grows; the image installs the
  `[models]` extra). Air-gapped deployments need the weights baked in.
- Quality is unproven until the first real run. If recall@5 is poor, candidates are a larger
  multilingual model (needs a new migration for the dimension) or a hosted API (option 1).
- Retrieval quality figures must always state which embedder produced them.
