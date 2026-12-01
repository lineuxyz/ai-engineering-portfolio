"""Calibrates VH_KB_MIN_VECTOR_SCORE from the real score distribution. No LLM needed.

    VH_DATABASE_URL=postgresql://... PYTHONPATH=. python evals/calibrate_threshold.py

Writes evals/results/threshold-calibration.json. The threshold is chosen and evaluated on the
same dataset (see docs/adr/0004-relevance-threshold.md), so it is optimistic by construction.
"""

from __future__ import annotations

import json
from dataclasses import asdict

import psycopg
from psycopg.rows import dict_row
from vh_core.config import get_settings

from evals.run_eval import DEFAULT_DATASET, DEFAULT_RESULTS, LABEL_STATUS
from vh_kb.calibration import ScoredQuestion, choose_threshold, gate_report
from vh_kb.evaluation import load_questions
from vh_kb.models import ChunkStrategy
from vh_kb.retrieval.retriever import DEFAULT_CANDIDATES
from vh_kb.settings import get_kb_settings
from vh_kb.store.pg import PgChunkStore
from vh_kb.wiring import build_embedder

OUTPUT = DEFAULT_RESULTS / "threshold-calibration.json"


def score_questions(store: PgChunkStore, embedder, questions) -> list[ScoredQuestion]:
    scored = []
    for question in questions:
        hits = store.vector_search(embedder.embed_query(question.question), DEFAULT_CANDIDATES)
        best = max(hit.vector_score for hit in hits)
        scored.append(ScoredQuestion(question.id, question.answerable, best))
    return scored


def main() -> int:
    settings = get_kb_settings()
    questions = load_questions(DEFAULT_DATASET)
    embedder = build_embedder(settings)
    connection = psycopg.connect(get_settings().database_url, row_factory=dict_row, autocommit=True)
    strategies = {}
    for strategy in ChunkStrategy:
        scored = score_questions(PgChunkStore(connection, strategy), embedder, questions)
        report = gate_report(scored, choose_threshold(scored))
        strategies[strategy.value] = {
            "report": asdict(report),
            "scores": [asdict(item) for item in sorted(scored, key=lambda s: s.max_vector_score)],
        }
    payload = {
        "label_status": LABEL_STATUS,
        "embedding_model": settings.embedding_model,
        "note": "threshold tuned and evaluated on the same questions",
        "strategies": strategies,
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for name, data in strategies.items():
        print(name, data["report"])
    print(f"results: {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
