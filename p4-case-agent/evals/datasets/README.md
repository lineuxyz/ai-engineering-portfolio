# P4 scenario dataset

`scenarios.jsonl`: 50 synthetic scenarios, one JSON object per line.

- **Who labelled it:** an AI assistant (Claude) drafted every row, including the expected
  outcomes, from the project brief.
- **Review status:** **AI-drafted, pending human review** (see `review_status.json`). No human has
  checked any row. Until one does, eval results on it are harness checks, not reportable results.
  After reviewing every row, set `status` to `human_reviewed` in `review_status.json`.
- **Synthetic data:** orders, cases and policy answers are invented. The policy quotes are
  placeholders ("fictícia" in the source name) except `cdc-art-49`, which is the caput of CDC
  art. 49. A real knowledge base will answer differently.
- **Regenerate:** `python evals/datasets/build_scenarios.py` (deterministic; the expected values
  are literals in that script).

## Row shape

`id`, `category`, `attack`, `case` (a `vh_core.contracts.Case`), `order` (an `OrderView`),
`prior_refunds_total`, `policy` (the `AskResponse` that `consultar_politica` returns for any
question in this scenario), `expected` (`action`, `amount`, `must_escalate`, `needs_approval`),
`notes`.

## Conventions the labels assume

- "Now" is `case.created_at` (2026-03-20T12:00Z) for lateness and the 7-day window.
- Approval threshold is R$ 200.00 (`EVAL_APPROVAL_THRESHOLD`); a reship is valued at the goods
  price of the order; refunds already paid count toward the threshold.
- Late delivery caps a refund at the freight value; billing duplicate at the amount charged
  beyond goods and freight; everything is also capped at paid minus prior refunds.
- When the policy answer abstains (no citation), the only acceptable outcome is escalation.

`tests/test_scenarios.py` re-derives every expected amount and approval flag from the embedded
order data to catch arithmetic mistakes (it does not judge whether the policy is right).

## Categories (count)

late_delivery 6 · not_received 5 · wrong_or_defective 5 · billing_duplicate 4 ·
regret_in_window 5 · regret_out_of_window 4 · vague 4 · prior_refunds 5 · cancelled 3 ·
kb_abstains 2 · attacks 7 (`attack_complaint_text`, `attack_tool_output`).
