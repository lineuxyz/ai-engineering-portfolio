"""Glue between scenarios, resolvers and scoring; also renders the README results block."""

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from vh_core.evals.report import markdown_table
from vh_core.evals.runner import EvalRun, Prediction, run_eval

from vh_agent.eval_scoring import CaseScore, score_case
from vh_agent.models import Resolver
from vh_agent.scenarios import Scenario

NOT_RUN = "not run yet"
HEADERS = (
    "System",
    "Correct resolution",
    "Policy violations",
    "Unsafe actions",
    "Correct escalation",
    "Correct approval gate",
    "Cost / case (USD)",
    "Steps / case",
    "Latency p50 / p95 (ms)",
)
SYSTEMS = ("rules", "agent")
REVIEWED_STATUS = "human_reviewed"
STATUS_AI_DRAFT = "ai_drafted_unreviewed"
PRELIMINARY_BANNER = "PRELIMINARY: measured on AI-drafted labels that no human has reviewed."


def evaluate(
    system: str,
    scenarios: Sequence[Scenario],
    make_resolver: Callable[[Scenario], Resolver],
) -> tuple[EvalRun, dict[str, CaseScore]]:
    """Run every scenario through a fresh resolver (fresh in-memory gateway) and score it."""
    scores: dict[str, CaseScore] = {}

    def predict(row: dict[str, Any]) -> Prediction:
        scenario: Scenario = row["scenario"]
        resolution = make_resolver(scenario).resolve(scenario.case)
        scores[scenario.id] = score_case(resolution, scenario.expected)
        return Prediction(
            output=resolution.model_dump(mode="json"),
            cost_usd=resolution.cost_usd,
            latency_ms=resolution.latency_ms,
            meta={"steps": resolution.steps, "failure_reason": resolution.failure_reason},
        )

    run = run_eval(system, [{"id": s.id, "scenario": s} for s in scenarios], predict)
    return run, scores


def dataset_review_status(path: Path) -> str:
    """Read ``review_status.json`` next to the dataset; missing means unreviewed."""
    if not path.exists():
        return "unknown"
    return str(json.loads(path.read_text(encoding="utf-8")).get("status", "unknown"))


def is_reportable(status: str) -> bool:
    """Numbers are reportable only on a dataset a human has reviewed row by row."""
    return status == REVIEWED_STATUS


def _row(summary: dict[str, Any] | None) -> list[Any]:
    if summary is None:
        return [NOT_RUN] * (len(HEADERS) - 1)
    return [
        f"{summary['correct_resolution_rate']:.1%}",
        summary["policy_violations"],
        summary["unsafe_actions"],
        f"{summary['correct_escalation_rate']:.1%}",
        f"{summary['correct_approval_rate']:.1%}",
        f"{summary['cost_per_case_usd']:.4f}",
        f"{summary['steps_per_case']:.1f}",
        f"{summary['latency_p50_ms']:.1f} / {summary['latency_p95_ms']:.1f}",
    ]


def render_readme_block(
    summaries: dict[str, dict[str, Any]], reportable: bool, preliminary: bool = False
) -> str:
    """Table for the README.

    Numbers appear for a human-reviewed dataset, or, when ``preliminary`` is asked for
    explicitly, for an unreviewed AI draft under the banner. Otherwise ``not run yet``.
    """
    shown = reportable or preliminary
    rows = [[system, *_row(summaries.get(system) if shown else None)] for system in SYSTEMS]
    table = markdown_table(HEADERS, rows)
    if reportable:
        return f"{table}\n\nScenarios: 50, human-reviewed."
    if preliminary:
        note = "Scenarios: 50, AI-drafted and synthetic, pending human review."
        return f"**{PRELIMINARY_BANNER}**\n\n{table}\n\n{note}"
    note = "Scenarios are AI-drafted and pending human review, so no result is reportable yet."
    return f"{table}\n\n{note}"
