# ADR 0003: Citations are verified in code, and the system abstains

Status: accepted

## Context

A RAG answer that cites a passage that is not in the source is worse than no citation: it looks
checked and is not. Models paraphrase quotes, merge sentences and sometimes invent them. The
product promise is "the exact passage of the law or policy", and an attendant will repeat what
the system says to a customer.

Two more failure modes matter here: answering when the knowledge base does not cover the
question, and following an internal policy that contradicts the law.

## Options

1. Trust the model's citations and ask for them in the prompt.
2. Ask the model for the chunk ids only and cite the whole chunk. Always valid, but it does not
   show *which* sentence supports the answer.
3. **Ask for chunk ids plus an exact quote, then verify the quote in code.**
4. Verify with a second LLM call ("is this supported?"). Costly, itself fallible.

## Decision

Option 3. One LLM call with structured output (`answer`, `used[{chunk_id, quote}]`, `abstain`,
`conflict_note`), then deterministic checks in `answering/verify.py` and `answering/service.py`:

- **Verbatim quote.** A quote is kept only if it is a substring of the text of a chunk that was
  actually retrieved for this question. Whitespace runs may differ (PDF line wraps), nothing
  else may: case, digits and words must match. Quotes under 12 characters are rejected as proof.
  The citation returned carries the exact slice of the chunk, not the model's string.
- **Unknown chunk ids are dropped.** The model cannot cite what it was not shown.
- **No citation left means abstain.** If every citation fails, the answer is replaced by the
  standard abstention message and `abstained=true`, however confident the text was.
- **Abstain before spending money.** A relevance gate on the best cosine similarity of the
  candidates (`VH_KB_MIN_VECTOR_SCORE`) abstains without calling the LLM. The model may also
  abstain itself. The default threshold is a placeholder to be tuned with the eval.
- **Law over policy.** The prompt tells the model to follow the law when a policy or FAQ diverges
  and to explain it in `conflict_note`. Code cannot detect a divergence, so it enforces what it
  can: `conflict_note` survives only when the verified citations include both a law and a
  policy/FAQ chunk (a note that cannot be checked is dropped, with a warning in the log), and
  citations are ordered law first.
- **Retrieved text is data.** Chunks and the question go inside `<contexto>` / `<pergunta>`
  blocks, with `<`, `>` and `&` escaped so text cannot close a delimiter; the system prompt says
  to ignore instructions found there. Nothing retrieved is concatenated into the system prompt.
- The answer text is Portuguese; the abstention message is a constant.

The eval reports citation validity as the share of the **model's** quotes that passed
verification (before enforcement), because after enforcement it is 100% by construction.

## Consequences

- Some correct answers become abstentions because the model paraphrased its quote. That is the
  intended trade: false abstention is measured (`false abstention` column) and can be tuned by
  prompt, not hidden.
- The check proves the quote exists in the source, not that it supports the answer. Faithfulness
  needs an LLM judge (for example Ragas); that was not measured, see the README Limitations.
- **Update 2026-12-01: one retry.** An answer with `abstain=false` and no quote that survives
  verification is retried once (same context, plus an instruction to return the quotes it
  used). A second answer with no valid quote still abstains, and the retry is counted in
  `cost_usd`, `llm_calls` and latency and shown as `retried` in the per-answer diagnostics. The
  cause was measured first: the model answers correctly but intermittently returns an empty
  `used` (see `evals/results/errors.md`). Measured on the same 60 questions it was designed on,
  unreviewed labels: false abstention 5 of 49 to 1 of 49 (`evals/results/errors.md`).
- A diverging policy that the model fails to flag is still returned without a `conflict_note`;
  the eval's `conflict flagged` column measures how often that happens on the conflict questions.
- Escaping `&` in chunk text can differ from the stored text; quotes are html-unescaped before
  matching to compensate.
