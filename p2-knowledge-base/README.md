# P2 · Knowledge base with RAG

An API that answers questions about exchanges, refunds, shipping and warranty for Varejo
Horizonte (a fictional client), **quotes the exact passage of the law or policy it used**, and
says "I don't know" when the knowledge base does not cover the question. The differentiator is
the evaluation, not the chat.

## The problem

Attendants answer from memory, and the store's internal policies sometimes contradict the law
(for example a 3-day withdrawal window where the Consumer Defense Code says 7). Wrong answers
cost refunds, fines and customers. See [docs/discovery.md](docs/discovery.md).

What this project delivers:

- `POST /ask` returns an answer with citations (`vh_core.contracts.AskResponse`).
- Every quote is checked **in code** to be a verbatim substring of the chunk it cites; a
  citation that fails is dropped, and an answer left with no citation becomes an abstention.
- When policy and law diverge, the answer follows the law and `conflict_note` says so.
- An eval harness compares chunking strategies and retrieval configurations on 60 questions.

## Architecture

```mermaid
flowchart LR
    subgraph Ingestion["Ingestion (python -m vh_kb.ingest)"]
        F[PDF / DOCX / HTML / MD / TXT] --> P[Parsers]
        P --> C{Chunking}
        C -->|structure| S1[1 chunk per article / heading]
        C -->|fixed| S2[Sliding window with overlap]
        S1 --> E[Embedder]
        S2 --> E
        E --> DB[(Postgres<br/>pgvector + FTS portuguese)]
    end
    subgraph Query["POST /ask  :8002"]
        Q[AskRequest] --> R[Retriever]
        R -->|vector| DB
        R -->|keyword| DB
        R --> RRF[Reciprocal rank fusion]
        RRF --> RR[Reranker]
        RR --> G{Relevance gate}
        G -->|nothing relevant| A[Abstain, no LLM call]
        G --> L[One LLM call<br/>structured output]
        L --> V[Verify quotes verbatim<br/>law-vs-policy rule]
        V -->|no valid citation| A
        V --> OUT[AskResponse]
    end
```

Code layout (`src/vh_kb`): `ingestion/` (parsers, manifest loader), `chunking.py`,
`embeddings/` (`HashEmbedder`, `LocalEmbedder`), `store/` (`ChunkStore` protocol,
`InMemoryChunkStore`, `PgChunkStore`), `retrieval/` (vector, keyword, hybrid, `Reranker`
protocol), `answering/` (prompt, schema, verification, service), `api.py`, `ingest.py`,
`evaluation.py`.

## Corpus

`corpus/` mixes formats on purpose, like a real client would:

| Document | Kind | Format | Origin |
| --- | --- | --- | --- |
| CDC (Lei 8.078/1990), compiled text | law | TXT | fetched from planalto.gov.br by `scripts/fetch_laws.py` |
| Decreto 7.962/2013 | law | TXT | fetched from planalto.gov.br |
| Política de Troca e Devolução | policy | PDF | synthetic |
| Política de Reembolso | policy | DOCX | synthetic |
| Política de Frete e Entrega | policy | HTML | synthetic |
| Política de Garantia | policy | Markdown | synthetic |
| Perguntas frequentes | faq | TXT | synthetic |

The law is real statute text. The policies are **synthetic and labelled as such** inside each
document; Varejo Horizonte does not exist. Editable policy sources are in `corpus/sources/*.md`;
`scripts/build_corpus.py` renders them into the formats above and writes `corpus/manifest.json`.
`corpus/CONFLICTS.md` lists the deliberate policy-versus-law conflicts, each with verbatim
quotes that a test checks against the corpus.

## How to run

```bash
python3 -m venv .venv
.venv/bin/pip install -e "../packages/vh_core[dev]" -e ".[dev]"      # base + dev (no torch)
.venv/bin/pip install -e ".[models]"                                  # real embeddings + reranker

.venv/bin/python scripts/fetch_laws.py       # download the CDC and Decreto text (once)
.venv/bin/python scripts/build_corpus.py     # render policies, write manifest

# Database: any Postgres with the pgvector extension (e.g. the pgvector/pgvector image), then
export VH_DATABASE_URL=postgresql://vh:vh@localhost:5432/varejo_horizonte
.venv/bin/python -m vh_kb.ingest --strategy structure     # applies migrations/p2_001_kb.sql
.venv/bin/python -m vh_kb.ingest --strategy fixed         # needed for the chunking comparison

export ANTHROPIC_API_KEY=...                  # never commit it
.venv/bin/uvicorn vh_kb.api:create_app --factory --port 8002

curl -s localhost:8002/ask -H 'content-type: application/json' \
  -d '{"question": "Qual o prazo para desistir de uma compra online?"}'
```

Offline checks that need no database, model or credentials:

```bash
.venv/bin/python -m vh_kb.ingest --strategy structure --dry-run   # parse + chunk only
.venv/bin/python evals/run_eval.py --smoke                        # hash embeddings, numbers meaningless
.venv/bin/python -m pytest                                        # tests + coverage
```

Docker (build context is the workspace root, because `vh_core` lives next door):

```bash
docker build -f p2-knowledge-base/Dockerfile -t vh-kb .
```

Settings are environment variables: shared ones use `VH_` (`vh_core.config`), P2 ones use
`VH_KB_` (`src/vh_kb/settings.py`): `STRATEGY`, `EMBEDDER`, `EMBEDDING_MODEL`, `RETRIEVAL`
(`vector` | `hybrid` | `hybrid+rerank` | `hybrid+rerank+law-quota`), `MIN_VECTOR_SCORE`, `CORPUS_DIR`.

## Evaluation

`evals/run_eval.py` runs every chunking strategy against every retrieval configuration on
`evals/datasets/questions.jsonl` (60 questions, 10 unanswerable) and records recall@5, correct
abstention, citation validity, cost and latency p50/p95. Raw per-case results are written to
`evals/results/`. The table below is rewritten by the script after a real run; a metric that no
run has produced says `not run yet`, because no number may appear that a run did not produce.
Latency here is retrieval only (query embedding + search + rerank), per question, on a laptop CPU.

<!-- evals:start -->
PRELIMINARY: measured on AI-drafted labels that no human has reviewed.

| Chunking | Retrieval | recall@5 | correct abstention | false abstention | citation validity | conflict flagged | cost / 1000 q (USD) | p50 ms | p95 ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| structure | vector | 0.880 | 1.000 | 0.149 | 1.000 | 0.667 | 0.376 | 2108.906 | 6418.132 |
| structure | hybrid | 0.840 | 1.000 | 0.140 | 1.000 | 0.500 | 0.421 | 2157.627 | 5318.231 |
| structure | hybrid+rerank | 0.920 | 1.000 | 0.120 | 1.000 | 0.500 | 0.427 | 2334.710 | 5995.145 |
| structure | hybrid+rerank+law-quota | 1.000 | 1.000 | 0.102 | 0.989 | 0.889 | 0.476 | 2405.996 | 6338.559 |
| structure | hybrid+rerank+law-quota, **with one retry** (run `20261201T163202Z`) | 1.000 | 1.000 | 0.020 | 1.000 | 0.900 | 0.509 | 2913.322 | 5811.947 |
| fixed | vector | 0.740 | 1.000 | 0.180 | 0.986 | 0.200 | 0.503 | 2487.808 | 5837.824 |
| fixed | hybrid | 0.740 | 1.000 | 0.146 | 0.986 | 0.300 | 0.481 | 2446.277 | 6576.332 |
| fixed | hybrid+rerank | 0.820 | 1.000 | 0.120 | 0.986 | 0.300 | 0.501 | 2478.650 | 5802.806 |

Run on 2026-12-01, store `pg`, stage `all`. Embedding model `intfloat/multilingual-e5-small`; reranker `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`; LLM `claude-haiku-5-5`. Dataset: AI-drafted, pending human review (see evals/datasets/README.md). Raw results in `evals/results/`.
<!-- evals:end -->

**The "with one retry" row (run `20261201T163202Z`) is the same configuration after an in-code
retry was added: when the model answers without a quote that survives verification, the call is
repeated once with the same context and an explicit instruction to return its quotes. It was
designed from the false abstentions of the 60 questions it is measured on, so it is tuned on the
test set, on labels no human has reviewed; one run, no repeats, answer stage only (US$ 0.031,
8 of 60 questions were retried, 7 recovered). False abstention went from 5 of 49 to 1 of 49
answers, cost per 1,000 questions from US$ 0.476 to 0.509 and latency p50 from 2.41 s to 2.91 s
(noise-sized with one run each). One answer (q045) failed with unparseable model output and is
an error, not an abstention. Details: `evals/results/errors.md`, [ADR 0003](docs/adr/0003-citation-verification-and-abstention.md).**

**The `hybrid+rerank+law-quota` row (run `20261201T160820Z`, added after the six-row run) was
designed by looking at the errors of the same 60 questions it is measured on: it is tuned on the
test set, on labels no human has reviewed.** Treat its gain as a hypothesis to confirm on a
reviewed, held-out set, not as proof ([ADR 0005](docs/adr/0005-law-quota-in-top-k.md)). Read it
with these caveats:

- It ran only for structure chunks and only once (60 LLM calls, US$ 0.029). The other rows were
  not re-run; `evals/run_eval.py --update-readme` rewrites the whole table from the rows of one
  run, so add rows by hand like this one unless all systems are re-run.
- One answer (q009) failed with an unparseable model output and is counted as an error, not as
  a flagged or unflagged conflict. `conflict flagged` 0.889 is 8 of the 9 conflict questions
  that returned an answer; counting q009 as a miss it is 8 of 10. `false abstention` 0.102 is
  5 of 49 answers, for the same reason; the old rows have no errors (6 of 50).
- The row also carries a one-sentence prompt edit (rule 3, "`used` is never empty when
  abstain=false"); the old rows were measured with the earlier prompt. The two changes were
  measured together, so the answer-stage gain cannot be split between them. The retrieval part
  can: recall@5 went from 0.920 to 1.000 in retrieval-only runs, with no LLM involved.
- The latency cell includes the LLM call and differs by noise (p50 2.41 s against 2.33 s); the
  quota adds no model call and no extra reranking.
- The false abstentions did not go away (see `evals/results/errors.md`): five of the six old ones
  are answered now, but four other answerable questions were abstained in this run, all for the
  same reason, a correct answer with no quote.

Status of the pieces behind that table:

- **Dataset**: AI-drafted and pending human review (0 of 60 rows reviewed). The plan calls for
  hand-written references; see [evals/datasets/README.md](evals/datasets/README.md).
- **Retrieval metrics**: measured with the real embedding model, reranker and Postgres. The
  offline harness (`--smoke`, hash embeddings) only proves the code runs; `--update-readme`
  refuses to publish its numbers. Every results JSON carries
  `"label_status": "ai_drafted_unreviewed"`.
- **Answer stage** (correct abstention, citation validity, conflict flagged, cost): measured
  with the real model (`claude-haiku-5-5`), see the table and the notes above. Command:
  `python evals/run_eval.py --stage all --store pg` (`ANTHROPIC_API_KEY` in the environment,
  Postgres ingested with both strategies); try a single system first, e.g.
  `--strategies structure --configs hybrid+rerank`.
- **Relevance gate**: calibrated from retrieval scores, see ADR 0004 and
  `evals/results/threshold-calibration.json`. Tuned on the same 60 questions it is evaluated on.
- **Errors**: [evals/results/errors.md](evals/results/errors.md) lists real retrieval failures
  with a verified cause each.
- Reading the table: structure chunking beats fixed in all three configurations; hybrid without
  rerank is not better than vector alone; the reranker adds about 165 ms (p50, structure) and
  gives the best recall@5. One cell is not stable: a first run of fixed/hybrid gave 0.72 and the
  published run 0.74 (ties in Postgres ranking), so differences of one or two questions (0.02 to
  0.04) are noise. With 50 answerable questions and unreviewed labels, treat gaps below about
  0.05 as unproven.

## Decisions

- [ADR 0001](docs/adr/0001-chunking-and-hybrid-search.md): structure-aware vs fixed chunking, and
  hybrid search with reciprocal rank fusion plus an optional reranker.
- [ADR 0002](docs/adr/0002-embeddings.md): local multilingual embeddings, because Anthropic has no
  embeddings endpoint.
- [ADR 0003](docs/adr/0003-citation-verification-and-abstention.md): quotes verified in code,
  abstention rules, and the law-over-policy conflict rule.
- [ADR 0004](docs/adr/0004-relevance-threshold.md): the relevance gate threshold, calibrated on
  the real score distribution.
- [ADR 0005](docs/adr/0005-law-quota-in-top-k.md): at least one law chunk in the final top 5, and
  what the measurement did and did not show (tuned on the test set).

## Limitations

- **Ragas metrics (faithfulness, answer relevancy, context precision) were not measured.** They
  need an LLM judge, which was unavailable; the table has no columns for them and no stub is
  left in the code. The citation check proves a quote exists in its source, not that it supports
  the answer.
- What did run for real: the embedding model, the cross-encoder, the pgvector and full-text SQL
  (integration tests and the eval, both against Postgres 16 with pgvector), and the Docker image
  build (about 9.9 GB, because the default torch wheel is pulled in; a CPU-only torch would be
  much smaller).
- The relevance gate (`VH_KB_MIN_VECTOR_SCORE`, default 0.85) was fitted on the same 60 questions
  it is evaluated on (ADR 0004). It blocks only 3 to 4 of the 10 unanswerable questions.
- Retrieval ranking is not fully deterministic (ties in Postgres): repeated runs moved one cell
  by 0.02.
- The conflict questions are where retrieval failed most: the store policy outranked the law
  (see `evals/results/errors.md`). The `law-quota` configuration fixes the ranking for all 10
  (recall@5 1.000) but it was designed on those same questions, so it is unproven on new ones.
- About 1 answer in 10 used to be a correct answer the model returned without any quote, which
  the code turned into an abstention. A prompt line did not remove it; one in-code retry did
  in a single run (5 of 49 to 1 of 49), tuned on the same 60 questions, so unproven on new ones.
- The conflict rule is only partly enforced in code. Code cannot detect a divergence by itself;
  it keeps `conflict_note` only when both a law and a policy/FAQ citation survive verification,
  and puts the law citation first. Detecting the divergence is the model's job.
- The dataset is a draft. A model-drafted dataset can share blind spots with the system under test.
- Law text is stored as published, including two spacing glitches inherited from the official
  HTML of the Decreto. Quotes avoid them.
- `valid_from` is stored and returned in chunk metadata but retrieval does not yet filter by
  validity date (the corpus holds one version of each text).
- The API holds a single Postgres connection (serialised by the driver); no pool.
- Only the CDC articles in the compiled text are covered; jurisprudence, consumer-agency rulings
  and state laws are out of scope.

Out of scope on purpose: embedding fine-tuning, multi-tenant isolation, a chat UI.

## Next steps

1. Human review of every dataset row; then freeze the set.
2. Re-run the answer stage for every system after the retry change (only one system was
   re-run): `python evals/run_eval.py --stage all --store pg --update-readme`.
3. Re-fit `VH_KB_MIN_VECTOR_SCORE` on the reviewed set with a held-out part.
4. Add Ragas metrics with an Anthropic judge, from the installed release's API.
5. Confirm the law quota (ADR 0005) and the one-retry rule (ADR 0003) on a reviewed, held-out
   question set.
6. Filter retrieval by `valid_from` once the corpus carries more than one version of a text.
7. Add a connection pool and request tracing (`vh_core.tracing`).
