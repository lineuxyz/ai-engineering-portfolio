import json
from datetime import UTC, datetime

import pytest
from vh_core.contracts import Case, CaseStatus, ComplaintReason, DesiredOutcome, Queue, Urgency

from vh_triage.dashboard_data import summarise_cases
from vh_triage.labelling import (
    apply_labels,
    first_unlabelled,
    label_file,
    progress,
)
from vh_triage.repository import Complaint
from vh_triage.sampling import stratified_sample, to_label_rows, write_sample

TEXTS = {
    "late": "O pedido chegou com muito atraso.",
    "billing": "Fui cobrado duas vezes no cartão.",
    "defect": "Veio com defeito.",
    "other": "Não gostei.",
}


def pool(per_text: int = 30) -> list[Complaint]:
    complaints = []
    for key, text in TEXTS.items():
        for i in range(per_text):
            complaints.append(Complaint(f"{key}{i}", f"o-{key}{i}", text, 1 + i % 2))
    return complaints


# --- sampling -------------------------------------------------------------------------


def test_sample_has_requested_size_and_unique_complaints():
    sample = stratified_sample(pool(), n=40, seed=1)

    assert len(sample) == 40
    assert len({(c.review_id, c.order_id) for c in sample}) == 40


def test_sample_is_stratified_so_rare_reasons_are_not_drowned_out():
    skewed = pool(per_text=2) + [
        Complaint(f"x{i}", f"ox{i}", TEXTS["other"], 1) for i in range(500)
    ]

    sample = stratified_sample(skewed, n=12, seed=1)

    texts = [c.text for c in sample]
    assert TEXTS["billing"] in texts and TEXTS["late"] in texts and TEXTS["defect"] in texts


def test_sample_is_reproducible_for_the_same_seed_and_differs_for_another():
    first = stratified_sample(pool(), n=20, seed=7)

    assert first == stratified_sample(pool(), n=20, seed=7)
    assert first != stratified_sample(pool(), n=20, seed=8)


def test_sample_returns_the_whole_pool_when_it_is_smaller_than_n():
    assert len(stratified_sample(pool(per_text=1), n=200, seed=1)) == 4


def test_label_rows_have_empty_label_fields_and_hide_any_system_guess():
    row = to_label_rows(stratified_sample(pool(), n=4, seed=1))[0]

    assert row["reason"] == "" and row["urgency"] == ""
    assert row["desired_outcome"] == "" and row["product"] == ""
    assert set(row) == {
        "id",
        "review_id",
        "order_id",
        "review_score",
        "text",
        "reason",
        "urgency",
        "desired_outcome",
        "product",
    }


def test_write_sample_refuses_to_overwrite_existing_labels(tmp_path):
    path = tmp_path / "gold.jsonl"
    rows = to_label_rows(stratified_sample(pool(), n=4, seed=1))
    write_sample(rows, path)

    with pytest.raises(FileExistsError, match="--force"):
        write_sample(rows, path)
    write_sample(rows, path, force=True)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 4


# --- labelling ------------------------------------------------------------------------


def blank_row(i: int) -> dict:
    return {
        "id": str(i),
        "text": f"texto {i}",
        "review_score": 1,
        "reason": "",
        "urgency": "",
        "desired_outcome": "",
        "product": "",
    }


def scripted(answers):
    iterator = iter(answers)
    return lambda prompt: next(iterator)


def test_apply_labels_returns_a_new_row_and_leaves_the_original_untouched():
    row = blank_row(1)

    labelled = apply_labels(
        row, ComplaintReason.BILLING, Urgency.HIGH, DesiredOutcome.REFUND, "tênis"
    )

    assert labelled["reason"] == "billing" and labelled["product"] == "tênis"
    assert row["reason"] == ""


def test_apply_labels_stores_null_when_the_complaint_names_no_product():
    labelled = apply_labels(
        blank_row(1), ComplaintReason.OTHER, Urgency.LOW, DesiredOutcome.UNKNOWN, ""
    )

    assert labelled["product"] is None


def test_first_unlabelled_and_progress_count_rows():
    rows = [
        apply_labels(blank_row(0), ComplaintReason.OTHER, Urgency.LOW, DesiredOutcome.UNKNOWN, ""),
        blank_row(1),
    ]

    assert first_unlabelled(rows) == 1
    assert progress(rows) == (1, 2)


def test_label_file_labels_by_number_and_saves_after_every_row(tmp_path):
    path = tmp_path / "gold.jsonl"
    path.write_text("\n".join(json.dumps(blank_row(i)) for i in range(2)), encoding="utf-8")
    # reason 3 = wrong_or_defective, urgency 2 = medium, outcome 2 = exchange, product, then quit
    answers = ["3", "2", "2", "geladeira", "q"]

    done = label_file(path, ask=scripted(answers), say=lambda _: None)

    saved = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert done == 1
    assert saved[0]["reason"] == "wrong_or_defective"
    assert saved[0]["urgency"] == "medium"
    assert saved[0]["desired_outcome"] == "exchange"
    assert saved[0]["product"] == "geladeira"
    assert saved[1]["reason"] == ""


def test_label_file_accepts_enum_values_reprompts_on_garbage_and_resumes(tmp_path):
    path = tmp_path / "gold.jsonl"
    path.write_text(json.dumps(blank_row(0)), encoding="utf-8")
    answers = ["banana", "billing", "high", "refund", ""]

    label_file(path, ask=scripted(answers), say=lambda _: None)

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["reason"] == "billing" and saved["product"] is None
    assert label_file(path, ask=scripted([]), say=lambda _: None) == 0


# --- dashboard data ------------------------------------------------------------------


def case(case_id: int, queue: Queue, urgency: Urgency | None) -> Case:
    return Case(
        case_id=case_id,
        review_id="r",
        order_id=f"o{case_id}",
        customer_text="t",
        reason=ComplaintReason.BILLING if urgency else None,
        urgency=urgency,
        desired_outcome=None,
        product=None,
        summary=f"resumo {case_id}",
        queue=queue,
        status=CaseStatus.OPEN,
        created_at=datetime(2018, 1, 1, tzinfo=UTC),
    )


def test_summarise_cases_counts_per_queue_and_urgency_and_builds_table_rows():
    cases = [
        case(1, Queue.FINANCE, Urgency.HIGH),
        case(2, Queue.FINANCE, Urgency.LOW),
        case(3, Queue.HUMAN_REVIEW, None),
    ]

    summary = summarise_cases(cases)

    assert summary.per_queue == {"finance": 2, "human_review": 1}
    assert summary.per_urgency == {"high": 1, "low": 1, "unclassified": 1}
    assert summary.rows[0] == {
        "case": 1,
        "queue": "finance",
        "urgency": "high",
        "reason": "billing",
        "summary": "resumo 1",
    }
    assert summary.total == 3


def test_summarise_cases_handles_an_empty_queue():
    summary = summarise_cases([])

    assert summary.total == 0 and summary.per_queue == {} and summary.rows == ()
