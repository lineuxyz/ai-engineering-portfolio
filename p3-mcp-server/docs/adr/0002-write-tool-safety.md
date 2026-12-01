# ADR 0002 — `abrir_reembolso`: confirmation, idempotency and rules enforced in code

Status: accepted

## Context

`abrir_reembolso` is the only tool with side effects, and its inputs come from a language model
that may have read hostile customer text. "The model will behave" is not a control.

## Options

1. Trust the system prompt / client confirmation UI.
2. Server-side controls only where the client cooperates (confirmation flag).
3. **Layered, server-side controls that hold even if the model is fully compromised** (chosen).

## Decision

1. **Separate scope** `refunds:write` (ADR 0001).
2. **Two-step call.** `confirmar` is required (no default). `false` returns a preview and writes
   nothing; `true` records the request. A string `"true"` is rejected: the field is a strict boolean.
3. **Business rules in code, evaluated before any write:** the order must exist; the amount must
   be > 0, at most 2 decimals and below a named absolute ceiling; amount ≤ total paid; prior
   refunds + amount ≤ total paid (rejected refunds do not count); an optional `case_id` must
   exist and belong to the same order. In Postgres the cumulative check runs in one transaction
   holding a row lock on the order, so two concurrent requests cannot both pass.
4. **Idempotency.** The same `idempotency_key` returns the stored refund (`reaproveitado: true`)
   and creates nothing; the same key with different order/amount/case is rejected. The replay
   lookup runs *before* the limit check, otherwise a legitimate retry would fail its own limit.
5. **A refund is a request.** Status starts at `pending_approval`; a human approves it later (P4's panel).
6. **Every attempt is audited**, including denied and invalid ones.

## Consequences

- Worst case of a fully obeyed injection with a write-capable token: a `pending_approval` row
  within what the customer paid, visible in the audit log and rejectable by a human.
- The preview is advisory: nothing ties a later `confirmar=true` to a prior preview. The human
  gate is the approval step, not the preview.
- Idempotency keys are global (unique column), not per actor.
- If the audit sink is down, the call still completes and the failure is logged server-side
  (availability over fail-closed); the refund row itself still records `requested_by` and time.
