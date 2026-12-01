"""Calibration of the relevance gate (``VH_KB_MIN_VECTOR_SCORE``) from retrieval scores only.

The gate decides, before any LLM call, whether the best vector hit is similar enough to be
worth answering from. It is a cost saver and a first line of defence; the model and the
citation check are the others. Wrongly blocking an answerable question is worse than letting
an unanswerable one through (the model can still abstain), so the rule is:

    the largest threshold, rounded down to ``THRESHOLD_STEP``, that blocks no answerable question.

Needs no LLM. Called by ``evals/calibrate_threshold.py``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

THRESHOLD_STEP = 0.01


@dataclass(frozen=True)
class ScoredQuestion:
    question_id: str
    answerable: bool
    max_vector_score: float


@dataclass(frozen=True)
class GateReport:
    threshold: float
    answerable_total: int
    answerable_blocked: int
    unanswerable_total: int
    unanswerable_blocked: int
    auc: float | None


def choose_threshold(scored: Sequence[ScoredQuestion]) -> float:
    """Largest step-rounded score that still lets every answerable question through."""
    answerable = [item.max_vector_score for item in scored if item.answerable]
    if not answerable:
        raise ValueError("Cannot calibrate without answerable questions.")
    steps = math.floor(round(min(answerable) / THRESHOLD_STEP, 6))
    return round(steps * THRESHOLD_STEP, 2)


def roc_auc(scored: Sequence[ScoredQuestion]) -> float | None:
    """Probability that an answerable question scores above an unanswerable one (ties = 0.5)."""
    positives = [item.max_vector_score for item in scored if item.answerable]
    negatives = [item.max_vector_score for item in scored if not item.answerable]
    if not positives or not negatives:
        return None
    wins = sum(
        1.0 if p > n else 0.5 if p == n else 0.0 for p in positives for n in negatives
    )
    return wins / (len(positives) * len(negatives))


def gate_report(scored: Sequence[ScoredQuestion], threshold: float) -> GateReport:
    answerable = [item for item in scored if item.answerable]
    unanswerable = [item for item in scored if not item.answerable]
    return GateReport(
        threshold=threshold,
        answerable_total=len(answerable),
        answerable_blocked=sum(1 for i in answerable if i.max_vector_score < threshold),
        unanswerable_total=len(unanswerable),
        unanswerable_blocked=sum(1 for i in unanswerable if i.max_vector_score < threshold),
        auc=roc_auc(scored),
    )
