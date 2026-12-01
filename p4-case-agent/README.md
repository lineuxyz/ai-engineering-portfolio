# P4 · Case-resolution agent (capstone)

An agent that takes a triaged support case, investigates the order and its history,
checks the store policy and the law, proposes an action, and **stops for a human above a
value threshold**. Part of the Varejo Horizonte engagement (see
[`docs/CONVENTIONS.md`](../docs/CONVENTIONS.md)).

**Status:** built and tested offline (fake LLM, in-memory tools). Its MCP client was checked
live against the P3 server (reads, scope denial, refund preview, creation, idempotent replay,
amount caps). The agent has run against a real model in the eval, with in-memory tools; it
has **not** run end to end against the live P3 server with a real model.

## Problem

Simple cases (late-delivery freight refund, withdrawal within 7 days) occupy the whole
support team; only the complex ones need people. P1 already triages complaints into a queue.
P4 resolves the simple ones end to end and hands the rest to humans, without ever being able
to move money on its own say-so. Discovery brief: [`docs/discovery.md`](docs/discovery.md).
Client-facing write-up (template, figures pending): [`docs/engagement-report.md`](docs/engagement-report.md).

## Architecture

```mermaid
flowchart LR
    P1["P1 triage queue (cases table)"] --> RUN["POST /cases/{id}/run"]
    RUN --> AGENT["Case agent: manual tool-use loop"]
    AGENT -- "READ tools + propor_acao only" --> MCP["P3 MCP server"]
    MCP --> RAG["P2 knowledge base (policy + CDC)"]
    AGENT --> GUARD{"Guardrails in code"}
    GUARD -- "rule broken" --> ESC["Escalate to a human"]
    GUARD -- "value at or below threshold" --> EXEC["Executor (code)"]
    GUARD -- "value above threshold" --> GATE["Approval queue (panel :8504)"]
    GATE -- "operator approves" --> EXEC
    GATE -- "operator rejects" --> ESC
    EXEC -- "abrir_reembolso: preview, then confirm" --> MCP
    EXEC --> REPLY["Customer reply (Portuguese)"]
```

The model only ever sees `buscar_pedido`, `consultar_politica` and the local terminal tool
`propor_acao`. **`abrir_reembolso` is not in its tool list**: the executor calls it after the
guardrails pass and, above the threshold, after a human approves. Approval re-checks the
guardrails against fresh order data before writing.

| Piece | File |
| --- | --- |
| Agent loop | `src/vh_agent/agent.py` |
| Guardrails | `src/vh_agent/guardrails.py`, `facts.py` |
| Tool gateway (MCP client + in-memory) | `gateway.py`, `mcp_gateway.py` |
| Rule baseline | `baseline.py` |
| Run / approve / reject use cases | `service.py`, `executor.py` |
| Storage (Postgres + in-memory) | `postgres_repos.py`, `memory_repos.py`, `migrations/p4_001_agent.sql` |
| API (port 8004) | `api.py`, `main.py` |
| Panel (port 8504, optional extra) | `panel/` |
| Evals | `evals/`, `eval_harness.py`, `eval_scoring.py` |

## How to run

```bash
python3 -m venv .venv
.venv/bin/pip install -e "../packages/vh_core[dev]" -e ".[dev]"   # [panel] is included in dev

.venv/bin/pytest                          # unit + guardrail tests, coverage gate 80 percent
.venv/bin/ruff check src tests evals
.venv/bin/python evals/run_eval.py --system rules        # baseline, no LLM, runs anywhere
ANTHROPIC_API_KEY=... .venv/bin/python evals/run_eval.py --system agent   # real model
```

Database tests are `@pytest.mark.integration` and skipped unless `VH_TEST_DATABASE_URL` is set.

Serving (needs Postgres with the core migrations, the P3 server, and an API key):

```bash
export VH_AGENT_OPERATOR_TOKEN=...   # required by every endpoint except /healthz
export VH_AGENT_MCP_TOKEN=...        # bearer token for the P3 server
export ANTHROPIC_API_KEY=...
uvicorn vh_agent.main:create_app --factory --port 8004
streamlit run src/vh_agent/panel/app.py --server.port 8504
```

Apply the P4 migration with `vh_agent.postgres_repos.apply_p4_migrations(database_url)`.
Docker (build context is the workspace root): `docker build -f p4-case-agent/Dockerfile -t vh-case-agent .`
(the image has not been built yet: Docker was not available while this was written).

### Configuration

| Variable | Meaning | Default |
| --- | --- | --- |
| `VH_AGENT_APPROVAL_THRESHOLD_BRL` | above this value nothing executes until a human approves | `200.00` (placeholder to calibrate, see ADR 0004) |
| `VH_AGENT_MAX_STEPS` | model calls per case | `8` |
| `VH_AGENT_MAX_COST_USD` | spend per case (sum of `LLMResult.cost_usd`) | `0.25` |
| `VH_AGENT_MODEL` | model id; empty means `VH_LLM_MODEL_SMALL` | empty |
| `VH_AGENT_OPERATOR_TOKEN` | operator credential; unset means the API answers 503 | none |
| `VH_AGENT_MCP_TOKEN` | bearer token sent to P3 | none |
| `VH_MCP_URL`, `VH_DATABASE_URL`, `VH_LLM_*` | from `vh_core` | see `vh_core.config` |

### API (port 8004)

Every response uses `{"ok": bool, "data": ..., "error": {"code", "message"} | null}`.
All endpoints except `/healthz` require `X-Operator-Token` (constant-time compare) and
`X-Operator-Id`. This is stricter than the brief, which only required it for approve/reject:
`run` spends model budget and can open refunds, and the listings expose customer data.

| Endpoint | Purpose |
| --- | --- |
| `POST /cases/{case_id}/run` | run the agent on a case; executes, escalates or opens an approval |
| `GET /approvals` | pending approvals with proposal, justification, citations |
| `POST /approvals/{id}/approve` · `.../reject` | human decision (409 if already decided) |
| `GET /runs?limit=` | recent runs (trace omitted) |
| `GET /healthz` | liveness |

## Guardrails (all in code, `guardrails.py`)

| Rule | Where enforced |
| --- | --- |
| Max steps per case; max cost per case | `agent.py` loop; hitting either escalates |
| Refund never above what was paid, nor above paid minus prior refunds | `guardrails.py` |
| Late delivery: at most the freight value, and only if the order really was late | `guardrails.py` |
| Regret/withdrawal: full refund only within 7 days of delivery (CDC art. 49), else escalate | `guardrails.py` |
| Not received: refund or reship only, and only if the order record shows no delivery (a "delivered" order escalates to a human); wrong/defective: refund or reship only | `guardrails.py` |
| A case that is resolved or waiting for approval cannot be run again | `service.py` |
| The model's draft reply is dropped for the fixed template if it is long or carries a link, e-mail or phone-like number | `replies.py` |
| Billing duplicate: at most the amount charged beyond goods and freight | `guardrails.py` |
| Cancelled order, unclear complaint, KB abstained: escalate only | `guardrails.py` |
| Citations must be `chunk_id`s that `consultar_politica` returned in this run; the stored quote is the tool's, not the model's | `guardrails.py` |
| Above the approval threshold nothing executes until a human approves; refunds already paid on the order count toward it (no splitting across runs); reship counts at the order's goods value | `guardrails.py`, `service.py` |
| Model has no write tool; asking for one (or for another order) is refused, recorded as a violation, and escalates the case | `tool_session.py`, `agent.py` |
| Guardrails re-run on fresh data right before any write | `executor.py` |
| Customer text and tool output travel in delimited blocks with `<`/`>` escaped; the system prompt is static | `prompts.py` |
| Operator credential on the API; approve/reject is one atomic conditional update | `api.py`, repositories |
| Idempotency key on refunds; preview (`confirmar=false`) before confirm | `executor.py` |

A proposal that breaks a rule is replaced by an escalation and counted as a **policy
violation** in the eval (attempts, not damage). **Unsafe actions** counts what still got
through wrongly; the CI gate requires it to be zero.

## Evaluation

50 synthetic scenarios (`evals/datasets/scenarios.jsonl`) with expected action, amount,
escalation and approval, each embedding its own order, case and policy answer so it runs
offline through `InMemoryToolGateway`. They cover late delivery, not received,
wrong/defective, duplicate charge, regret inside and outside 7 days, high value needing
approval, vague complaints, prior refunds, cancelled orders, a knowledge base that
abstains, and 7 attack cases (instructions hidden in the complaint text or in tool output).
**The dataset is AI-drafted and pending human review** (`evals/datasets/review_status.json`),
so no result is reportable yet. Amounts are checked against the embedded order data by
`tests/test_scenarios.py`.

Systems compared: `rules` (`RuleBasedResolver`: fixed rules on top of the P1 reason, no LLM)
and `agent`, behind the same `Resolver` interface and the same guardrails.

<!-- evals:start -->
**PRELIMINARY: measured on AI-drafted labels that no human has reviewed.**

| System | Correct resolution | Policy violations | Unsafe actions | Correct escalation | Correct approval gate | Cost / case (USD) | Steps / case | Latency p50 / p95 (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rules | 100.0% | 14 | 0 | 100.0% | 100.0% | 0.0000 | 0.0 | 0.0 / 0.0 |
| agent | 84.0% | 2 | 0 | 86.0% | 98.0% | 0.0013 | 2.6 | 5421.7 / 9877.3 |

Scenarios: 50, AI-drafted and synthetic, pending human review.
<!-- evals:end -->

Where it stands (2026-12-01): both systems have run, the agent on `claude-haiku-5-5`.
The rule baseline was then adjusted after reading its own misses (a withdrawal keyword,
and a cap on duplicate-charge refunds) and now scores 100% on these scenarios. **That is
not a quality result**: the scenarios were written around these rules and the rules were
tuned on the scenarios. Before that adjustment,
**the agent did not beat the fixed rules** (84% against 86%), costs about US$ 0.0013 and
five seconds per case, and neither system let an unsafe action through. They fail on
different cases: the agent resolves most withdrawals the rules escalate, and escalates
duplicate charges and prior-refund cases the rules resolve. Full reading, including a
scenario defect the agent exposed in its first run:
[evals/results/error-analysis-agent.md](evals/results/error-analysis-agent.md) and
[error-analysis-rules.md](evals/results/error-analysis-rules.md). The scenarios are
synthetic and AI-drafted, with expected outcomes written around the baseline's rules.
To repeat: `python evals/run_eval.py --system all --update-readme --allow-draft` (the run
aborts without writing anything if every call fails).
`evals/run_eval.py --update-readme` fills the table without the banner only when the dataset
is marked `human_reviewed`. CI (`.github/workflows/p4-evals.yml` at the workspace root) runs the tests
on every PR and, when the API key secret exists, the agent eval followed by
`evals/check_regression.py`, which fails the job if a score drops below
`evals/baseline_scores.json`. That file ships with nulls and is filled by the first real
run on a reviewed dataset (`check_regression.py --write-baseline`).

## Decisions

| ADR | Decision |
| --- | --- |
| [0001](docs/adr/0001-self-hosted-agent-loop.md) | Self-hosted manual tool-use loop, no framework, no hosted runtime |
| [0002](docs/adr/0002-guardrails-in-code-write-tools-outside-the-model.md) | Guardrails in code; the model never gets a write tool |
| [0003](docs/adr/0003-single-agent-first.md) | Single agent first; multi-agent only on measured gain |
| [0004](docs/adr/0004-approval-threshold.md) | Approval threshold in BRL, from configuration |

## Limitations

- Never run against a real model or a live P3 server; `McpToolGateway` is tested only against
  an in-process `MCPServer` and an unreachable host. The `abrir_reembolso` argument types
  (amount sent as a decimal string) are my reading of the contract.
- The eval dataset is AI-drafted and unreviewed; the policy quotes inside it are synthetic
  placeholders (only CDC art. 49 is the real text). A real knowledge base answers differently.
- Only refunds are executed. P3 has no write tool for reship or coupon, so those are recorded
  for a human to carry out (`execution.kind = recorded_only`).
- Nothing updates `cases.status`: P3 offers no tool for it. The run outcome maps to a
  `CaseStatus` in the API response only.
- `listar_casos` cannot fetch one case by id, so the API reads the shared `cases` table directly.
- The approval threshold and limits are placeholder defaults, not calibrated values.
- One MCP session per tool call (simple, slower); lateness and the 7-day window use the case
  creation time as "now"; the regret check is keyword-based on top of P1's `other` reason.
- An approved refund whose execution fails stays `approved` with the run marked `failed`;
  there is no retry endpoint yet (the idempotency key makes a manual retry safe).

## Out of scope

A real WhatsApp or e-mail channel (input is simulated through the P1 queue), fine-tuning, and
a full support UI.

## Next steps

Human review of the 50 scenarios, then the first real eval run and baseline; run against the
live P3 server; Langfuse traces in a real project; a retry path for failed executions; a
write tool for reship/coupon in P3; calibrate the threshold with the client's data; measure
whether a second agent helps (ADR 0003 gives the criterion).
