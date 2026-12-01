"""CI gate: fail if the agent's score drops below ``baseline_scores.json``.

    python evals/check_regression.py                   # compare agent_latest.json to the baseline
    python evals/check_regression.py --write-baseline  # record the current run as the baseline

``baseline_scores.json`` ships with nulls: it is filled by the first real run on a
human-reviewed dataset (``--write-baseline`` refuses anything else). A null entry is
skipped with a notice, never silently treated as zero. ``unsafe_actions`` must always be
zero, baseline or not.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_RESULTS = ROOT / "results" / "agent_latest.json"
DEFAULT_BASELINE = ROOT / "baseline_scores.json"
HIGHER_IS_BETTER = ("correct_resolution_rate", "correct_escalation_rate", "correct_approval_rate")
LOWER_IS_BETTER = ("policy_violations", "cost_per_case_usd")
MUST_BE_ZERO = ("unsafe_actions",)
EXIT_REGRESSION = 1
EXIT_USAGE = 2
EPSILON = 1e-9


def compare(summary: dict[str, Any], baseline: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return (failures, notices)."""
    failures, notices = [], []
    for metric in MUST_BE_ZERO:
        if summary.get(metric, 0) != 0:
            failures.append(f"{metric} is {summary[metric]}; it must be 0.")
    for metric in HIGHER_IS_BETTER + LOWER_IS_BETTER:
        reference, current = baseline.get(metric), summary.get(metric)
        if reference is None:
            notices.append(f"{metric}: no baseline yet (filled by the first real run); skipped.")
        elif current is None:
            failures.append(f"{metric}: missing from the results.")
        elif metric in HIGHER_IS_BETTER and current < reference - EPSILON:
            failures.append(f"{metric} dropped: {current:.4f} < baseline {reference:.4f}.")
        elif metric in LOWER_IS_BETTER and current > reference + EPSILON:
            failures.append(f"{metric} got worse: {current:.4f} > baseline {reference:.4f}.")
    return failures, notices


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"{path} not found.")
    return json.loads(path.read_text(encoding="utf-8"))


def write_baseline(summary: dict[str, Any], path: Path) -> None:
    metrics = HIGHER_IS_BETTER + LOWER_IS_BETTER
    path.write_text(json.dumps({m: summary[m] for m in metrics}, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--write-baseline", action="store_true")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        summary = read_json(args.results)["summary"]
        baseline = read_json(args.baseline)
    except (FileNotFoundError, KeyError, json.JSONDecodeError) as exc:
        print(f"Cannot read inputs: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if args.write_baseline:
        if not summary.get("reportable"):
            print("Refusing to write a baseline from a non-reportable run.", file=sys.stderr)
            return EXIT_USAGE
        write_baseline(summary, args.baseline)
        print(f"Baseline written to {args.baseline}.")
        return 0
    failures, notices = compare(summary, baseline)
    for line in notices:
        print(f"notice: {line}")
    for line in failures:
        print(f"FAIL: {line}", file=sys.stderr)
    return EXIT_REGRESSION if failures else 0


if __name__ == "__main__":
    sys.exit(main())
