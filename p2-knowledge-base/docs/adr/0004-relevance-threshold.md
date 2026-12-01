# ADR 0004: Relevance gate threshold (`VH_KB_MIN_VECTOR_SCORE`)

Status: accepted, preliminary. **Tuned on the same 60 questions it is evaluated on, and those
questions are an AI draft that no human has reviewed.**

## Context

Before any LLM call, `AnswerService` checks the best cosine similarity among the vector
candidates. Below the threshold the service abstains without calling the model (saves cost, and
is a first line of defence against answering from irrelevant text). The original default (0.2)
was a placeholder. Cosine scales depend on the embedding model, so the value has to come from the
real score distribution.

## Measurement

`evals/calibrate_threshold.py` embeds every question with `intfloat/multilingual-e5-small` and
records the best cosine among the top 20 vector hits in Postgres. Raw scores per question are in
`evals/results/threshold-calibration.json`. No LLM is involved.

| Chunking | Answerable: min / median / max | Unanswerable: min / max | AUC |
| --- | --- | --- | --- |
| structure | 0.854 / 0.884 / 0.950 | 0.832 / 0.886 | 0.884 |
| fixed | 0.851 / 0.876 / 0.914 | 0.839 / 0.882 | 0.830 |

(AUC: probability that an answerable question scores above an unanswerable one; 0.5 is chance.)

The distributions overlap. e5 compresses cosines into roughly 0.83 to 0.95, and any
store-related question lands at 0.85 or above against the generic policy chunks, answerable or not.

## Decision

Rule: the largest threshold, rounded down to 0.01, that blocks **no answerable question**. A
wrongly blocked answerable question is a certain failure; an unanswerable question that gets
through can still be refused by the model or by the citation check.

Result: **0.85** for both strategies (lowest answerable scores 0.854 and 0.851). At 0.85:

- structure: 0 of 50 answerable blocked, 3 of 10 unanswerable blocked.
- fixed: 0 of 50 answerable blocked, 4 of 10 unanswerable blocked.

`DEFAULT_MIN_VECTOR_SCORE` is now 0.85.

## Consequences

- The gate is a weak filter for this model: 6 to 7 of the 10 unanswerable questions still reach
  the LLM, so correct abstention depends on the model's own abstention. That rate is **not
  measured yet** (no LLM run).
- The threshold sits 0.001 to 0.004 under the lowest answerable score. It was fitted to those 50
  questions, so on new answerable questions it will probably block some. It is optimistic by
  construction (same data for tuning and evaluation) and should be re-fitted on the human-reviewed
  set, ideally with a held-out part.
- Changing the embedding model invalidates the value; rerun the script.
- If the answer-stage run shows false abstentions caused by the gate
  (`abstain_reason = no_relevant_context` on answerable rows), lower it.
