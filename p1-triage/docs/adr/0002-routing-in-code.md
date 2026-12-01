# ADR 0002 - Routing in code, not in the model

Status: accepted

## Context

After classification a case must land in a queue. The model could be asked for the queue
directly, in the same call that returns the reason.

The mapping is a business rule owned by the client, and it is small and stable:

| Reason | Queue |
| --- | --- |
| `late_delivery`, `not_received` | `logistics` |
| `wrong_or_defective` | `product_quality` |
| `billing` | `finance` |
| `other` | `general` |

`human_review` is reached only through the failure path, never by a reason.

## Options

1. **Model returns the queue.** One fewer step, but the rule lives inside a prompt: changing
   it means re-prompting and re-evaluating, the model can pair a reason with an inconsistent
   queue, and customer text could try to steer the destination.
2. **Model returns the reason; code maps it to a queue (chosen).** The rule is a lookup
   table, unit-tested for every reason, and changed in one place.
3. **Rules engine or config file.** Worth it when queues vary by client or by order value.
   Not needed for five static rules.

## Decision

`TriageExtraction` has no `queue` field and forbids extra fields, so a model cannot choose
one. `vh_triage.routing.route` maps each `ComplaintReason` to a `Queue` through an immutable
table, and `build_result` assembles the shared `TriageResult`. A test asserts that every
reason has a queue, so adding a reason without a route fails the build.

All three systems, including the keyword baseline, use the same function, so the eval
measures classification quality, not routing differences.

## Consequences

- Routing is deterministic, auditable and free; its correctness does not depend on the model.
- The only way a case reaches `human_review` is a failed or refused model call, which keeps
  that queue meaningful.
- A routing change (for example billing complaints that are also late go to finance first)
  is a code change with tests, not a prompt experiment.
- Routing rules that need more than the reason (urgency, order value) will need a richer
  function; the signature is the place to extend it.
