# Discovery brief - P1 complaint triage

## Problem

Complaints arrive untriaged. Attendants spend hours reading and sorting them (what went
wrong, how urgent, what the customer wants, which team owns it) before any resolution work
starts. Urgent cases wait in the same pile as vague dissatisfaction.

## User

The support attendant who opens a queue (logistics, product quality, finance, general) and
needs, per case: the reason, the urgency, what the customer wants, the product, and a
one-line summary in Portuguese. Secondary user: the support lead who watches queue sizes.

## What we build

A batch pipeline and an HTTP endpoint that turn a raw complaint into a routed case, plus a
small queue dashboard. A fixed workflow with one structured model call, routing in code, and
a human-review queue for anything the model cannot handle. See
[ADR 0001](adr/0001-workflow-not-agent.md) and [ADR 0002](adr/0002-routing-in-code.md).

## Success metric

Not set from a guess. Measured on 200 hand-labelled complaints against a keyword baseline:

- Primary: macro F1 on the reason (five classes), per-reason F1 reported alongside.
- Secondary: urgency accuracy, desired-outcome accuracy, loose product match.
- Operational: cost per 1,000 complaints, latency p50/p95, share sent to human review.

A model system is worth shipping only if it beats the baseline on macro F1 by a margin
that justifies its cost per 1,000 complaints. The threshold is for the client to set once
the first real numbers exist; none are claimed here.

## Constraints

- Source data is the Olist public dataset; complaints are reviews with score 1 or 2 and a
  non-empty comment. Text is Portuguese, short and informal.
- Customer text is untrusted: it can contain instructions aimed at the model.
- No complaint may be dropped. Failures end in `human_review` or stay untriaged for retry.
- Model IDs come from settings; prices come from the shared price table.
- Postgres is the system of record; the `cases` table is shared with P3 and P4.

## Out of scope

Replying to the customer, fine-tuning, and an elaborate UI (the dashboard is a plain view).
Refund decisions belong to P3/P4, not to triage.

## Open questions

- Who owns the labels, and is a second reviewer available to measure label agreement?
- What urgency policy does the client actually use (the rubric here is a proposal)?
- Which latency matters: per-request for the endpoint, or throughput for the batch?
