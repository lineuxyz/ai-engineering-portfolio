# Varejo Horizonte: an AI engagement in four phases

Four projects for one fictional client, a Brazilian e-commerce whose support
team cannot keep up with complaints. Each phase delivers value on its own and
becomes a building block of the next.

```mermaid
flowchart LR
    R[Olist reviews<br/>score 1 and 2] --> P1[P1 · Triage<br/>LLM workflow]
    P1 --> Q[(cases)]
    D[CDC, Decreto 7.962<br/>store policies] --> P2[P2 · Knowledge base<br/>RAG with citations]
    Q --> P3[P3 · MCP server<br/>OAuth, scopes, audit]
    O[(orders)] --> P3
    P2 --> P3
    P3 --> P4[P4 · Case agent]
    P4 --> G{Above the<br/>approval limit?}
    G -- yes --> H[Human approval]
    G -- no --> X[Execute and reply]
    H --> X
```

| Project | Proves | Main metric | Folder |
| --- | --- | --- | --- |
| P1 · Complaint triage | Choosing a workflow over an agent; cost versus quality | Per-reason F1 against a keyword baseline | [p1-triage](p1-triage/README.md) |
| P2 · Knowledge base | Hybrid search, citations, knowing when to say "I don't know" | Recall@5 and faithfulness before and after reranking | [p2-knowledge-base](p2-knowledge-base/README.md) |
| P3 · MCP server | Exposing client systems with OAuth, scopes and audit | Tool-selection accuracy and attack tests | [p3-mcp-server](p3-mcp-server/README.md) |
| P4 · Case agent | Autonomy with guardrails and a human in the loop | Correct resolutions with zero policy violations | [p4-case-agent](p4-case-agent/README.md) |

Shared foundation: [packages/vh_core](packages/vh_core) (LLM layer, eval
harness, contracts, database). Rules every project follows:
[docs/CONVENTIONS.md](docs/CONVENTIONS.md). Security review of P3 and P4:
[docs/security-review.md](docs/security-review.md).

Data: orders, customers and reviews come from the public
[Brazilian e-commerce dataset published by Olist](https://github.com/olist/work-at-olist-data).
The full dataset is not redistributed here; 200 review texts from it appear in
`p1-triage/evals/` as the evaluation set. The law texts in `p2-knowledge-base/corpus/law/`
are public Brazilian legislation. The client, its store policies and every scenario in
P4 are fictional.

## Status

The code is built and tested, and on 2026-12-01 every eval ran once with real
models (about US$ 3.80 of API spend in total). **Every number below is
preliminary: the eval sets are AI drafts that no human has reviewed.**

| Project | Measured | What it showed |
| --- | --- | --- |
| P1 | Macro F1 on 200 real complaints: keywords 0.569, small model 0.679, large model 0.711 | The large model adds 0.03 for 48 times the cost. Both models trail the keyword baseline on `billing`, because of a labelling convention the prompt does not state |
| P2 | Recall@5 on 60 questions: 0.88 vector, 0.84 hybrid, 0.92 hybrid + rerank. Answers: 10 of 10 correct abstentions, 12% false abstentions, 100% valid citations, 5 of 10 conflicts flagged | Hybrid search alone did not help; reranking did. The law-versus-policy conflict rule works half the time, and the weak point is retrieval |
| P3 | Right tool in 90% to 97.5% of 40 requests across two models and two description versions; 0 injected refund attempts in 16 trials; 66 deterministic security tests passing | The small model matches the large one. Every miss is "look up the order, then refund", which the single-turn scoring counts as wrong |
| P4 | 50 synthetic scenarios: rules 86%, agent 84%, no unsafe action in either | The agent did not beat the rules. They fail on different cases, and the agent's first run exposed a defect in the scenarios |

**After a round of improvements the same day**, four numbers moved. Each change was made
after reading the errors on the same set it is measured on, so these are tuned on the test
set and overstate what to expect on new data:

| Project | Change | Before | After |
| --- | --- | --- | --- |
| P1 | Labelling conventions written into the prompt; output limit raised | Small model macro F1 0.679 | 0.809 (large model not re-run) |
| P2 | At least one law chunk kept in the top 5 | Recall@5 0.92; 5 of 10 conflicts flagged | Recall@5 1.00; 8 of 10 flagged. False abstentions unchanged |
| P3 | Eval made multi-turn; scoring accepts "look up, then act" | Small model 95.0% / 97.5% (first call) | 100.0% / 95.0% (trajectory) |
| P4 | Rule baseline reads a withdrawal keyword and caps duplicate refunds | Rules 86% | Rules 100%, which says the scenarios and the rules agree, not that the rules are good |

Readings, with the cases cited: [P1](p1-triage/evals/results/error-analysis-llm.md),
[P2](p2-knowledge-base/evals/results/errors.md),
[P3](p3-mcp-server/evals/results/errors.md),
[P4](p4-case-agent/evals/results/error-analysis-agent.md).

| What | State |
| --- | --- |
| Unit tests, coverage, lint | Passing in all five packages (see below) |
| Database code | Integration tests pass against a real Postgres with pgvector |
| P1 → database → P3 → P4 client | Verified live on the synthetic fixtures (see "Verified end to end") |
| Docker images | All four build. P1, P3 and P4 were also started with one command; P2's image builds and imports but is 9.9 GB (default torch wheel) and was not started in the stack |
| Real LLM calls | Run in the four evals. The services themselves (P1 API, P2 `/ask`, the P4 agent against the live MCP server) have **not** been exercised end to end with a real model |
| Real Olist dataset | Downloaded from Olist's public repository (`olist/work-at-olist-data`) into `data/olist/` and loaded: 99,441 orders, 99,224 reviews. Tests and the end-to-end check above still ran on the synthetic fixtures |
| Eval datasets | **AI-drafted, pending human review** (P2: 60 questions, P3: 40 requests, P4: 50 scenarios). P1's 200 complaints are sampled from the real data (`p1-triage/evals/datasets/gold.jsonl`) and carry **AI-drafted labels, 0 of 200 reviewed** |
| Embedding model and reranker (P2) | Real models loaded and measured (`multilingual-e5-small`, `mmarco-mMiniLMv2`) |
| Ragas metrics (P2) | Removed from the project rather than left as a stub; not measured |
| MCP server in real clients | Exercised by the official Python SDK client (P4's gateway) only. **Not tested** in Claude, MCP Inspector or an IDE |
| Langfuse | Tracing hooks exist; **no Langfuse instance was run**, so no trace was ever recorded |
| Deploy, public demos, videos | Not done |

## Run it

```bash
cp .env.example .env        # add ANTHROPIC_API_KEY for anything that calls a model
make venvs                  # one virtualenv per project
make up                     # Postgres + P1, P2, P3, P4 (loads the synthetic fixtures)
```

Services: P1 API `:8001` and dashboard `:8501`, P2 `:8002`, P3 MCP `:8003/mcp`,
P4 API `:8004` and approval panel `:8504`.

To use the real data, download the "Brazilian E-Commerce Public Dataset by
Olist", unzip the CSVs into `data/olist/` and start with
`VH_SETUP_SOURCE="--data-dir /data/olist" make up`.

`make up` creates a **dev-only** key pair so the MCP server has tokens to
validate locally. In production `VH_MCP_JWKS_URL` points at a managed OAuth
provider. The P4 API refuses every request except `/healthz` until
`VH_AGENT_OPERATOR_TOKEN` is set.

## Test it

```bash
make test                   # unit tests and coverage, no network, no model
make lint
make test-db                # throwaway Postgres on :55432
make test-integration       # database tests against it
```

| Package | Tests | Coverage |
| --- | --- | --- |
| vh_core | 52 passed (+1 integration) | 91% |
| p1-triage | 166 passed (+2 integration) | 97% |
| p2-knowledge-base | 172 passed (+2 integration) | 99% |
| p3-mcp-server | 180 passed (+7 integration) | 96% |
| p4-case-agent | 348 passed (+2 integration) | 98% |

P3 and P4 went through an independent security review; findings, fixes and
what is still open are in [docs/security-review.md](docs/security-review.md).

## Verified end to end

On the synthetic fixtures, with the stack started by `docker compose`:

1. The setup job applied every migration and loaded the data.
2. P1's keyword baseline triaged 10 complaints into the `cases` table.
3. P4's MCP client read those cases through the P3 server with a read-scope token.
4. A refund attempt with a read-only token was denied and audited.
5. With a write-scope token (P3 on in-memory storage): preview, creation as
   `pending_approval`, the same idempotency key returning the same refund, and
   refusal of an amount above what was paid and of a cumulative amount above it.

Not covered by this check: anything that needs a model, and `consultar_politica`
with P2 actually answering (P3's handling of P2 being down was observed).

## Layout

One workspace with a shared package. The plan calls for one repository per
project when publishing; each project folder is self-contained apart from
`packages/vh_core`, which every Dockerfile copies in.
