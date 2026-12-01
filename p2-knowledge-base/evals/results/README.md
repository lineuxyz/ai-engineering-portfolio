# Eval results

Raw JSON per run (one file per system and stage, plus a `*-summary.json`). Every file carries
`"label_status": "ai_drafted_unreviewed"`: the 60 questions were drafted by an AI and no human
has reviewed them, so every number here is PRELIMINARY.

- `20261201T143852Z-*`: retrieval stage, real embeddings (`intfloat/multilingual-e5-small`),
  reranker (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`), Postgres/pgvector. Source of the
  README table.
- `threshold-calibration.json`: score distribution and chosen relevance threshold (ADR 0004).
- `errors.md`: retrieval failures with a verified cause each.

- `20261201T155527Z-*`: answer stage (`claude-haiku-5-5`) for all six systems.
- `20261201T160820Z-*`: retrieval + answer stage for structure / `hybrid+rerank+law-quota` only
  (ADR 0005). Tuned on the same 60 questions it is measured on.

- `20261201T163202Z-*`: same system as the previous line, answer stage re-run after the in-code
  retry for answers without a quote (`retried` / `llm_calls` per answer in `meta`). Tuned on the
  same 60 questions.

Runs prefixed `smoke-`
(hash embeddings, in-memory store) only prove the harness works and are never published.
