"""Markdown rendering for eval results (README block and the error-analysis file)."""

from typing import TYPE_CHECKING

from vh_core.contracts import ComplaintReason
from vh_core.evals.report import markdown_table

if TYPE_CHECKING:
    from vh_triage.evaluation import GoldCase, SystemEvaluation

MAX_LISTED_ERRORS = 10
REASONS = [reason.value for reason in ComplaintReason]
BEST_SYSTEM_NOTE = "Errors below come from the system with the highest macro F1."


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _ms(value: float) -> str:
    return f"{value:.0f}"


def _summary_row(evaluation: "SystemEvaluation") -> list[str]:
    s = evaluation.summary
    return [
        s["system"],
        s["model"],
        f"{s['macro_f1']:.3f}",
        _percent(s["urgency_accuracy"]),
        _percent(s["desired_outcome_accuracy"]),
        _percent(s["product_accuracy"]),
        f"{s['cost_per_1000_usd']:.4f}",
        _ms(s["latency_p50_ms"]),
        _ms(s["latency_p95_ms"]),
        _percent(s["human_review_rate"]),
    ]


def render_readme_block(
    evaluations: list["SystemEvaluation"], dataset_note: str, banner: str | None = None
) -> str:
    headers = [
        "System",
        "Model",
        "Macro F1",
        "Urgency acc.",
        "Outcome acc.",
        "Product acc. (loose)",
        "Cost / 1,000 (USD)",
        "Latency p50 (ms)",
        "Latency p95 (ms)",
        "Human review",
    ]
    main = markdown_table(headers, [_summary_row(e) for e in evaluations])
    f1_rows = [
        [e.system, *[f"{e.summary['reason_f1'][r]:.3f}" for r in REASONS]] for e in evaluations
    ]
    f1_table = markdown_table(["System", *REASONS], f1_rows)
    best = max(evaluations, key=lambda e: e.summary["macro_f1"])
    return "\n\n".join(
        [
            *([f"**{banner}**"] if banner else []),
            f"Gold set: {dataset_note}",
            main,
            "F1 per reason:",
            f1_table,
            f"Confusion matrix for `{best.system}` (rows are gold, columns are predictions):",
            _confusion_table(best),
        ]
    )


def _confusion_table(evaluation: "SystemEvaluation") -> str:
    matrix = evaluation.summary["confusion_matrix"]
    columns = [*REASONS, "none"]
    rows = [[gold, *[matrix[gold][col] for col in columns]] for gold in REASONS]
    return markdown_table(["gold \\ predicted", *columns], rows)


def render_errors_md(evaluation: "SystemEvaluation", cases: list["GoldCase"]) -> str:
    """List up to ten reason errors, each with a blank comment line for the human."""
    wrong = [
        (case, result.output)
        for case, result in zip(cases, evaluation.run.results, strict=True)
        if _reason_of(result.output) != case.reason.value
    ]
    lines = [
        "# Error analysis",
        "",
        f"System: `{evaluation.system}`. {BEST_SYSTEM_NOTE}",
        "Fill in each **Comment** line by hand: why did the system get this wrong?",
        "",
    ]
    if not wrong:
        return "\n".join([*lines, "No misclassified cases in this run."]) + "\n"
    for number, (case, output) in enumerate(wrong[:MAX_LISTED_ERRORS], start=1):
        lines += _error_block(number, case, output)
    return "\n".join(lines)


def _reason_of(output: dict | None) -> str | None:
    return output["reason"] if output else None


def _error_block(number: int, case: "GoldCase", output: dict | None) -> list[str]:
    predicted = _reason_of(output) or f"none ({(output or {}).get('failure') or 'system error'})"
    return [
        f"## {number}. case `{case.id}`",
        "",
        f"> {' '.join(case.text.split())}",
        "",
        f"- Gold reason: `{case.reason.value}`",
        f"- Predicted reason: `{predicted}`",
        f"- Summary produced: {(output or {}).get('summary') or '-'}",
        "",
        "**Comment:** ",
        "",
    ]
