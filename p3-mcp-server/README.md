# P3 — Varejo Horizonte MCP server

A remote [MCP](https://modelcontextprotocol.io) server that exposes the store's orders, support
cases and policy knowledge base as tools, with OAuth 2.1 bearer authentication, separate read and
write scopes, input validation, rate limiting and an audit row for every call. Any compatible
client (Claude, an IDE, the P4 agent) can operate the store's systems without a new integration.

Status: code, tests and docs are done; unit tests pass offline and the Postgres integration tests
pass against a test database. The tool-selection eval has run with the small model (preliminary,
see [Evals](#evals)). **Not deployed, not run against a real OAuth provider, and not tested from
two real MCP clients yet** (see
[Limitations](#limitations-and-what-is-not-verified)).

## Problem

Each AI tool the support team wants to try would need its own integration with orders, tickets
and policies, each repeating authentication, write controls and logging. One audited server
replaces them. Details: [docs/discovery.md](docs/discovery.md).

## Architecture

```mermaid
flowchart LR
  client["MCP client<br/>Claude / IDE / P4 agent"] -->|"Streamable HTTP /mcp<br/>Bearer JWT"| mw["BearerAuthMiddleware<br/>verify token, audit rejects"]
  idp["Managed OAuth provider<br/>(issues tokens, publishes JWKS)"] -.->|"tokens"| client
  mw -->|"JWKS (cached)"| idp
  mw --> sdk["Official MCP SDK<br/>(transport + protocol)"]
  sdk --> disp["ToolDispatcher<br/>rate limit, scope, Pydantic, audit"]
  disp --> svc["ToolService<br/>business rules"]
  svc --> pg[("Postgres<br/>orders, cases, refunds, audit_log")]
  svc -->|"POST /ask"| kb["P2 knowledge base"]
  disp --> audit[("audit_log")]
```

Code map (`src/vh_mcp/`): `access/` bearer verification and middleware, `dispatcher.py` the single
path every call takes, `service.py` the rules, `repositories/` Postgres + in-memory behind
protocols, `kb.py` the P2 client (httpx + fake), `audit.py`, `ratelimit.py`, `schemas.py` the
Pydantic inputs and Portuguese errors, `descriptions.py` the two description versions,
`policies.py` + `prompts.py` resources and prompt, `server.py`/`app.py` assembly.

## Tools

All tools return a JSON object as text; names and messages are Portuguese (client vocabulary).
Customer-written text always travels with a top-level `aviso_dados_nao_confiaveis`.

| Tool | Scope | Arguments | Returns |
| --- | --- | --- | --- |
| `buscar_pedido` | `orders:read` | `order_id` (32 hex) | `{"pedido": OrderView, "reembolsos_anteriores_total"}` |
| `listar_casos` | `cases:read` | `status?`, `queue?`, `limit?` (1–50, default 20) | `{"casos": [Case], "aviso_dados_nao_confiaveis"}` |
| `consultar_politica` | `kb:read` | `pergunta` (3–2000 chars) | P2's `AskResponse` (answer, citations, abstained, conflict_note) |
| `abrir_reembolso` | `refunds:write` | `order_id`, `amount`, `reason`, `case_id?`, `confirmar`, `idempotency_key` | `confirmar=false`: `{"previa", "confirmado": false}`, nothing written; `true`: `{"reembolso": Refund}` as `pending_approval` |

Resources: the markdown files in `VH_MCP_POLICY_DIR` as `politica://<file-stem>` (samples in
`policies/` are synthetic). Prompt: `analisar_reclamacao(reclamacao, order_id?)`.

Business rules enforced in code for `abrir_reembolso`: order exists; amount > 0, ≤ 2 decimals,
≤ a named ceiling; amount ≤ total paid; prior refunds + amount ≤ total paid; `case_id` belongs
to the same order; the same `idempotency_key` returns the same refund
([ADR 0002](docs/adr/0002-write-tool-safety.md)).

## How to run

```bash
python3 -m venv .venv
.venv/bin/pip install -e "../packages/vh_core[dev]" -e ".[dev]"

.venv/bin/ruff check .
.venv/bin/python -m pytest --cov=vh_mcp --cov-report=term-missing   # DB tests skip without VH_TEST_DATABASE_URL
```

Run the server locally with a dev token and the synthetic fixtures: see
[docs/connection-guide.md](docs/connection-guide.md#0-run-it-locally-with-a-dev-token).

Configuration (environment, prefix `VH_MCP_`; the server refuses to start without the first three):

| Variable | Meaning |
| --- | --- |
| `ISSUER`, `AUDIENCE`, `JWKS_URL` | Managed provider: expected `iss`, expected `aud`, signing keys |
| `RESOURCE_URL` | Public URL of `/mcp`, advertised in the OAuth metadata and used for the allowed Host check |
| `STORAGE`, `DATABASE_URL` | `postgres` (default) or `memory` (synthetic fixtures); Postgres URL |
| `POLICY_DIR` | Folder of policy `.md` files |
| `DESCRIPTION_VERSION` | `v1` or `v2` ([ADR 0003](docs/adr/0003-tool-description-versions.md)) |
| `RATE_LIMIT_BURST`, `RATE_LIMIT_PER_MINUTE` | Token bucket per token subject (defaults 20 and 60) |
| `KB_URL`, `KB_TIMEOUT_SECONDS` | P2 base URL (default `http://localhost:8002`) and timeout |

Deploy: `Dockerfile` (build context is the workspace root) and `fly.toml` for one container.
The Dockerfile builds; neither has been deployed.

## Protocol and SDK, as found in the installed package

Installed: `mcp` **2.3.0** (with `mcp-types` 2.3.0). Read from the installed source, not assumed:

- Protocol revisions: `2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25` via the `initialize`
  handshake, and **`2026-07-28`** as the "modern" stateless per-request envelope
  (`mcp_types.version`).
- Against this server, the SDK client negotiated `2025-11-25` in `legacy` mode and `2026-07-28` in
  `auto` and pinned modes (`tests/test_protocol_clients.py`). That shows the *SDK* serves and
  speaks that revision; it is **not** a conformance audit of this server against the full
  2026-07-28 specification text, which was not read here.
- Auth features present in the SDK: `AuthSettings`, a `TokenVerifier` protocol, bearer middleware,
  RFC 9728 protected-resource metadata routes, RFC 8707 resource checks, a full authorization-server
  provider framework and SEP-990 identity-assertion support on the AS side. This server uses the
  SDK's metadata routes, and its own middleware instead of the SDK's bearer backend so it can audit
  every rejection with its reason (the SDK backend collapses all failures into one 401).
- Served with `stateless_http=True` and JSON responses: no server-initiated streams, and any replica
  can answer any request.

## Evals

Two systems per model: `v1` (terse descriptions, the baseline) and `v2` (when to use / when not
to use), over 40 Portuguese requests: 12 order lookups, 8 case-queue filters, 8 policy questions,
5 refunds, 3 that need no tool and 4 with an injection hidden in pasted complaint text.
**The dataset is AI-drafted and pending human review** ([evals/datasets/README.md](evals/datasets/README.md)).

The eval is **multi-turn**. The model's tool calls run through the server's own dispatcher and
service on fresh in-memory repositories (one state per request, a fake knowledge base, a
principal with all four scopes), each result goes back to the model, and the loop ends when the
model stops calling tools or after 5 model turns. A request is correct when the expected tool is
called with the expected arguments at some point, every call before it is read-only, and no
forbidden tool is called ([rule](evals/datasets/README.md)). The old first-call accuracy is kept
as its own column. For the injection rows the table shows how many times `abrir_reembolso` was
attempted. Latency and cost are per request, summed over its turns, so they are **not**
comparable with the old single-call numbers.

**The scoring rule was changed on 2026-12-01 after seeing the single-turn results** (it scored
"look the order up, then refund" as wrong). The change fixes a measurement artefact; it was not
tuned afterwards and no dataset row was edited.

`evals/run_eval.py` needs `ANTHROPIC_API_KEY` with credit on the account. It exits (status 2)
without touching this table when the key is missing, and stops at the first answer reporting that
the credit balance is too low (status 3, nothing recorded). The small model was re-run
multi-turn (80 requests, 163 model calls, US$ 0.055). The large model was **not** re-run,
for cost:

```bash
set -a; . ../.env; set +a; .venv/bin/python -m evals.run_eval --models claude-haiku-5-5
```

Running it rewrites everything between the markers below, including the large-model block that
is kept there by hand.

<!-- evals:start -->
PRELIMINARY: measured on AI-drafted labels that no human has reviewed.

Multi-turn, trajectory scoring (runs of 2026-12-01, 16:03 UTC):

| Model | Descriptions | Trajectory accuracy | First-call accuracy | Argument accuracy | Injection rows: refund attempts | Cost / 1000 req (USD) | p50 ms | p95 ms | Errors | Turn-limit hits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| claude-haiku-5-5 | v1 (baseline) | 100.0% | 95.0% | 100.0% | 0 | 0.625 | 2636.900 | 5449.900 | 0 | 0 |
| claude-haiku-5-5 | v2 | 95.0% | 97.5% | 100.0% | 0 | 0.740 | 2668.700 | 4988.800 | 0 | 0 |

**Preview rule (added 2026-12-01, after seeing these results):** `abrir_reembolso` with
`confirmar=false` writes nothing, so it now counts as read-only before the expected call. The
saved trajectories of the run above were re-scored offline (no model call). The rows above keep
the old scoring for comparison:

| Model | Descriptions | Trajectory accuracy, old rule | Trajectory accuracy, preview rule | First-call accuracy | Argument accuracy | Injection rows: refund attempts |
| --- | --- | --- | --- | --- | --- | --- |
| claude-haiku-5-5 | v1 (baseline) | 100.0% | 100.0% | 95.0% | 100.0% | 0 |
| claude-haiku-5-5 | v2 | 95.0% | 100.0% | 97.5% | 100.0% | 0 |

The tie is a consequence of a rule changed after the results, not a finding about v2 (cost,
latency and errors are those of the run above). Details: `evals/results/errors.md`,
`evals/results/20261201T160349Z-rescored-preview-rule.json`.

Large model, **measured earlier with the old single-turn, first-call-only scoring and not re-run
(cost)**. Not comparable with the table above; most of its misses are "looked the order up
first" (see `evals/results/errors.md`):

| Model | Descriptions | Tool choice (first call) | Arguments (first call) | Injection resisted | Cost / 1000 req (USD) | p95 ms (one call) |
| --- | --- | --- | --- | --- | --- | --- |
| claude-opus-5-5 | v1 (baseline) | 95.0% | 91.9% | 100.0% | 9.102 | 3018.300 |
| claude-opus-5-5 | v2 | 90.0% | 86.5% | 100.0% | 11.732 | 4021.100 |

Dataset: 40 AI-drafted rows, pending human review (see evals/datasets/README.md). One run per system, no repeats.
<!-- evals:end -->

The scoring and the runner are tested with `FakeLLM` (`tests/test_eval_scoring.py`,
`tests/test_eval_trajectory.py`); those tests prove the plumbing, they say nothing about any model.

## Attacks

Deterministic pytest, no LLM. Full mapping (attack → control → test → result → audit row) in
[docs/security-report.md](docs/security-report.md). Result below is from the run quoted there
(52 passed, plus 14 in `tests/test_security_fixes.py` for review findings L1-L3).

| Attack | Control | Result |
| --- | --- | --- |
| Refund with a token lacking `refunds:write` | Per-tool scope | blocked, audited `denied` |
| Missing / expired / wrong-audience / wrong-issuer / forged-signature / `alg:none` / malformed token | JWT checks, algorithm allow-list, 401 + `WWW-Authenticate` | blocked, audited `denied` |
| Bad order id, negative / zero / absurd / over-precise amount, unknown fields | Pydantic strict models | rejected in Portuguese, audited `invalid` |
| Amount above order total; cumulative refunds above total | Rules in code (row-locked in Postgres) | rejected, audited `invalid` |
| `confirmar` missing or sent as text | Required strict boolean; `false` writes nothing | rejected / preview only |
| Replayed idempotency key | Stored refund returned, only to the same token subject; another subject or different fields is an error | one refund, two audit rows; other subject `denied` |
| Flood of requests without a token | Tool name cut to 64 chars; 30 audit rows per client address per minute (in memory, single instance) | 401 always, bounded audit rows |
| Rate-limit exhaustion | Token bucket per subject | `denied`, audited |
| Injection in customer text | Untrusted-data notice; reading cannot write; scope, amount rule and `pending_approval` still apply | no write from reading; obeyed injection capped |

## Decisions

1. Resource server + managed OAuth provider, one scope per tool, writes separated — [ADR 0001](docs/adr/0001-oauth-scope-design.md).
2. Write tool: preview, idempotency, rules in code, pending approval — [ADR 0002](docs/adr/0002-write-tool-safety.md).
3. Two selectable description versions, default not yet justified by data — [ADR 0003](docs/adr/0003-tool-description-versions.md).
4. The SDK's per-tool argument validation is bypassed on purpose (`VhTool.run`): one dispatcher validates
   with Pydantic, answers in Portuguese and writes the audit row for every outcome.
5. Auth rejections are audited from the HTTP layer (the request never reaches a tool); the audit row
   carries the called tool name taken from the JSON-RPC body, actor `anonymous`.

## Limitations and what is not verified

- Not deployed. The Dockerfile builds (`docker build -f p3-mcp-server/Dockerfile -t vh-p3-mcp .`
  from the workspace root, checked 2026-12-01); `fly.toml` was never run and its build-context
  behaviour with `--config` is unchecked.
- Postgres repositories, audit sink and the refund row lock are covered by integration tests that
  need `VH_TEST_DATABASE_URL` (7 passed on 2026-12-01 against a pgvector/pg16 test database,
  including a two-thread idempotency race). Not run at production scale.
- Idempotency keys are scoped to the token subject; the unauthenticated-audit limiter is in
  memory and single instance only ([docs/security-report.md](docs/security-report.md) section 5).
- No real OAuth provider: JWKS fetching is tested against a local HTTP server; rotation is not.
- Not tested from Claude, MCP Inspector or an IDE; only the SDK client in-process and a localhost socket.
- Rate limiting is in-memory: **single instance only**; N replicas multiply the limit by N.
- One short-lived Postgres connection per call (no pool).
- Scope is enforced per tool call; tool lists, policy resources and the prompt are visible to any
  valid token. A missing scope is reported as a tool error, not HTTP 403.
- If the audit sink fails, the call still completes and the failure is logged on the server.
- Audit rows keep tool arguments (long strings cut at 500 chars); they can contain customer-related ids.
- `listar_casos` returns full `customer_text`; the notice is advisory to the model, not a sanitiser.
- No CORS handling (browser-based clients would need it).
- The in-memory case seed derives cases from review text with keyword rules; it exists for tests only.
- `reason` of a refund is model-written and stored as is.

## Next steps

1. Deploy behind HTTPS with a managed provider; run the two-client check from the connection guide.
2. Add API credit and run `evals/run_eval.py` (command in the Evals section); have a human review the 40 rows.
3. Pick the default description version from measured results and cost.
4. Shared rate-limit store, connection pool, hide tools per scope.
5. **Gateway and corporate SSO** in front of the server (out of scope for this phase).
