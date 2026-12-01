import json

import pytest

from vh_triage.eval_cli import label_main
from vh_triage.evaluation import load_gold
from vh_triage.prelabel_review import (
    PrelabelError,
    apply_prelabels,
    read_prelabels,
    review_file,
    review_progress,
)

HEADER = "# comment line\n"


def blank_row(n: int) -> dict:
    return {
        "id": f"r{n}:o{n}",
        "text": f"reclamação {n}",
        "review_score": 1,
        "reason": "",
        "urgency": "",
        "desired_outcome": "",
        "product": "",
    }


def write_tsv(tmp_path, lines: list[str]):
    path = tmp_path / "pre.tsv"
    path.write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_gold(tmp_path, rows: list[dict]):
    path = tmp_path / "gold.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", "utf-8")
    return path


def read_gold(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


TWO_ROWS = ["1\tbilling\tmedium\trefund\ttênis\tcould be other", "2\tother\tlow\tunknown\t\t"]


def test_read_prelabels_skips_comments_and_parses_each_column(tmp_path):
    prelabels = read_prelabels(write_tsv(tmp_path, TWO_ROWS))

    assert prelabels[1] == {
        "reason": "billing",
        "urgency": "medium",
        "desired_outcome": "refund",
        "product": "tênis",
        "label_note": "could be other",
    }
    assert prelabels[2]["product"] is None and prelabels[2]["label_note"] is None


@pytest.mark.parametrize(
    "line, message",
    [
        ("1\tnot_a_reason\tlow\tunknown\t\t", "row 1"),
        ("1\tbilling\turgent\tunknown\t\t", "row 1"),
        ("1\tbilling\tlow", "4 to 6 tab-separated"),
        ("x\tbilling\tlow\tunknown\t\t", "row number"),
    ],
)
def test_read_prelabels_rejects_bad_values_and_shapes(tmp_path, line, message):
    with pytest.raises(PrelabelError, match=message):
        read_prelabels(write_tsv(tmp_path, [line]))


def test_read_prelabels_accepts_rows_whose_trailing_empty_columns_were_stripped(tmp_path):
    prelabels = read_prelabels(write_tsv(tmp_path, ["1\tother\tlow\tunknown"]))

    assert prelabels[1]["product"] is None and prelabels[1]["label_note"] is None


def test_apply_prelabels_marks_every_row_as_an_unreviewed_non_reportable_ai_draft(tmp_path):
    rows = [blank_row(1), blank_row(2)]

    labelled = apply_prelabels(rows, read_prelabels(write_tsv(tmp_path, TWO_ROWS)))

    assert labelled[0]["reason"] == "billing" and labelled[0]["product"] == "tênis"
    assert all(r["label_source"] == "ai_draft" for r in labelled)
    assert all(r["reviewed"] is False and r["reportable"] is False for r in labelled)
    assert rows[0]["reason"] == ""  # the input rows are not mutated


def test_apply_prelabels_needs_exactly_one_prelabel_per_row(tmp_path):
    prelabels = read_prelabels(write_tsv(tmp_path, TWO_ROWS[:1]))

    with pytest.raises(PrelabelError, match="missing rows \\[2\\]"):
        apply_prelabels([blank_row(1), blank_row(2)], prelabels)


def test_apply_prelabels_refuses_to_overwrite_existing_labels(tmp_path):
    already = {**blank_row(1), "reason": "other", "urgency": "low", "desired_outcome": "unknown"}

    with pytest.raises(PrelabelError, match="already labelled"):
        apply_prelabels([already], read_prelabels(write_tsv(tmp_path, TWO_ROWS[:1])))


def make_draft_gold(tmp_path):
    drafts = apply_prelabels(
        [blank_row(1), blank_row(2)], read_prelabels(write_tsv(tmp_path, TWO_ROWS))
    )
    return write_gold(tmp_path, drafts)


def scripted(answers: list[str]):
    queue = iter(answers)
    return lambda _prompt: next(queue)


def test_review_accepting_a_row_marks_it_reviewed_and_lifts_the_non_reportable_flag(tmp_path):
    path = make_draft_gold(tmp_path)

    reviewed = review_file(path, ask=scripted(["", "q"]), say=lambda _text: None)

    first, second = read_gold(path)
    assert reviewed == 1
    assert first["reviewed"] is True and "reportable" not in first
    assert first["label_source"] == "ai_draft_human_reviewed" and first["reason"] == "billing"
    assert second["reviewed"] is False and second["reportable"] is False


def test_review_editing_a_row_replaces_the_labels_and_records_a_human_source(tmp_path):
    path = make_draft_gold(tmp_path)
    # e = edit; then reason 2 (not_received), urgency 3 (high), outcome 1 (refund), product.
    answers = ["e", "2", "3", "1", "geladeira", "q"]

    review_file(path, ask=scripted(answers), say=lambda _text: None)

    first = read_gold(path)[0]
    assert (first["reason"], first["urgency"], first["desired_outcome"]) == (
        "not_received",
        "high",
        "refund",
    )
    assert first["product"] == "geladeira" and first["label_source"] == "human_corrected"
    assert first["reviewed"] is True


def test_review_shows_the_text_the_draft_labels_and_the_note(tmp_path):
    path = make_draft_gold(tmp_path)
    shown = []

    review_file(path, ask=scripted(["q"]), say=shown.append)

    screen = "\n".join(shown)
    assert "reclamação 1" in screen and "billing" in screen and "could be other" in screen


def test_review_progress_counts_reviewed_rows(tmp_path):
    path = make_draft_gold(tmp_path)
    review_file(path, ask=scripted(["", "q"]), say=lambda _text: None)

    assert review_progress(read_gold(path)) == (1, 2)


def test_gold_is_reportable_only_after_every_row_was_reviewed(tmp_path):
    path = make_draft_gold(tmp_path)
    _, before = load_gold(path)

    review_file(path, ask=scripted(["", ""]), say=lambda _text: None)
    _, after = load_gold(path)

    assert before is False and after is True


def test_label_cli_applies_prelabels_then_reviews(tmp_path):
    gold = write_gold(tmp_path, [blank_row(1), blank_row(2)])
    tsv = write_tsv(tmp_path, TWO_ROWS)
    said = []

    applied = label_main(["--file", str(gold), "--prelabels", str(tsv)], say=said.append)
    reviewed = label_main(
        ["--file", str(gold), "--review"], ask=scripted(["", ""]), say=said.append
    )

    assert applied == 0 and reviewed == 0
    assert review_progress(read_gold(gold)) == (2, 2)
    assert any("AI draft" in line for line in said)


def test_label_cli_reports_a_bad_prelabel_file_without_touching_gold(tmp_path):
    gold = write_gold(tmp_path, [blank_row(1)])
    tsv = write_tsv(tmp_path, ["1\tnot_a_reason\tlow\tunknown\t\t"])

    exit_code = label_main(["--file", str(gold), "--prelabels", str(tsv)], say=lambda _t: None)

    assert exit_code == 1
    assert read_gold(gold)[0]["reason"] == ""
