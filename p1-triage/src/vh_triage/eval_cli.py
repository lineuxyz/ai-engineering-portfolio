"""Command-line entry points behind ``evals/*.py`` (the scripts there are one-line wrappers)."""

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from vh_core.config import get_settings

from vh_triage.evaluation import (
    PRELIMINARY_BANNER,
    STATUS_AI_DRAFT,
    STATUS_SYNTHETIC,
    EvalAbortedError,
    SystemEvaluation,
    load_gold,
    load_label_status,
    may_write,
    run_all,
)
from vh_triage.factory import SYSTEM_NAMES, TriageSystem, build_system
from vh_triage.labelling import label_file
from vh_triage.llm_systems import FEW_SHOT_NAME, ZERO_SHOT_NAME
from vh_triage.prelabel_review import PrelabelError, apply_prelabel_file, review_file
from vh_triage.repository import ComplaintSource
from vh_triage.sampling import (
    DEFAULT_SAMPLE_SIZE,
    DEFAULT_SEED,
    stratified_sample,
    to_label_rows,
    write_sample,
)

logger = logging.getLogger(__name__)

EVALS_DIR = Path(__file__).resolve().parents[2] / "evals"
PROJECT_DIR = EVALS_DIR.parent
DEFAULT_GOLD = EVALS_DIR / "datasets" / "gold.jsonl"
DEFAULT_RESULTS = EVALS_DIR / "results"
DEFAULT_README = PROJECT_DIR / "README.md"
DATASET_HELP = "evals/datasets/README.md"
EXIT_OK, EXIT_ERROR = 0, 1

SystemsFactory = Callable[[list[str]], list[tuple[TriageSystem, str]]]
SourceFactory = Callable[[], ComplaintSource]


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return EXIT_ERROR


def _postgres_source() -> ComplaintSource:
    from vh_core.db import connect

    from vh_triage.postgres import PostgresComplaintSource

    return PostgresComplaintSource(connect)


def sample_main(
    argv: Sequence[str] | None = None, source_factory: SourceFactory = _postgres_source
) -> int:
    parser = argparse.ArgumentParser(description="Draw the stratified sample to label by hand.")
    parser.add_argument("--n", type=int, default=DEFAULT_SAMPLE_SIZE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--force", action="store_true", help="overwrite an existing file")
    args = parser.parse_args(argv)
    pool = source_factory().fetch_pool()
    if not pool:
        return _fail("No score-1/2 reviews with a comment found. Load the Olist data first.")
    sample = stratified_sample(pool, args.n, args.seed)
    try:
        write_sample(to_label_rows(sample), args.out, force=args.force)
    except FileExistsError as exc:
        return _fail(str(exc))
    print(f"Wrote {len(sample)} complaints to {args.out}. Label them with evals/label.py.")
    return EXIT_OK


def label_main(argv: Sequence[str] | None = None, ask=input, say=print) -> int:
    parser = argparse.ArgumentParser(description="Label the sampled complaints by hand.")
    parser.add_argument("--file", type=Path, default=DEFAULT_GOLD)
    parser.add_argument(
        "--prelabels", type=Path, help="Fill an unlabelled file with AI-drafted labels (TSV)."
    )
    parser.add_argument(
        "--review", action="store_true", help="Accept or correct drafted labels, row by row."
    )
    args = parser.parse_args(argv)
    if not args.file.exists():
        return _fail(f"{args.file} not found. Create it with evals/sample_for_labelling.py.")
    if args.prelabels is not None:
        try:
            count = apply_prelabel_file(args.file, args.prelabels)
        except (PrelabelError, OSError) as exc:
            return _fail(f"Could not apply {args.prelabels}: {exc}")
        say(f"Applied {count} AI draft labels. Review them with --review before any eval.")
        return EXIT_OK
    if args.review:
        done = review_file(args.file, ask=ask, say=say)
        say(f"Reviewed {done} complaint(s) in this session.")
        return EXIT_OK
    done = label_file(args.file, ask=ask, say=say)
    say(f"Labelled {done} complaint(s) in this session.")
    return EXIT_OK


def _default_systems(names: list[str]) -> list[tuple[TriageSystem, str]]:
    from vh_core.llm.factory import build_llm

    settings = get_settings()
    models = {ZERO_SHOT_NAME: settings.llm_model_small, FEW_SHOT_NAME: settings.llm_model_large}
    llm = build_llm(settings) if any(name in models for name in names) else None
    return [(build_system(name, llm, settings), models.get(name, "-")) for name in names]


def _print_summary(evaluations: list[SystemEvaluation], written: bool, status: str) -> None:
    if not written:
        print(
            "NOT REPORTABLE: this set has synthetic rows or AI-drafted labels nobody reviewed. "
            "Numbers below test the harness only."
        )
    elif status == STATUS_AI_DRAFT:
        print(PRELIMINARY_BANNER)
    for e in evaluations:
        s = e.summary
        print(
            f"{s['system']}: macro_f1={s['macro_f1']:.3f} urgency={s['urgency_accuracy']:.3f} "
            f"outcome={s['desired_outcome_accuracy']:.3f} product={s['product_accuracy']:.3f} "
            f"usd_per_1000={s['cost_per_1000_usd']:.4f} p50={s['latency_p50_ms']:.0f}ms "
            f"p95={s['latency_p95_ms']:.0f}ms errors={s['errors']}"
        )


def run_eval_main(
    argv: Sequence[str] | None = None, systems_factory: SystemsFactory = _default_systems
) -> int:
    parser = argparse.ArgumentParser(description="Run the three triage systems over the gold set.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--systems", default=",".join(SYSTEM_NAMES))
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--readme", type=Path, default=DEFAULT_README)
    parser.add_argument(
        "--allow-draft",
        action="store_true",
        help="Write PRELIMINARY results for a set whose labels are an unreviewed AI draft.",
    )
    parser.add_argument(
        "--limit", type=int, default=0, help="Score only the first N rows; writes nothing."
    )
    args = parser.parse_args(argv)
    try:
        cases, _ = load_gold(args.dataset)
        status = load_label_status(args.dataset)
    except FileNotFoundError:
        return _fail(f"{args.dataset} not found. See {DATASET_HELP} to create and label it.")
    except ValueError as exc:
        return _fail(str(exc))
    names = [name.strip() for name in args.systems.split(",") if name.strip()]
    unknown = [name for name in names if name not in SYSTEM_NAMES]
    if unknown:
        return _fail(
            f"Unknown system(s): {', '.join(unknown)}. Choose from {', '.join(SYSTEM_NAMES)}."
        )
    note = f"{len(cases)} complaints from `{args.dataset.name}` (labelling status: {DATASET_HELP})"
    if args.limit > 0:
        # A probe to measure cost and latency before a full run: never persisted.
        print(f"PROBE: first {min(args.limit, len(cases))} of {len(cases)} rows; writes nothing.")
        cases, status = cases[: args.limit], STATUS_SYNTHETIC
    try:
        evaluations = run_all(
            systems_factory(names),
            cases,
            status,
            args.results_dir,
            args.readme,
            note,
            allow_draft=args.allow_draft,
        )
    except EvalAbortedError as exc:
        return _fail(str(exc))
    _print_summary(evaluations, may_write(status, args.allow_draft), status)
    return EXIT_OK
