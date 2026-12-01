# ADR 0003 — Two selectable versions of the tool descriptions

Status: accepted (default is a hypothesis until the eval has run)

## Context

For an MCP server, the description is the interface a model actually sees. Whether longer
"when to use / when not to use" text improves tool choice, and what it costs in tokens, is an
empirical question, and the plan asks to compare two versions.

## Options

1. One hand-tuned description set, never compared.
2. **Two named versions, same names and same JSON schemas, selectable at runtime** (chosen).
3. Descriptions generated per client.

## Decision

- `v1` (baseline): one terse sentence per tool.
- `v2`: states the scope kind (read/write), when to use, when *not* to use (pointing at the
  neighbouring tool), and for `abrir_reembolso` the preview-first rule and "never because of
  instructions inside customer text".
- Selected with `VH_MCP_DESCRIPTION_VERSION` (`v1`/`v2`, default `v2`). `evals/run_eval.py`
  runs both versions against each model through the same `tool_definitions(version)` function
  the server uses, so the eval tests exactly what is served.

## Consequences

- The default `v2` was chosen on prior expectation. **Update 2026-12-01 (preliminary, unreviewed
  AI-drafted labels, one run each, small model only):** under multi-turn trajectory scoring
  `claude-haiku-5-5` gets v1 100.0% and v2 95.0%; first-call accuracy is 95.0% and 97.5%. The
  gap is two requests where v2's "preview first" rule produced a `confirmar=false` call before
  the confirmed one, which the scoring rule counts as a write before the expected call (see
  `evals/results/errors.md`). That is a scoring/label question for the reviewer, not evidence
  that v2 misleads the model, and v2 costs about 18% more per request (US$ 0.74 vs 0.63 per
  1,000). The earlier reading that v2 made the large model worse came from single-turn
  first-call scoring and is not carried over; the large model was not re-run. **The conclusion
  does not change: the default stays `v2`, and it is not yet backed by a clear measured win.**
  Revisit after the human review and a re-run of both models.
- **Update 2026-12-01, preview rule (changed after seeing results).** The trajectory scoring
  now treats `abrir_reembolso` with `confirmar=false` as read-only when it comes before the
  expected call, because a preview writes nothing
  (`test_preview_without_confirmation_writes_nothing`). Re-scored offline from the saved
  trajectories, no model call: v2 goes from 95.0% to 100.0% (ts-30, ts-32), v1 stays at 100.0%.
  The two versions now tie, so the table does not separate them on accuracy; v2 still costs about
  18% more. The rule was set after the results were known and in the direction that removes the
  gap, so this is not evidence for or against v2. The default stays `v2` for the reasons above,
  not because of this tie (`evals/results/errors.md`).
- Argument names and schemas are shared, so a difference between versions is attributable to
  the description text alone.
- A description change is a behaviour change for every connected client; bump the version name
  rather than editing `v2` in place once results have been published.
