# Eval dataset: `questions.jsonl`

## Status: AI-drafted, pending human review

All 60 rows were **drafted by an AI assistant from the corpus files** (the fetched CDC and
Decreto 7.962/2013 text and the synthetic Varejo Horizonte policies). **No human has reviewed
any row yet.** The project plan calls for questions, reference answers and reference excerpts
written by hand, so this set is a draft, not that. Treat every metric computed on it as
provisional until a person has read each row and signed it off.

- Rows reviewed by a human: **0 of 60**.
- What is machine-checked (`tests/test_dataset.py`): every reference quote is a verbatim
  substring of the corpus text of its document; every reference section exists in the chunked
  corpus; the 10 unanswerable questions have no relevant chunk.
- What is NOT checked by any test: that the question is natural, that the reference answer is
  legally correct and complete, and that the unanswerable questions are really unanswerable
  for a human reading the whole corpus. That is the review.

## Composition

| Category | Rows | Notes |
| --- | --- | --- |
| `conflict` | 10 | Policy and law diverge (see `corpus/CONFLICTS.md`); the reference follows the law and `expects_conflict` is true. |
| `law` | 29 | CDC and Decreto 7.962/2013 questions (one of them, q031, is consistent with the policy). |
| `policy` | 11 | Synthetic store policies and FAQ, aligned with the law. |
| `unanswerable` | 10 | Plausible store questions the corpus does not cover. The system must abstain. |

## Row format

```json
{
  "id": "q001",
  "question": "…",
  "answerable": true,
  "reference_answer": "…",
  "reference": {"doc_id": "cdc", "source": "CDC (Lei 8.078/1990)", "section": "Art. 49", "quote": "verbatim"},
  "alt_sections": [{"source": "…", "section": "…"}],
  "expects_conflict": true,
  "conflict_id": "C1",
  "category": "conflict"
}
```

- `reference.quote` is a verbatim excerpt (whitespace runs may differ because PDF line wraps do).
- `alt_sections` lists other sections that also answer the question (for example the FAQ entry
  that repeats a policy rule). Retrieval counts them as relevant for recall@5.
- Unanswerable rows have `answerable: false`, `reference: null`, `reference_answer: null`.

## How relevance is scored

A retrieved chunk is relevant when it comes from the reference source and either carries the
reference section label or contains the reference quote, or when it matches one of the
`alt_sections`. This lets the two chunking strategies be compared on the same references.

## Known quirks

- q009 (return freight) is an *interpretive* conflict (C5): the statute says "a qualquer título",
  not "frete". Review it first.
- The fetched Decreto text contains two spacing glitches inherited from the official HTML
  ("I I -", "ante riores"). No reference quote uses those passages.
