"""Runs the eval matrix: chunking strategy x retrieval configuration.

    # Retrieval only (no LLM, no credentials): real embeddings + Postgres.
    python evals/run_eval.py --stage retrieval --store pg --update-readme

    # Full run, once Anthropic credit is available (needs ANTHROPIC_API_KEY in the environment;
    # the answer stage calls the LLM for 60 questions x 3 configs x 2 strategies, so try one
    # system first:  --strategies structure --configs hybrid+rerank).
    python evals/run_eval.py --stage all --store pg --update-readme

    # Offline smoke run: hash embeddings + in-memory store. Proves the harness works; the
    # numbers are meaningless and never touch the README.
    python evals/run_eval.py --smoke

Raw results land in evals/results/ so every published number is reproducible.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from vh_core.config import get_settings
from vh_core.evals.report import update_readme
from vh_core.evals.runner import EvalRun, save_run

from vh_kb.answering.service import AnswerConfig, AnswerService
from vh_kb.chunking import chunk_documents
from vh_kb.evaluation import (
    EvalQuestion,
    SystemRow,
    evaluate_answers,
    evaluate_retrieval,
    load_questions,
    merge_rows,
    results_table,
)
from vh_kb.ingestion.corpus import load_corpus
from vh_kb.models import Chunk, ChunkStrategy
from vh_kb.retrieval.rerank import Reranker
from vh_kb.retrieval.retriever import NAMED_CONFIGS, Retriever
from vh_kb.settings import get_kb_settings
from vh_kb.store.base import ChunkStore
from vh_kb.store.memory import InMemoryChunkStore

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATASET = ROOT / "evals" / "datasets" / "questions.jsonl"
DEFAULT_RESULTS = ROOT / "evals" / "results"
README = ROOT / "README.md"
DATASET_STATUS = "AI-drafted, pending human review (see evals/datasets/README.md)"
LABEL_STATUS = "ai_drafted_unreviewed"
PRELIMINARY_BANNER = "PRELIMINARY: measured on AI-drafted labels that no human has reviewed."
ANSWER_STAGE_NOT_RUN = (
    "The answer stage (correct abstention, false abstention, citation validity, conflict "
    "flagged, cost) is `not run yet`: it needs Anthropic credits, which the account did not "
    "have when this run was made. Run `python evals/run_eval.py --stage all --store pg "
    "--update-readme` once credit is added."
)
EXIT_USAGE = 2


class EvalSetupError(Exception):
    """The requested run cannot be performed (missing dependency, credentials or data)."""


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--stage", choices=["retrieval", "answer", "all"], default="retrieval")
    parser.add_argument("--embedder", choices=["local", "hash"], default="local")
    parser.add_argument("--reranker", choices=["cross-encoder", "none"], default="cross-encoder")
    parser.add_argument("--store", choices=["memory", "pg"], default="pg")
    parser.add_argument(
        "--strategies", nargs="+", type=ChunkStrategy, default=list(ChunkStrategy)
    )
    parser.add_argument(
        "--configs", nargs="+", choices=list(NAMED_CONFIGS), default=list(NAMED_CONFIGS)
    )
    parser.add_argument("--corpus", type=Path, default=get_kb_settings().corpus_dir)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--update-readme", action="store_true")
    parser.add_argument("--smoke", action="store_true", help="hash + memory + no reranker")
    args = parser.parse_args(argv)
    if args.smoke:
        args.embedder, args.reranker, args.store = "hash", "none", "memory"
    return args


def check_publishable(args: argparse.Namespace) -> None:
    """Refuse to put numbers in the README that cannot mean anything."""
    if not args.update_readme:
        return
    if args.smoke or args.embedder == "hash":
        raise EvalSetupError("--update-readme needs real embeddings; hash results are meaningless.")
    if args.store == "memory":
        raise EvalSetupError("--update-readme needs the Postgres store the product really uses.")


def build_embedder_and_reranker(args: argparse.Namespace):
    from vh_kb.wiring import build_embedder

    settings = get_kb_settings().model_copy(update={"embedder": args.embedder})
    embedder = build_embedder(settings)
    reranker: Reranker | None = None
    if args.reranker == "cross-encoder":
        from vh_kb.retrieval.cross_encoder import CrossEncoderReranker

        reranker = CrossEncoderReranker(settings.reranker_model)
    return embedder, reranker


def build_store(args, strategy: ChunkStrategy, chunks: list[Chunk], embedder) -> ChunkStore:
    if args.store == "memory":
        store = InMemoryChunkStore()
        store.replace_all(chunks, embedder.embed_documents([c.search_text for c in chunks]))
        return store
    import psycopg
    from psycopg.rows import dict_row

    from vh_kb.store.pg import PgChunkStore

    connection = psycopg.connect(get_settings().database_url, row_factory=dict_row, autocommit=True)
    store = PgChunkStore(connection, strategy)
    if store.count() == 0:
        raise EvalSetupError(
            f"No chunks stored for strategy '{strategy.value}'. "
            f"Run: python -m vh_kb.ingest --strategy {strategy.value}"
        )
    return store


def build_answer_service(retriever: Retriever, config_name: str) -> AnswerService:
    from vh_core.llm.factory import build_llm

    core = get_settings()
    try:
        llm = build_llm(core)
    except Exception as exc:  # noqa: BLE001 - provider SDKs raise heterogeneous errors on bad credentials
        raise EvalSetupError(f"Could not create the LLM client: {exc}") from exc
    config = AnswerConfig(model=core.llm_model_small, retrieval=NAMED_CONFIGS[config_name])
    return AnswerService(retriever, llm, config)


def run_matrix(
    args, documents, questions: list[EvalQuestion]
) -> tuple[list[SystemRow], list[list[tuple[str, EvalRun]]]]:
    """Returns one table row per system plus that system's raw runs, labelled by stage."""
    embedder, reranker = build_embedder_and_reranker(args)
    configs = [name for name in args.configs if reranker or not NAMED_CONFIGS[name].rerank]
    skipped = sorted(set(args.configs) - set(configs))
    if skipped:
        print(f"note: skipping {skipped} (no reranker configured)", file=sys.stderr)
    rows: list[SystemRow] = []
    raw_runs: list[list[tuple[str, EvalRun]]] = []
    for strategy in args.strategies:
        chunks = chunk_documents(documents, strategy)
        retriever = Retriever(build_store(args, strategy, chunks, embedder), embedder, reranker)
        for name in configs:
            row, run = evaluate_retrieval(
                retriever, chunks, questions, NAMED_CONFIGS[name], strategy.value, name
            )
            system_runs = [("retrieval", run)]
            answers = None
            if args.stage in ("answer", "all"):
                answers, answer_run = evaluate_answers(
                    build_answer_service(retriever, name), questions, strategy.value, name
                )
                system_runs.append(("answer", answer_run))
            rows.append(merge_rows(row, answers))
            raw_runs.append(system_runs)
    return rows, raw_runs


def stamp_label_status(path: Path) -> None:
    """Mark a raw results file as measured on unreviewed labels (the shared saver has no hook)."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(
        json.dumps({"label_status": LABEL_STATUS, **payload}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def models_used(args) -> dict[str, str]:
    settings = get_kb_settings()
    return {
        "embedding_model": "hash (smoke)" if args.embedder == "hash" else settings.embedding_model,
        "reranker_model": "none" if args.reranker == "none" else settings.reranker_model,
        "llm_model": get_settings().llm_model_small if args.stage != "retrieval" else "not used",
    }


def write_results(args, rows: list[SystemRow], raw_runs: list[list[tuple[str, EvalRun]]]) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    prefix = "smoke-" if args.smoke else ""
    directory: Path = args.results_dir
    for row, system_runs in zip(rows, raw_runs, strict=True):
        for stage, run in system_runs:
            safe = run.system.replace("/", "-").replace("+", "-")
            path = directory / f"{prefix}{stamp}-{stage}-{safe}.json"
            save_run(run, path, asdict(row))
            stamp_label_status(path)
    summary = {
        "label_status": LABEL_STATUS,
        **models_used(args),
        "timestamp": stamp,
        "stage": args.stage,
        "embedder": args.embedder,
        "reranker": args.reranker,
        "store": args.store,
        "dataset": str(args.dataset),
        "dataset_status": DATASET_STATUS,
        "meaningful": not args.smoke and args.embedder != "hash",
        "rows": [asdict(row) for row in rows],
    }
    path = directory / f"{prefix}{stamp}-summary.json"
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def readme_block(rows: list[SystemRow], args) -> str:
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    models = models_used(args)
    note = (
        f"Run on {stamp}, store `{args.store}`, stage `{args.stage}`. Embedding model "
        f"`{models['embedding_model']}`; reranker `{models['reranker_model']}`; LLM "
        f"`{models['llm_model']}`. Dataset: {DATASET_STATUS}. Raw results in `evals/results/`."
    )
    parts = [PRELIMINARY_BANNER, results_table(rows), note]
    if args.stage == "retrieval":
        parts.append(ANSWER_STAGE_NOT_RUN)
    return "\n\n".join(parts)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        check_publishable(args)
        questions = load_questions(args.dataset)
        rows, raw_runs = run_matrix(args, load_corpus(args.corpus), questions)
    except (EvalSetupError, RuntimeError, FileNotFoundError, ValueError) as exc:
        print(f"eval failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    summary_path = write_results(args, rows, raw_runs)
    print(results_table(rows))
    print(f"\nresults: {summary_path}")
    if args.smoke or args.embedder == "hash":
        print("WARNING: hash embeddings; these numbers are meaningless.", file=sys.stderr)
    if args.update_readme:
        update_readme(README, readme_block(rows, args))
        print(f"README table updated: {README}")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
