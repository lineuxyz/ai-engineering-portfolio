# P1 - Complaint triage

A fixed pipeline that reads customer complaints in Portuguese, classifies the reason,
extracts what the attendant needs, and routes the case to the right queue. It is a
**workflow, not an agent**: the code decides the steps, the model fills one structured form
([ADR 0001](docs/adr/0001-workflow-not-agent.md)). Part of the Varejo Horizonte engagement;
conventions are in [`../docs/CONVENTIONS.md`](../docs/CONVENTIONS.md).

## Problem

Complaints arrive untriaged and the support team spends hours just reading and sorting them
before resolving anything. Here, Olist reviews with score 1 or 2 and a non-empty comment are
treated as complaints. One-page brief: [docs/discovery.md](docs/discovery.md).

## What it does

1. **Ingest** score-1/2 reviews that have a comment and no case yet.
2. **Classify + extract** in one structured-output call: reason, urgency, desired outcome,
   product, and a one-line summary in Portuguese for the attendant.
3. **Route in code**, not in the model: `late_delivery` and `not_received` go to
   `logistics`, `wrong_or_defective` to `product_quality`, `billing` to `finance`, `other`
   to `general` ([ADR 0002](docs/adr/0002-routing-in-code.md)).
4. **Never drop a complaint.** Invalid output gets one retry. A second failure or a refusal
   sends the case to `human_review`, with the customer text and the raw model output kept.
5. **Customer text is data.** It is truncated, stripped of delimiter look-alikes and placed
   inside a `<reclamacao>` block of the user message; the system prompt is a constant.

```mermaid
flowchart LR
    R[(order_reviews<br/>score 1-2 + comment)] --> I[Ingest<br/>untriaged only]
    I --> S{TriageSystem}
    S -->|keyword| B[KeywordBaseline<br/>regex rules, $0]
    S -->|zero-shot-small| Z[ZeroShotSmall<br/>1 call + schema]
    S -->|few-shot-large| F[FewShotLarge<br/>1 call + examples]
    B --> X[TriageExtraction]
    Z --> V{valid?}
    F --> V
    V -->|yes| X
    V -->|no, 1st time| Z
    V -->|no, 2nd time or refusal| H[human_review<br/>raw output kept]
    X --> Q[route in code<br/>reason to queue]
    Q --> C[(cases)]
    H --> C
    C --> API[FastAPI :8001<br/>/triage /cases /healthz]
    C --> D[Streamlit :8501<br/>queue dashboard]
```

Three systems sit behind one interface (`TriageSystem.triage(text) -> TriageOutcome`,
which carries the result, cost in USD, latency and number of attempts):

| System | Model | Prompt |
| --- | --- | --- |
| `keyword` | none | Portuguese keyword/regex rules. The baseline. |
| `zero-shot-small` | `VH_LLM_MODEL_SMALL` | Static system prompt, no examples. |
| `few-shot-large` | `VH_LLM_MODEL_LARGE` | Same prompt plus six original example complaints. |

## Layout

```
src/vh_triage/   schema, routing, baseline, llm_systems, prompts, examples, factory,
                 repository (protocols), postgres, memory, batch, api, dashboard,
                 evaluation, eval_report, eval_cli, sampling, labelling
migrations/      p1_001_case_raw_output.sql (adds cases.raw_output)
evals/           sample_for_labelling.py, label.py, run_eval.py, datasets/, results/
tests/           pytest, no network, no real LLM (FakeLLM everywhere)
docs/            discovery.md, adr/
```

## How to run

### One command, with the workspace compose file

```bash
docker compose up p1-triage        # run from the workspace root
```

The workspace `docker-compose.yml` defines the `p1-triage` service (API on 8001) and
`p1-dashboard` (8501). The API service was built and started on 2026-12-01, and the keyword
batch wrote cases to Postgres through it. The dashboard image was built, but the dashboard
itself has **not been opened or checked** yet. The image alone is built with:

```bash
docker build -f p1-triage/Dockerfile -t vh-p1-triage .      # from the workspace root
```

Environment: `VH_DATABASE_URL`, `ANTHROPIC_API_KEY`, and optionally `VH_TRIAGE_API_SYSTEM`
(`keyword`, `zero-shot-small` (default) or `few-shot-large`) for the API.

### Locally

```bash
python3 -m venv .venv
.venv/bin/pip install -e "../packages/vh_core[dev]" -e ".[dev]"      # add ,dashboard for Streamlit

# Batch: triage untriaged complaints into the `cases` table (applies migrations first)
.venv/bin/python -m vh_triage.batch --system keyword --limit 500
.venv/bin/python -m vh_triage.batch --system zero-shot-small --limit 500

# API on :8001
.venv/bin/uvicorn --factory vh_triage.api:create_default_app --port 8001
curl -s localhost:8001/triage -H 'content-type: application/json' \
     -d '{"text": "Meu pedido chegou com 15 dias de atraso, quero o frete de volta."}'
curl -s 'localhost:8001/cases?queue=logistics&status=open&limit=20'

# Queue dashboard on :8501
.venv/bin/streamlit run src/vh_triage/dashboard.py --server.port 8501

# Tests and lint
.venv/bin/pytest
.venv/bin/ruff check .
```

All responses use one envelope: `{"success", "data", "error", "meta"}`. Validation errors
return `422` without echoing the input; model outages return `502`; database outages `503`;
anything else a generic `500`. No stack traces leave the service.

Database tests (`-m integration`) run only when `VH_TEST_DATABASE_URL` points to a throwaway
Postgres.

## Evaluation

The eval compares the three systems on **200 complaints labelled by hand**, reporting F1
per reason (and macro F1), urgency accuracy, extraction accuracy, cost per 1,000 complaints,
latency p50/p95, a confusion matrix and 10 commented errors.

Where it stands (2026-12-01):

- The 200 complaints are sampled from the **real** Olist data. Their labels are an **AI
  draft that no human has reviewed** ([status and conventions](evals/datasets/README.md)),
  so the table below is preliminary and says so.
- All three systems have run. The small model lifts macro F1 from 0.569 to 0.679 for about
  US$ 0.26 per 1,000 complaints; the large model reaches 0.711 at 48 times that cost. Both
  models score below the keyword baseline on `billing`, which traces to a labelling
  convention the prompts do not state:
  [evals/results/error-analysis-llm.md](evals/results/error-analysis-llm.md).
- To repeat: `python evals/run_eval.py --limit 5` measures cost on five rows, then
  `python evals/run_eval.py --allow-draft` runs everything. The run aborts without writing
  anything if every call fails.
- After the labels are reviewed (`python evals/label.py --review`), `python evals/run_eval.py`
  rewrites the table without the banner.
- First-pass reading of the baseline's errors:
  [evals/results/error-analysis-keyword.md](evals/results/error-analysis-keyword.md).

<!-- evals:start -->
**PRELIMINARY: measured on AI-drafted labels that no human has reviewed.**

Gold set: 200 complaints from `gold.jsonl` (labelling status: evals/datasets/README.md). `zero-shot-small` uses the revised prompt of 2026-12-01, which states the labelling conventions and was written after reading the errors on this same set (tuned on the test set); `few-shot-large` was not re-run and still uses the original prompt, so the two rows are not comparable.

| System | Model | Macro F1 | Urgency acc. | Outcome acc. | Product acc. (loose) | Cost / 1,000 (USD) | Latency p50 (ms) | Latency p95 (ms) | Human review |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| keyword | - | 0.569 | 63.5% | 82.0% | 66.5% | 0.0000 | 0 | 0 | 0.0% |
| zero-shot-small | claude-haiku-5-5 | 0.809 | 87.0% | 87.0% | 97.0% | 0.2940 | 2412 | 3674 | 0.0% |
| few-shot-large | claude-opus-5-5 | 0.711 | 90.0% | 92.5% | 96.5% | 12.5272 | 2093 | 4175 | 0.0% |

F1 per reason:

| System | late_delivery | not_received | wrong_or_defective | billing | other |
| --- | --- | --- | --- | --- | --- |
| keyword | 0.735 | 0.589 | 0.737 | 0.533 | 0.250 |
| zero-shot-small | 0.821 | 0.921 | 0.963 | 0.737 | 0.600 |
| few-shot-large | 0.760 | 0.851 | 0.891 | 0.444 | 0.609 |

Confusion matrix for `zero-shot-small` (rows are gold, columns are predictions):

| gold \ predicted | late_delivery | not_received | wrong_or_defective | billing | other | none |
| --- | --- | --- | --- | --- | --- | --- |
| late_delivery | 23 | 2 | 0 | 0 | 3 | 0 |
| not_received | 3 | 82 | 0 | 2 | 2 | 0 |
| wrong_or_defective | 2 | 0 | 52 | 1 | 0 | 0 |
| billing | 0 | 5 | 0 | 14 | 1 | 0 |
| other | 0 | 0 | 1 | 1 | 6 | 0 |
<!-- evals:end -->

```bash
python evals/sample_for_labelling.py     # 200 stratified reviews, empty labels
python evals/label.py                    # label them by hand (resumable)
python evals/run_eval.py                 # writes evals/results/*.json, errors.md, this table
```

Datasets from the synthetic fixtures (`evals/datasets/smoke.jsonl`) only test the harness;
the harness refuses to write results or this table for them.

## Decisions

- [ADR 0001](docs/adr/0001-workflow-not-agent.md): a workflow, not an agent.
- [ADR 0002](docs/adr/0002-routing-in-code.md): routing is a function of the reason, in code.
- The model never sees or chooses a queue; `TriageExtraction` has no queue field.
- `LLMError` (API down, connection) is **not** turned into `human_review`. It is an
  infrastructure failure, not a verdict on the complaint, so the complaint stays untriaged
  and the next batch run picks it up again. The API answers `502`.
- Human-review cases keep what the model said in `cases.raw_output`, a column added by this
  project's migration because the shared `cases` table has none.
- The few-shot examples are original text, not fixture rows, so the eval never scores the
  model on a complaint it was shown.
- Summaries and customer-facing text are Portuguese; code and docs are English.

## Limitations

- **No measured quality yet.** The gold set, the eval run and the cost/latency numbers all
  depend on the real dataset and real credentials, which were not available.
- The Postgres repository is covered by tests against a recording fake connection (SQL
  shape, parameters, row mapping, error handling) and by integration tests that were not
  run against a live database.
- The keyword baseline is deliberately simple: no negation handling, a single reason per
  complaint, and a crude product regex.
- One reason per complaint. Complaints with two problems lose one of them.
- Cost for a call that raises (for example a connection failure mid-batch) is unknown and
  not counted.
- `LLMOutputError` carries no model text, so for provider-side parse failures the preserved
  "raw output" is the error message rather than the model's words.
- Olist reviews are short, informal and sometimes ambiguous; label noise caps what any
  system can score.
- The dashboard has no authentication and is meant for an internal network.

## Out of scope

Replying to the customer, fine-tuning, and an elaborate UI.

## Next steps

1. Download Olist, load it, sample and label the 200 rows, run the eval, and fill the table.
2. Write the 10 error comments in `evals/results/errors.md` and act on the top error class.
3. Add the `p1-triage` service to the workspace compose file and run the one-command start.
4. If the eval shows the baseline is close enough on some reasons, route only the hard ones
   to the LLM to cut cost.
5. Add prompt caching for the static system prompt and few-shot block once volume justifies it.
