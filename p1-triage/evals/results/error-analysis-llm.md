# Error analysis: the two LLM systems

**PRELIMINARY: measured on AI-drafted labels that no human has reviewed.**
Run of 2026-12-01 on the 200 real complaints in `gold.jsonl`
(`zero-shot-small.json`, `few-shot-large.json`). Written by the assistant that
drafted the labels: a first pass, not an independent review. The labels come
from a model of the same family as the systems scored here, which biases this
comparison in their favour.

## Result

| System | Model | Macro F1 | Urgency | Desired outcome | Product | Cost per 1,000 | Latency p95 | Human review |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Keyword baseline | none | 0.569 | 63.5% | 82.0% | 66.5% | 0 | under 1 ms | 0% |
| Zero-shot, small | `claude-haiku-5-5` | 0.679 | 84.0% | 89.0% | 96.0% | US$ 0.26 | 3.7 s | 2.0% |
| Few-shot, large | `claude-opus-5-5` | 0.711 | 90.0% | 92.5% | 96.5% | US$ 12.53 | 4.2 s | 0% |

The small model takes macro F1 from 0.569 to 0.679 for about a quarter of a
dollar per thousand complaints. The large model adds 0.03 for **48 times the
cost**. On reason alone that is hard to justify; the large model's clearer
gain is on urgency (90.0% against 84.0%).

## Most remaining errors are the labelling convention, not the model

| Gold | Predicted | Small | Large | What is happening |
| --- | --- | --- | --- | --- |
| `billing` | `not_received` | 8 | 11 | "The order was cancelled, I want my money back." The draft labels call this billing (only the money is pending). The models call it not received. |
| `not_received` | `wrong_or_defective` | 5 | 10 | "Bought two, got one." The draft labels a missing unit as not received; the models see an order that arrived wrong. |
| `not_received` | `late_delivery` | 11 | 1 | "Past the deadline and still waiting." The small model follows the deadline; the few-shot examples fix this for the large one. |
| `late_delivery` | `other` or `not_received` | 4 | 9 | Short remarks such as "demorando muito": late, or still not here? The text does not say. |

`billing` is the weakest class for both models (F1 0.414 and 0.444), **below
the keyword baseline's 0.533**. That is not the models failing to understand
the text. It is the label rule "cancelled or returned, money pending, is
billing", which the prompts do not state and the keyword list happens to
approximate through words like "estorno".

So the headline numbers measure agreement with one annotator's conventions as
much as they measure triage quality. Two things would move them more than a
bigger model:

1. Decide the conventions (billing against not received; missing unit against
   defect; what to do with two reasons in one complaint) during the label
   review, and
2. write the chosen conventions into the prompt.

## A bug the run found

In the first run the small model returned truncated JSON five times and the
pipeline recorded five failures, instead of retrying and then routing to human
review as designed. The SDK raises its own validation error for a truncated
structured answer, and the shared LLM layer did not translate it. That is
fixed in `vh_core` (with a test), the small model was re-run, and the first
run is kept as `zero-shot-small_run1_before_parse_fix.json`. After the fix: no
failures, and 4 of 200 complaints (2.0%) go to human review.

The truncation itself has a cause worth fixing next: the output limit is 600
tokens, and the small model sometimes spends it before finishing the JSON.

## Caveats

One run per system. The differences between the two models on reason (0.679
against 0.711) are within what label noise on 200 rows could produce. The cost
and latency figures are measured and do not depend on the labels.

## Update after the improvements (2026-12-01, later the same day)

Two changes were made to the small-model system and it was re-run: the labelling
conventions were written into the prompt as three tie-break rules, and the output limit
went from 600 to 1,500 tokens.

| Small model | Macro F1 | late | not received | wrong/defective | billing | other | Human review | Cost per 1,000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Original prompt, run 2 | 0.679 | 0.738 | 0.812 | 0.887 | 0.414 | 0.545 | 2.0% | US$ 0.26 |
| Original prompt, run 3 (repeat) | 0.676 | 0.738 | 0.795 | 0.895 | 0.429 | 0.522 | 2.0% | US$ 0.27 |
| Revised prompt | 0.809 | 0.821 | 0.921 | 0.963 | 0.737 | 0.600 | 0% | US$ 0.29 |

- **The gain is real in size and suspect in meaning.** The tie-break rules were written
  after reading the errors on these same 200 complaints, by the same assistant that drafted
  the labels. The prompt now states the labeller's conventions, so agreement went up. That
  is tuning on the test set. It shows the earlier errors were convention mismatches; it does
  not show the system would score 0.81 on new complaints.
- The two runs of the original prompt differ by 0.003 in macro F1. That is one pair of
  runs, but it suggests the 0.13 jump is not run-to-run noise.
- The repeat run exists by accident: the prompt edit had not been saved when the eval was
  launched, so the "new" run used the old prompt. It was relabelled and kept
  (`zero-shot-small_run3_repeat_old_prompt.json`).
- With 1,500 output tokens no answer was truncated and nothing went to human review.
- The large model was **not** re-run with the revised prompt (about US$ 2.50). Its 0.711 uses
  the original prompt, so the README table compares different prompts and must not be read
  as "the small model beats the large one".
