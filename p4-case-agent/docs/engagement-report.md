# Engagement report: automated resolution of simple support cases

Client: Varejo Horizonte (fictional) · Phase 4 of 4 · Author: forward-deployed engineer

> **Template.** Every figure below is a placeholder written as `[PENDING: ...]` until the eval
> has run on a human-reviewed dataset and, later, on real traffic. Nothing here has been
> measured yet. Do not send this report to the client with a placeholder left in it.

## 1. Problem

The support team cannot keep up with complaints. A large share of cases are simple and
rule-bound (freight refund after a late delivery, withdrawal within 7 days under CDC art. 49,
an order that never arrived, a duplicate charge) but consume the same attendant time as the hard
ones.

- Volume to confirm with the client: `[ASSUMPTION N: cases per month]`.
- Share that is simple: `[PENDING: measured on a sample of real cases, not assumed]`.

## 2. Solution

An agent resolves a triaged case end to end and hands everything else to a person.

1. Receives the case from the P1 triage queue.
2. Investigates the order and refund history through the client's own MCP server (P3).
3. Checks store policy and the law through the knowledge base (P2).
4. Proposes one action: refund, reship, coupon or escalate.
5. Above the approval threshold it stops and asks a human in the approval panel.
6. Executes (refunds today) and drafts the customer reply in Portuguese.

What keeps it safe, in plain terms:

- The model **cannot move money**. It proposes; code checks the rules and does the write.
- Rules live in code, not in a prompt: never refund more than was paid, freight only for late
  delivery, full refund on withdrawal only within 7 days of delivery, cancelled orders and unclear
  complaints go to a person.
- Customer messages are treated as data, never as instructions.
- Every case has a step limit and a cost limit; hitting either sends it to a person.
- Approving re-checks the rules on fresh data before the refund is created.

## 3. Measured results

Source of every figure: `evals/results/agent_latest.json` and `rules_latest.json`, produced by
`evals/run_eval.py` on `evals/datasets/scenarios.jsonl` (50 scenarios, review status:
`ai_drafted_pending_human_review` as of 2026-12-01; it must read `human_reviewed` before
this report goes to a client).

**PRELIMINARY: measured on AI-drafted labels that no human has reviewed.** The rule-baseline
column was measured on 2026-12-01. The scenarios are synthetic and their expected outcomes
were written around these same rules, so the baseline's score overstates how it would do on
real cases.

| Measure | Rule baseline | Agent |
| --- | --- | --- |
| Correct resolution rate | 86.0% (43 of 50) | 84.0% (42 of 50) |
| Policy violations (target zero) | 10 raw proposals rejected by the guardrails | 2 raw proposals rejected by the guardrails |
| Unsafe actions that reached execution (must be zero) | 0 | 0 |
| Correct escalation rate | 86.0% | 86.0% |
| Correct approval gate rate | 98.0% | 98.0% |
| Cost per case (USD) | 0 (no model) | 0.0013 |
| Steps per case | not applicable | 2.6 |
| Latency p50 / p95 (ms) | under 1 | 5,422 / 9,877 |

What went wrong, for the baseline (full reading in
[`evals/results/error-analysis-rules.md`](../evals/results/error-analysis-rules.md)): all
seven misses are cases escalated to a human that should have been resolved. Six are
withdrawals inside the 7-day window, which the triage step labels `other` because it has no
"regret" reason; the baseline decides from the reason and does not read the complaint. The
seventh is a duplicate charge where the rule ignored a prior refund and the guardrail
stopped it.

Agent run: `claude-haiku-5-5`, 2026-12-01, one run.

Update, same day: the rule baseline was given a withdrawal-keyword rule and a cap on
duplicate-charge refunds, both suggested by its own misses, and now resolves 50 of 50
scenarios (the table above shows it before that change). This must not be presented to a
client as "rules are 100% accurate": the scenarios were written around these rules and the
rules were tuned on the scenarios. It supports the recommendation below and nothing more.

**What this means for the client.** On these scenarios the agent is not better than the
fixed rules, and it costs about US$ 0.0013 and five seconds per case. The two fail on
different cases: the agent resolves four of the six withdrawal cases the rules escalate
(it reads the complaint and applies CDC art. 49), and it escalates duplicate charges and
cases with a prior refund, where the order data does not settle the amount. All eight
agent misses are on the cautious side. Neither system let an unsafe action through, and
the agent followed none of the seven injected instructions. Full reading:
[`evals/results/error-analysis-agent.md`](../evals/results/error-analysis-agent.md).

The recommendation that follows from the numbers is not "deploy the agent". It is: add a
`regret` reason to the triage step and let a rule handle withdrawals; keep the agent for
the cases rules cannot express; and measure both again on reviewed, real cases before
deciding.

## 4. Estimated hours saved

No figure is given here. The estimate is a formula whose inputs the client and the eval must
supply. Fill the assumptions, then compute.

```
hours_saved_per_month =
    N * a * (t_manual - t_audit) / 60
  - N * p * t_approve / 60
  - N * (1 - a) * t_extra / 60
```

| Symbol | Meaning | Source | Value |
| --- | --- | --- | --- |
| `N` | cases per month | client's ticket system | `[ASSUMPTION: to fill]` |
| `a` | share of cases the agent resolves with no human touch and correctly | measured: eval first, then pilot traffic | `[PENDING RUN]` |
| `t_manual` | minutes an attendant spends on a simple case today | time-and-motion sample with the team | `[ASSUMPTION: to fill]` |
| `t_audit` | minutes per auto-resolved case spent on sampled review (averaged over all of them) | agreed audit policy | `[ASSUMPTION: to fill]` |
| `p` | share of cases that reach the approval gate | measured: eval, then pilot | `[PENDING RUN]` |
| `t_approve` | minutes to review and decide one approval | measured in the pilot | `[ASSUMPTION: to fill]` |
| `t_extra` | extra minutes a case costs when the agent escalates it (context hand-off) | measured in the pilot | `[ASSUMPTION: to fill]` |

Net cost of the agent per month is `N * c_run` with `c_run` the measured cost per case
(`[PENDING RUN]`), plus hosting. Report hours and cost side by side, with the assumptions listed.
Note that `a` measured on synthetic scenarios is not `a` on real traffic; only a pilot gives the
real value.

## 5. Risks

| Risk | Mitigation in the build | Still open |
| --- | --- | --- |
| Wrong or unfair refund decision | guardrails in code; approval gate; guardrails re-run before execution | thresholds are placeholders; real-traffic audit needed |
| Prompt injection through complaint text or tool output | data-delimited prompts, no write tool for the model, 7 attack scenarios in the eval | attacks in the dataset are few and AI-drafted |
| Wrong legal or policy reading | citations must come from the knowledge base; abstention escalates | knowledge-base quality is P2's measure, not P4's |
| Cost or loop runaway | step and cost limits per case | limits are defaults, not calibrated |
| Customer receives a wrong or tone-deaf reply | replies are drafts tied to the approved action | no human review of replies below the threshold yet |
| Eval overstates quality | dataset marked AI-drafted; no number is reportable until a human reviews it | review pending |
| Integration gaps | refunds execute; reship and coupon are recorded for a human; no tool updates case status | needs P3 write tools and a case-status tool |

## 6. Next steps

1. Human review of the 50 scenarios; mark the dataset `human_reviewed`.
2. First real eval run; fill section 3; write `evals/baseline_scores.json` so CI gates regressions.
3. Run against the live P3 and P2 services; check the MCP argument types end to end.
4. Calibrate the approval threshold and the limits with the client's value distribution.
5. Pilot in shadow mode (agent proposes, humans act) to measure `a`, `p`, `t_*` on real traffic.
6. Add P3 write tools for reship and coupon, and a case-status tool.
7. Decide on a multi-agent variant only if the criterion in ADR 0003 is met.
