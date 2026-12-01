# 0004. Approval threshold

Status: accepted (value is a placeholder)

## Context

Some actions are cheap to get wrong, others are not. A human must approve the expensive ones, and
nothing may execute before that approval.

## Options

1. Approve everything (no automation gain).
2. Approve nothing (no human control over money).
3. **Approve above a value in BRL, from configuration** (chosen).

## Decision

- `VH_AGENT_APPROVAL_THRESHOLD_BRL` (default `200.00`). Value at stake is the amount of a refund
  or coupon; for a reship it is the goods value of the order. **Above** the threshold (strictly)
  the run ends `awaiting_approval`, an `approvals` row is created `pending`, and nothing is
  executed. Equal to the threshold executes.
- Approve and reject need the operator credential; the decision is one conditional UPDATE, so
  two operators cannot both decide, and a second attempt gets 409.
- Approving re-runs the guardrails on fresh data before the write; if a rule now fails, the run
  is `failed` (`execution_blocked`) and nothing is written.
- Splitting a refund into pieces to stay under the limit does not work: for refunds and coupons
  the value compared with the threshold includes refunds already paid on the same order, and the
  cap is paid minus prior refunds (scenario s50 exercises the idea; `guardrails.approval_exposure`).
- The eval pins the threshold (`EVAL_APPROVAL_THRESHOLD = 200.00`) so labels do not depend on the
  environment.

## Consequences

- `200.00` is a **placeholder, not a calibrated value**: pick it with the client from the value
  distribution of real cases and their risk appetite, then update the dataset labels.
- A low threshold increases human load; a high one increases exposure. Both are visible in the
  panel (approval volume) and in `agent_runs`.
