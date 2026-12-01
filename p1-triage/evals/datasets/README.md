# Eval datasets

## `gold.jsonl` is an unreviewed AI draft

The plan calls for **200 complaints labelled by hand** (reason, urgency, desired outcome,
product). The 200 complaints are sampled from the real Olist data, but their labels are an
AI draft that nobody has reviewed yet (see "Labelling status" below). A set labelled only
by a model makes the eval circular, so until a person has reviewed every row the README
results table says `not run yet`, and nothing in this repo reports a quality number.

## How it was produced (and how to redo it from scratch)

```bash
# 1. Start Postgres, download the Olist CSVs into <workspace>/data/olist, then load them.
#    vh_core has no CLI for this, so use its functions directly (from the workspace root):
python - <<'PY'
from pathlib import Path
from vh_core.db import apply_migrations, connect
from vh_core.olist import load_olist

with connect() as connection:
    apply_migrations(connection)
    print(load_olist(connection, Path("data/olist")))
PY

# 2. Draw 200 score-1/2 reviews with a comment, stratified, with EMPTY label fields
python evals/sample_for_labelling.py --n 200 --seed 42 --out evals/datasets/gold.jsonl

# 3. Label them yourself, one by one (saves after every row, safe to stop and resume)
python evals/label.py --file evals/datasets/gold.jsonl

# 4. Run the three systems and rewrite the README table
python evals/run_eval.py
```

The sampler refuses to overwrite an existing `gold.jsonl` (use `--force` only if you mean
it). `run_eval.py` refuses to run while any row still has empty labels.

## Row format

One JSON object per line:

| field | values |
| --- | --- |
| `id` | `<review_id>:<order_id>` |
| `text` | the review comment, as written by the customer |
| `reason` | `late_delivery`, `not_received`, `wrong_or_defective`, `billing`, `other` |
| `urgency` | `high` (health/safety, legal threat, fraud, repeated contact without answer, time-critical), `medium` (a concrete problem to resolve), `low` (mild or nothing actionable) |
| `desired_outcome` | `refund`, `exchange`, `information`, `unknown` |
| `product` | what the customer calls the product, or `null` if none is named |

Unlabelled rows have `""` in `reason`, `urgency`, `desired_outcome` and `product`. A
labelled row with no product has `null`. The sampler also adds `review_id`, `order_id` and
`review_score` for traceability; the harness ignores them.

The strata used to draw the sample are the keyword baseline's reason guesses (so rare
reasons are represented). The guess is not written to the file, to avoid anchoring the
person labelling.

## Labelling status

| item | status |
| --- | --- |
| Rows sampled | 200, from the real Olist data (seed 42), on 2026-12-01 |
| Rows labelled | 200 of 200, **as an AI draft** (Claude, 2026-12-01; source in `prelabels_ai_draft.tsv`) |
| Rows reviewed by a human | **0 of 200** |
| Reportable | **no**, until every row is reviewed |

**This file is a draft, not a hand-labelled set.** The labels were written by a
model from the same family as the systems being evaluated, which biases the
comparison in their favour, and a reviewer tends to agree with a label that is
already filled in. Both effects must be stated wherever a number from this set
is published. Every row carries `label_source` (`ai_draft`, then
`ai_draft_human_reviewed` or `human_corrected`), `reviewed` and, while
unreviewed, `"reportable": false`, which makes `run_eval.py` print scores
without writing results or touching the README.

Review the drafts, one complaint at a time (Enter accepts, `e` edits, `q` stops;
progress is saved after every row):

```bash
python evals/label.py --review
```

### Conventions used in the draft

Rows where the draft hesitated carry a `label_note` (63 of 200). The rules it
followed, so the review can agree or overrule them consistently:

- **`not_received` vs `late_delivery`.** "I still have not received it" is
  `not_received`, even when the deadline is mentioned. A complaint only about
  slowness, or about something that arrived late, is `late_delivery`.
- **Missing unit vs missing part.** A whole unit or item of the order missing
  ("bought two, got one") is `not_received`. A part or accessory missing from a
  product that did arrive is `wrong_or_defective`.
- **`billing`.** Used when the order was already cancelled or returned and the
  only thing pending is the money, or for a charge dispute. "Not received, I
  want my money back" stays `not_received` with `desired_outcome=refund`.
- **`urgency=high`.** Legal threat, safety, an explicit counterfeit claim,
  repeated contact without an answer, or a stated urgent need. `low` is a mild
  remark with nothing to act on.
- **`desired_outcome`.** Only what the customer asks for: money back is
  `refund`, a replacement or the correct item is `exchange`, a status or an
  explanation is `information`. Most complaints ask for nothing explicit, hence
  `unknown` in 146 rows.
- **`product`.** The words the customer used, or null.

Known oddities: row 84 has no readable text; row 5's product is written in the
singular while the text uses the plural.

Update this table when the set is created. If any row is ever drafted with AI help, mark
the file as a draft here until a human has reviewed every row (see
[CONVENTIONS](../../../docs/CONVENTIONS.md)).

## `smoke.jsonl` (harness test only, NOT reportable)

Nine rows built from the **synthetic** fixtures in `vh_core`, labelled by the author of the
harness only to prove that `run_eval.py` works end to end. Every row carries
`"reportable": false`; `run_eval.py` then prints the scores but writes nothing to
`evals/results/` or the README. Numbers computed on it must never be quoted.
