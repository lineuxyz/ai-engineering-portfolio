import pytest

from vh_core.evals.metrics import (
    classification_report,
    confusion_matrix,
    exact_match_rate,
    percentile,
    recall_at_k,
)

LABELS = ["a", "b"]


def test_classification_report_computes_per_label_precision_recall_f1():
    gold = ["a", "a", "b", "b"]
    predicted = ["a", "b", "b", "b"]

    report = classification_report(gold, predicted, LABELS)

    score_a, score_b = report.per_label
    assert (score_a.precision, score_a.recall, score_a.support) == (1.0, 0.5, 2)
    assert score_a.f1 == pytest.approx(2 / 3)
    assert score_b.precision == pytest.approx(2 / 3)
    assert score_b.recall == 1.0
    assert report.accuracy == 0.75
    assert report.macro_f1 == pytest.approx((2 / 3 + 0.8) / 2)


def test_classification_report_counts_none_prediction_as_a_miss():
    report = classification_report(["a", "b"], [None, "b"], LABELS)

    assert report.per_label[0].recall == 0.0
    assert report.accuracy == 0.5


def test_classification_report_rejects_length_mismatch():
    with pytest.raises(ValueError, match="gold has 2 items"):
        classification_report(["a", "b"], ["a"], LABELS)


def test_confusion_matrix_has_gold_rows_and_a_none_column():
    matrix = confusion_matrix(["a", "a", "b"], ["b", None, "b"], LABELS)

    assert matrix == {"a": {"a": 0, "b": 1, "none": 1}, "b": {"a": 0, "b": 1, "none": 0}}


def test_exact_match_rate_returns_share_of_equal_pairs():
    assert exact_match_rate(["x", "y", None], ["x", "z", None]) == pytest.approx(2 / 3)


def test_recall_at_k_skips_unanswerable_queries():
    relevant = [{"c1"}, {"c9"}, set()]
    retrieved = [["c1", "c2"], ["c2", "c3"], ["c4"]]

    assert recall_at_k(relevant, retrieved, k=2) == 0.5


def test_recall_at_k_only_looks_at_the_first_k_results():
    assert recall_at_k([{"c3"}], [["c1", "c2", "c3"]], k=2) == 0.0


def test_recall_at_k_rejects_non_positive_k():
    with pytest.raises(ValueError, match="k must be positive"):
        recall_at_k([{"c1"}], [["c1"]], k=0)


def test_percentile_uses_nearest_rank():
    values = [10.0, 20.0, 30.0, 40.0]

    assert percentile(values, 50) == 20.0
    assert percentile(values, 95) == 40.0
    assert percentile([], 95) == 0.0


def test_percentile_rejects_out_of_range_pct():
    with pytest.raises(ValueError, match="between 0 and 100"):
        percentile([1.0], 101)
