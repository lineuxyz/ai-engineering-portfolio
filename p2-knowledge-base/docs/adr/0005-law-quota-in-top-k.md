# ADR 0005: At least one law chunk in the final top 5

Status: accepted, preliminary. **Designed by reading the errors of the same 60 questions it is
measured on (tuned on the test set), and those questions are an AI draft that no human has
reviewed.** The gain below is a hypothesis until it is confirmed on a reviewed, held-out set.

## Context

The product rule is: when store policy and law diverge, the answer follows the law and says so.
The answer-stage run of 2026-12-01 (structure chunks, hybrid+rerank, `claude-haiku-5-5`) flagged
only 5 of 10 conflict questions, and 6 of 50 answerable questions got a false abstention.

Diagnosis, from the real data (Postgres, real embeddings and reranker; the rank of the reference
chunk at each stage, for the top 20 candidates):

| Question | Reference | Vector rank | Fused rank | After rerank | What the model got |
| --- | --- | --- | --- | --- | --- |
| q004 | CDC Art. 49 | 6 | 8 | 6 | five policy chunks, no law |
| q008 | CDC Art. 26 | 5 | 6 | 7 | policy and FAQ only |
| q009 | CDC Art. 49 | 5 | 13 | 8 | policy only |
| q010 | CDC Art. 26 | 5 | 4 | 6 | policy and FAQ only |

In all four the law chunk **was among the 20 candidates** and ranked 6 to 8 after reranking. The
policy chunks that beat it are on the same topic and written in the customer's words; the
statute is in legal vocabulary (see `evals/results/errors.md`). The cosine of the reference law
chunk was 0.86 to 0.88, within 0.03 of the policy chunks above it, so no score threshold
separates them. Lowering `top_k` or the gate would not help; the law is simply cut at rank 5.

False abstentions (q002, q017, q020, q023, q030, q033) have a different cause:

- The relevance gate is **not** responsible: all six pass it (best cosine 0.871 to 0.884, gate
  0.85), and the reference chunk was in the top 5 for all six (rank 1 or 2, except q002 at rank 5
  and q023 at rank 1 and 4).
- The abstentions were `no_valid_citation` with zero quotes, not `model_abstained`. Re-running
  them once with the real model (6 calls, US$ 0.003) showed that in four of them (q017, q020,
  q023, q033) the model wrote a correct answer citing the right article **and left `used`
  empty**; the code, correctly, discards an answer it cannot verify. In the other two (q002,
  q030) the model filled `used` this time, so the failure is intermittent.
- So this is output-contract non-compliance by the model, not excess caution and not retrieval.

## Options

1. Raise `top_k`. Costs prompt tokens for every question and does not guarantee the law.
2. Boost law chunks' score before ranking. Needs a weight that depends on the reranker's scale.
3. **Source-kind quota in the final top-k**: after ranking, keep at least `min_law` law chunks in
   the top-k when the candidates contain them, replacing the lowest-ranked non-law chunks.
4. Rewrite the statute in plain language or add query expansion. More moving parts, not tested.

## Decision

Option 3, in `retrieval/quota.py` (`enforce_kind_quota`), enabled by `RetrievalConfig.min_law`
and exposed as the named configuration `hybrid+rerank+law-quota` (`min_law = 1`). The old
configurations have `min_law = 0` and behave exactly as before, so they stay measurable.

- The reranker already scores all 20 candidates; the quota reuses that order, so there is no
  extra model call.
- The quota is a no-op when the top-k already holds a law chunk, so law and policy-only questions
  that already retrieved the statute are unchanged.
- `min_law` is a sweep result, not a principle: retrieval-only runs on the 50 answerable
  questions (structure chunks) gave recall@5 0.920 with 0, and 1.000 with 1, 2 and 3 (policy
  questions 11 of 11 in every case). The smallest value that reached the maximum was chosen, to
  displace as little policy text as possible.
- Not special-cased by question id, and the dataset was not edited.
- Prompt: rule 3 now says that with `abstain=false` the list `used` is never empty and that an
  answer without a quote is discarded. This targets the false abstentions above. It is the only
  prompt change, and the previous wording is the one the older table rows were measured with.

## Measurement

Run `20261201T160820Z`, structure chunks, `claude-haiku-5-5`, 60 calls, US$ 0.029. Compared with
the existing result file `20261201T155527Z-answer-structure-hybrid-rerank.json` (not re-run):

| Measure | hybrid+rerank | + law quota |
| --- | --- | --- |
| recall@5 | 0.920 | 1.000 |
| conflict flagged | 0.500 (5 of 10) | 0.889 (8 of 9 answered; q009 errored) |
| false abstention | 0.120 (6 of 50) | 0.102 (5 of 49) |
| correct abstention | 1.000 | 1.000 |
| citation validity | 1.000 | 0.989 |
| p50 / p95 ms | 2335 / 5995 | 2406 / 6339 |

Reading:

- The retrieval gain is certain for these 60 questions (the law reaches the model in 10 of 10
  conflict questions) and was found by design on them. The conflict-flag gain follows it:
  q002, q004, q008 and q010 are now flagged. q009 produced an unparseable model output (an
  error in the result file, not a miss), so its outcome is unknown.
- **False abstention did not improve in a way that can be called a result.** Five of the six old
  ones are answered (q002, q017, q023, q030, q033), but q007, q018, q037 and q045, which were
  answered before, were abstained now, all with zero quotes, and q020 was abstained again. The
  prompt line did not remove the cause. A difference of one question out of 50 is noise.
- Citation validity fell to 0.989: one of 88 quotes was not verbatim in its chunk and was
  dropped by the check, as designed.
- The answer-stage numbers come from one run of a non-deterministic model; the old row also
  one. The prompt edit and the quota were measured together.

## Consequences

- The top 5 now always contains a statute when the candidates contain one, even for questions the
  law does not govern. For answerable questions this cost nothing here; for unanswerable ones the
  law chunk can reach the model (correct abstention stayed 10 of 10, but with the same 10
  questions it was tuned on).
- `min_law` should be re-chosen on the reviewed set with a held-out part.
- The remaining false abstentions need a code fix, not a prompt line: retry once when the model
  returns `abstain=false` with no `used` (about one call in ten, so about 10% more cost), or
  request `used` as a required, non-empty field in the structured output. Not implemented, not
  measured: the LLM budget for this change allowed one new run.
- The `PRELIMINARY` line stays above the README table and every result file keeps
  `"label_status": "ai_drafted_unreviewed"`.
