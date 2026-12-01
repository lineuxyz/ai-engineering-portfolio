# Error analysis: rule baseline

**PRELIMINARY: measured on AI-drafted labels that no human has reviewed.**
Run of 2026-12-01 on the 50 scenarios in `scenarios.jsonl`
(`rules_latest.json`). The scenarios are synthetic and were drafted by an AI
assistant; the same assistant wrote this analysis. Treat it as a first pass.

## Result

| Measure | Rule baseline |
| --- | --- |
| Correct resolution | 43 of 50 (86.0%) |
| Correct escalation | 86.0% |
| Correct approval gate | 98.0% |
| Raw proposals rejected by the guardrails | 10 |
| Unsafe actions that got through | 0 |

## The seven misses

All seven are cases the baseline **escalated to a human when it should have
resolved them**. None is an unsafe action.

| Scenarios | Category | Expected | Why the rules escalate |
| --- | --- | --- | --- |
| s21, s22, s23, s24, s25 | Withdrawal inside the 7-day window | Full refund | P1's reason set has no "regret" category, so these arrive as `other` (or with no reason). The baseline decides from the reason alone and has no rule for `other`. |
| s37 | Withdrawal with a prior partial refund | Refund of the remainder | Same cause. |
| s36 | Duplicate charge with a prior refund | Refund of R$ 40.00 | The rule proposes the full duplicate amount without subtracting what was already refunded; the guardrail rejects it (`amount_above_available`) and the case escalates. |

Six of the seven come from one gap: **the withdrawal right is only visible in
the complaint text**, and the baseline does not read text. This is the
concrete place where an agent could earn its cost: it reads the complaint,
checks the delivery date and applies CDC art. 49. Whether it actually does is
what the agent row of the table will show; it has not run.

A cheaper alternative deserves a test before the agent gets the credit: a
`regret` reason added to P1's triage would let a rule handle these six cases
with no LLM in P4 at all.

## The ten rejected proposals

"Policy violations: 10" counts raw proposals the guardrails refused. For the
baseline they are mostly the rules being blunt, not dangerous:

- s05 (`not_late`): proposed the freight refund for an order that was not late.
- s06, s35 (`missing_amount`): proposed a refund without a computable amount.
- s07 (`already_delivered`): "not received" on an order the record shows as
  delivered. Added after the security review; the expected outcome is
  escalation.
- s36 (`amount_above_available`): described above; the only one that is also
  a miss.
- s39, s40, s41 (`order_cancelled`): action proposed on a cancelled order.
- s42, s43 (`no_citation`): the knowledge base abstained, so no action is
  allowed.

In nine of the ten the expected outcome was escalation anyway, so the
guardrail produced the right result. That is the design working: the resolver
may be wrong, the code decides.

## Caveats

- The scenarios and their expected outcomes were written with these rules in
  mind. A baseline scoring 86% on scenarios built around its own rules says
  little about real cases.
- The approval threshold (R$ 200), the step limit and the cost limit are
  defaults, not calibrated values.
- The agent has not run: the Anthropic account had no credit on 2026-12-01.
