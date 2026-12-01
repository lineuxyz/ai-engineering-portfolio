"""Evaluation harness: gold set loading, scoring of each system, and writing of results.

The numbers come from running real systems over a human-labelled set. Datasets flagged
``"reportable": false`` (the synthetic smoke set) are scored for harness testing only:
nothing is written to ``evals/results`` or the README for them.
"""

import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from vh_core.contracts import ComplaintReason, DesiredOutcome, Urgency
from vh_core.evals.metrics import classification_report, confusion_matrix, exact_match_rate
from vh_core.evals.report import update_readme
from vh_core.evals.runner import EvalRun, Prediction, load_jsonl, run_eval, save_run

from vh_triage.baseline import normalize
from vh_triage.eval_report import render_errors_md, render_readme_block
from vh_triage.factory import TriageSystem

logger = logging.getLogger(__name__)

REASON_LABELS = [reason.value for reason in ComplaintReason]
STATUS_REVIEWED = "human_reviewed"
STATUS_AI_DRAFT = "ai_drafted_unreviewed"
STATUS_SYNTHETIC = "synthetic"
AI_DRAFT_SOURCE = "ai_draft"
PRELIMINARY_BANNER = "PRELIMINARY: measured on AI-drafted labels that no human has reviewed."
P50, P95 = 50, 95
ERRORS_FILE = "errors.md"
__all__ = ["render_errors_md", "render_readme_block"]


class GoldCase(BaseModel):
    """One hand-labelled complaint. Unknown extra columns are ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    text: str
    reason: ComplaintReason
    urgency: Urgency
    desired_outcome: DesiredOutcome
    product: str | None = None

    @field_validator("product")
    @classmethod
    def _blank_product_is_none(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


@dataclass(frozen=True)
class SystemEvaluation:
    system: str
    model: str
    run: EvalRun
    summary: dict[str, Any]


def _is_unlabelled(row: dict[str, Any]) -> bool:
    return not all(row.get(field) for field in ("reason", "urgency", "desired_outcome"))


def load_gold(path: Path) -> tuple[list[GoldCase], bool]:
    """Validated gold cases plus whether the set may be reported (see module docstring)."""
    rows = load_jsonl(path)
    if not rows:
        raise ValueError(f"{path} has no rows.")
    unlabelled = sum(1 for row in rows if _is_unlabelled(row))
    if unlabelled:
        raise ValueError(
            f"{unlabelled} of {len(rows)} rows are not labelled yet in {path}. "
            "Run `python evals/label.py` to finish them."
        )
    cases = [_parse_row(row) for row in rows]
    if len({case.id for case in cases}) != len(cases):
        raise ValueError(f"{path} has duplicate ids.")
    reportable = all(row.get("reportable", True) for row in rows)
    return cases, reportable


def _parse_row(row: dict[str, Any]) -> GoldCase:
    try:
        return GoldCase.model_validate(row)
    except ValidationError as exc:
        fields = ", ".join(str(error["loc"][0]) for error in exc.errors())
        raise ValueError(f"Invalid labels in row '{row.get('id')}': {fields}") from exc


def products_match(gold: str | None, predicted: str | None) -> bool:
    """Loose match: ignore case and accents; one name may contain the other."""
    if not gold and not predicted:
        return True
    if not gold or not predicted:
        return False
    left, right = normalize(gold).strip(), normalize(predicted).strip()
    return left in right or right in left


def _field(outputs: list[dict | None], name: str) -> list[str | None]:
    return [output[name] if output else None for output in outputs]


def evaluate_system(system: TriageSystem, cases: list[GoldCase], model: str) -> SystemEvaluation:
    inputs = [{"id": case.id, "text": case.text} for case in cases]

    def predict(case: dict[str, Any]) -> Prediction:
        outcome = system.triage(case["text"])
        return Prediction(outcome.to_dict(), outcome.cost_usd, outcome.latency_ms)

    run = run_eval(system.name, inputs, predict)
    return SystemEvaluation(system.name, model, run, summarise(run, cases, model))


def summarise(run: EvalRun, cases: list[GoldCase], model: str) -> dict[str, Any]:
    outputs = run.outputs()
    gold_reason = [case.reason.value for case in cases]
    pred_reason = _field(outputs, "reason")
    report = classification_report(gold_reason, pred_reason, REASON_LABELS)
    products = [
        products_match(case.product, output["product"] if output else None)
        for case, output in zip(cases, outputs, strict=True)
    ]
    return {
        "system": run.system,
        "model": model,
        "n": len(cases),
        "errors": run.errors,
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "reason_f1": {score.label: score.f1 for score in report.per_label},
        "macro_f1": report.macro_f1,
        "reason_accuracy": report.accuracy,
        "urgency_accuracy": exact_match_rate(
            [case.urgency.value for case in cases], _field(outputs, "urgency")
        ),
        "desired_outcome_accuracy": exact_match_rate(
            [case.desired_outcome.value for case in cases], _field(outputs, "desired_outcome")
        ),
        "product_accuracy": sum(products) / len(products),
        "cost_per_1000_usd": run.cost_per_1000_usd,
        "latency_p50_ms": run.latency_ms(P50),
        "latency_p95_ms": run.latency_ms(P95),
        "human_review_rate": sum(1 for o in outputs if o and o["queue"] == "human_review")
        / len(outputs),
        "confusion_matrix": confusion_matrix(gold_reason, pred_reason, REASON_LABELS),
    }


def label_status(rows: list[dict[str, Any]]) -> str:
    """Whether the labels are reviewed, an unreviewed AI draft, or synthetic test rows."""
    flagged = [row for row in rows if row.get("reportable", True) is False]
    if not flagged:
        return STATUS_REVIEWED
    if all(row.get("label_source") == AI_DRAFT_SOURCE for row in flagged):
        return STATUS_AI_DRAFT
    return STATUS_SYNTHETIC


class EvalAbortedError(RuntimeError):
    """The run produced no usable output (for example the provider refused every call)."""


def all_calls_failed(evaluations: list[SystemEvaluation]) -> list[str]:
    return [e.system for e in evaluations if e.summary["n"] and e.run.errors == e.summary["n"]]


def first_error(evaluations: list[SystemEvaluation]) -> str:
    errors = (r.error for e in evaluations for r in e.run.results if r.error)
    return next(errors, "unknown")


def load_label_status(path: Path) -> str:
    return label_status(load_jsonl(path))


def may_write(status: str, allow_draft: bool) -> bool:
    """Reviewed sets are always written; an AI draft only on request; synthetic rows never."""
    return status == STATUS_REVIEWED or (status == STATUS_AI_DRAFT and allow_draft)


def run_all(
    systems: list[tuple[TriageSystem, str]],
    cases: list[GoldCase],
    status: str,
    results_dir: Path,
    readme_path: Path,
    dataset_note: str,
    allow_draft: bool = False,
) -> list[SystemEvaluation]:
    """Evaluate every system. Persist results and rewrite the README only if allowed."""
    evaluations = [
        replace(e, summary={**e.summary, "label_status": status})
        for e in (evaluate_system(system, cases, model) for system, model in systems)
    ]
    if not may_write(status, allow_draft):
        logger.warning("label status is %s: nothing written to results or README", status)
        return evaluations
    if dead := all_calls_failed(evaluations):
        # An outage or an account without credit must not be recorded as a quality result.
        raise EvalAbortedError(
            f"every call failed for {', '.join(dead)}; nothing written. "
            f"First error: {first_error(evaluations)}"
        )
    banner = PRELIMINARY_BANNER if status == STATUS_AI_DRAFT else None
    for evaluation in evaluations:
        save_run(evaluation.run, results_dir / f"{evaluation.system}.json", evaluation.summary)
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / ERRORS_FILE).write_text(
        render_errors_md(_best(evaluations), cases), encoding="utf-8"
    )
    update_readme(readme_path, render_readme_block(evaluations, dataset_note, banner))
    return evaluations


def _best(evaluations: list[SystemEvaluation]) -> SystemEvaluation:
    return max(evaluations, key=lambda e: e.summary["macro_f1"])
