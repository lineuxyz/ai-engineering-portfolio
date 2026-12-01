from __future__ import annotations

import pytest

from vh_kb.calibration import ScoredQuestion, choose_threshold, gate_report, roc_auc


def _q(question_id: str, answerable: bool, score: float) -> ScoredQuestion:
    return ScoredQuestion(question_id, answerable, score)


SCORED = [
    _q("a1", True, 0.854),
    _q("a2", True, 0.90),
    _q("u1", False, 0.832),
    _q("u2", False, 0.88),
]


def test_threshold_is_rounded_down_below_the_lowest_answerable_score():
    assert choose_threshold(SCORED) == 0.85


def test_threshold_is_exact_when_the_lowest_score_sits_on_a_step():
    assert choose_threshold([_q("a", True, 0.86), _q("u", False, 0.5)]) == 0.86


def test_threshold_needs_at_least_one_answerable_question():
    with pytest.raises(ValueError):
        choose_threshold([_q("u", False, 0.5)])


def test_gate_report_counts_blocked_questions_per_class():
    report = gate_report(SCORED, 0.85)

    assert (report.answerable_blocked, report.answerable_total) == (0, 2)
    assert (report.unanswerable_blocked, report.unanswerable_total) == (1, 2)


def test_auc_is_half_for_ties_and_none_without_both_classes():
    assert roc_auc([_q("a", True, 0.5), _q("u", False, 0.5)]) == 0.5
    assert roc_auc([_q("a", True, 0.5)]) is None
    assert roc_auc(SCORED) == 0.75
