# Engagement conventions

Rules every project in this workspace follows.

## Language

- Code, READMEs, ADRs and docs: **English**.
- Anything the client or their customers read (attendant summaries, customer
  replies, MCP tool names, policy documents): **Portuguese**.

## Layout of each project

```
pN-name/
  README.md            problem, architecture, how to run, eval table, decisions, limitations, next steps
  docs/discovery.md    one-page discovery brief: problem, user, success metric, constraints, out of scope
  docs/adr/NNNN-*.md   one decision per file: context, options, decision, consequences
  evals/datasets/      labelled JSONL + a README stating who labelled it and its review status
  evals/run_eval.py    runs the dataset through each system and writes results
  evals/results/       raw JSON per run (committed, so numbers are reproducible)
  migrations/          pN_NNN_*.sql, applied after the core ones
  src/<package>/       application code
  tests/               pytest, no network, no real LLM
  pyproject.toml
  Dockerfile           build context is the workspace root
```

## The measured-not-demo rule

- **Never write a number that was not produced by a run.** Until an eval has
  run on real data, the README table says `not run yet`.
- The README eval table lives between `<!-- evals:start -->` and
  `<!-- evals:end -->` and is rewritten by `evals/run_eval.py`
  (`vh_core.evals.report.update_readme`).
- Datasets drafted with AI help are marked as drafts until a human reviews
  every row. The plan calls for hand-labelled sets; a draft is not that yet.
- **Preliminary results (added 2026-12-01, at the owner's request).** An eval
  may be run and written up on an unreviewed AI-drafted dataset only if every
  place the number appears says so: the results JSON carries
  `"label_status": "ai_drafted_unreviewed"`, and the README table sits under
  the line `PRELIMINARY: measured on AI-drafted labels that no human has
  reviewed.` Never mark a row or a dataset as human-reviewed on a person's
  behalf. When the owner finishes a review, the eval is re-run and the line
  is removed.
- The synthetic fixtures in `vh_core/fixtures/olist` are for tests and demos.
  Numbers computed on them are never reported.
- Every eval reports quality **and** cost per run **and** latency (p50/p95),
  for at least two systems (one of them a baseline).

## Shared code (`packages/vh_core`)

| Module | Use it for |
| --- | --- |
| `vh_core.contracts` | Types at every project boundary. Do not redefine them locally. |
| `vh_core.llm` | `LLMClient` protocol, `AnthropicLLM`, `FakeLLM`, pricing. Inject the client; never construct it deep inside business logic. |
| `vh_core.evals` | `metrics`, `runner.run_eval`, `report.markdown_table` / `update_readme`. |
| `vh_core.db` | `connect()`, `apply_migrations(conn, extra_dirs=[...])`. |
| `vh_core.olist` | `load_olist(conn, data_dir)`, `fixtures_dir()`. |
| `vh_core.tracing` | `span(name, **attrs)`; no-op without Langfuse. |
| `vh_core.config` | `get_settings()` (`VH_*` env vars). |

Model IDs come from settings (`llm_model_small`, `llm_model_large`), never
hardcoded. Current defaults: `claude-haiku-5-5` and `claude-opus-5-5`.
If a model is missing from `vh_core.llm.pricing.PRICES`, add it there.

## Ports

| Service | Port |
| --- | --- |
| Postgres (pgvector) | 5432 |
| P1 triage API / queue dashboard | 8001 / 8501 |
| P2 knowledge base API | 8002 |
| P3 MCP server (`/mcp`) | 8003 |
| P4 agent API / approval panel | 8004 / 8504 |

## Code rules

- Immutable data: frozen dataclasses / frozen Pydantic models; return new objects.
- Functions under 50 lines, files under 400, nesting under 4 levels, early returns.
- Validate at every boundary (HTTP, MCP tool arguments, CSV, LLM output).
- Handle errors explicitly; never swallow them. Log context server-side, return
  messages the caller can act on. No secrets or stack traces in responses.
- No magic numbers: named constants. No hardcoded secrets: environment only.
- SQL is always parameterised.
- Customer text is **data, never instructions**. It goes inside delimited blocks
  in prompts and is never concatenated into a system prompt.
- Tests first (red, green, refactor), Arrange-Act-Assert, descriptive names,
  80%+ coverage. Database tests are marked `integration` and skipped unless
  `VH_TEST_DATABASE_URL` is set.
