# P4 discovery brief: case-resolution agent

## Problem

Varejo Horizonte's support team cannot keep up with complaints. Many are simple and rule-bound
(freight refund after a late delivery, withdrawal within 7 days under CDC art. 49, an order that
never arrived), yet they take the same attendant time as the hard cases. P1 sorts incoming
complaints into queues; nobody resolves the simple ones without a person.

## User

- **Support attendant**: receives only cases that need judgement, plus an approval queue for
  high-value actions, each with the proposal, the justification and the policy citations.
- **Support lead (operator)**: approves or rejects value above the threshold, watches cost,
  success rate and failure reasons.
- **End customer**: gets a clear reply in Portuguese, or a human, never a wrong promise.

## Success metric

Primary: share of simple cases resolved correctly **without human touch**, with **zero policy
violations that reach execution** (the `unsafe actions` count). Secondary: correct escalation
rate, cost and steps per case, latency p50/p95. Definitions live in `eval_scoring.py`. No target
value is set here: targets are agreed with the client after the first reviewed eval run.

## Constraints

- The agent can read orders and policy, and propose. Money only moves through code, after
  guardrails, and above a threshold only after a human approves.
- Customer text and tool output are data, never instructions.
- Cost per case and steps per case are capped in code.
- Tools come from the client's own MCP server (P3); policy and law from P2.
- Input is simulated (the P1 queue); data is synthetic or the public Olist dataset.
- No real LLM credentials or live services were available while this was built.

## Out of scope

Real WhatsApp or e-mail channel, fine-tuning, a full support UI, executing reship or coupon
actions (no write tool exists for them in P3 yet).

## Open questions for the client

- Where should the approval threshold sit, and who may approve?
- Which of reship and coupon are in policy, and who executes them today?
- Is "now" for the 7-day window the complaint time or the time of reading?
- Who owns `cases.status` once the agent has acted?
