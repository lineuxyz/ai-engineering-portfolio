"""Pure metric functions. No I/O, no LLM: easy to test and to trust."""

import math
from collections import Counter
from collections.abc import Hashable, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class LabelScore:
    label: str
    precision: float
    recall: float
    f1: float
    support: int


@dataclass(frozen=True)
class ClassificationReport:
    per_label: tuple[LabelScore, ...]
    macro_f1: float
    accuracy: float
    total: int


def _safe_div(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def _check_same_length(gold: Sequence, predicted: Sequence) -> None:
    if len(gold) != len(predicted):
        raise ValueError(f"gold has {len(gold)} items but predicted has {len(predicted)}.")


def classification_report(
    gold: Sequence[str], predicted: Sequence[str | None], labels: Sequence[str]
) -> ClassificationReport:
    """Precision/recall/F1 per label. A ``None`` prediction counts as a miss for its gold label."""
    _check_same_length(gold, predicted)
    scores = []
    for label in labels:
        true_pos = sum(1 for g, p in zip(gold, predicted) if g == label and p == label)
        false_pos = sum(1 for g, p in zip(gold, predicted) if g != label and p == label)
        false_neg = sum(1 for g, p in zip(gold, predicted) if g == label and p != label)
        precision = _safe_div(true_pos, true_pos + false_pos)
        recall = _safe_div(true_pos, true_pos + false_neg)
        f1 = _safe_div(2 * precision * recall, precision + recall)
        scores.append(LabelScore(label, precision, recall, f1, true_pos + false_neg))
    correct = sum(1 for g, p in zip(gold, predicted) if g == p)
    return ClassificationReport(
        per_label=tuple(scores),
        macro_f1=_safe_div(sum(s.f1 for s in scores), len(scores)),
        accuracy=_safe_div(correct, len(gold)),
        total=len(gold),
    )


def confusion_matrix(
    gold: Sequence[str], predicted: Sequence[str | None], labels: Sequence[str]
) -> dict[str, dict[str, int]]:
    """Rows are gold labels, columns are predictions. ``None`` lands in the 'none' column."""
    _check_same_length(gold, predicted)
    columns = [*labels, "none"]
    counts = Counter((g, p if p is not None else "none") for g, p in zip(gold, predicted))
    return {row: {col: counts.get((row, col), 0) for col in columns} for row in labels}


def exact_match_rate(gold: Sequence[Hashable], predicted: Sequence[Hashable]) -> float:
    _check_same_length(gold, predicted)
    return _safe_div(sum(1 for g, p in zip(gold, predicted) if g == p), len(gold))


def recall_at_k(relevant: Sequence[set[str]], retrieved: Sequence[Sequence[str]], k: int) -> float:
    """Share of queries whose top-k results contain at least one relevant id.

    Queries with no relevant ids (unanswerable questions) are skipped.
    """
    _check_same_length(relevant, retrieved)
    if k <= 0:
        raise ValueError("k must be positive.")
    answerable = [(rel, ret) for rel, ret in zip(relevant, retrieved) if rel]
    hits = sum(1 for rel, ret in answerable if rel & set(ret[:k]))
    return _safe_div(hits, len(answerable))


def percentile(values: Sequence[float], pct: float) -> float:
    """Nearest-rank percentile (pct in 0-100). Returns 0.0 for an empty sequence."""
    if not 0 <= pct <= 100:
        raise ValueError("pct must be between 0 and 100.")
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]
