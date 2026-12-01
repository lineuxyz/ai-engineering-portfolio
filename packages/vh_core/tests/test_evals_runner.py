import json

import pytest

from vh_core.evals.report import END_MARKER, START_MARKER, markdown_table, replace_block
from vh_core.evals.runner import Prediction, load_jsonl, run_eval, save_run


def test_run_eval_records_output_cost_and_reported_latency():
    cases = [{"id": 1, "text": "x"}, {"id": 2, "text": "y"}]

    run = run_eval("sys", cases, lambda c: Prediction(c["text"].upper(), 0.002, latency_ms=50.0))

    assert run.outputs() == ["X", "Y"]
    assert run.total_cost_usd == pytest.approx(0.004)
    assert run.cost_per_1000_usd == pytest.approx(2.0)
    assert run.latency_ms(95) == 50.0
    assert run.errors == 0


def test_run_eval_keeps_going_and_records_the_error_when_a_case_fails():
    def predict(case):
        if case["id"] == 1:
            raise RuntimeError("boom")
        return Prediction("ok")

    run = run_eval("sys", [{"id": 1}, {"id": 2}], predict)

    assert run.errors == 1
    assert run.results[0].output is None
    assert run.results[0].error == "RuntimeError: boom"
    assert run.results[1].output == "ok"


def test_load_jsonl_skips_blank_lines(tmp_path):
    path = tmp_path / "data.jsonl"
    path.write_text('{"id": 1}\n\n{"id": 2}\n', encoding="utf-8")

    assert load_jsonl(path) == [{"id": 1}, {"id": 2}]


def test_load_jsonl_reports_the_broken_line(tmp_path):
    path = tmp_path / "data.jsonl"
    path.write_text('{"id": 1}\n{broken\n', encoding="utf-8")

    with pytest.raises(ValueError, match="data.jsonl:2"):
        load_jsonl(path)


def test_load_jsonl_fails_clearly_when_file_is_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="Eval dataset not found"):
        load_jsonl(tmp_path / "nope.jsonl")


def test_save_run_writes_summary_and_raw_results(tmp_path):
    run = run_eval("sys", [{"id": "a"}], lambda c: Prediction("out", 0.1, latency_ms=1.0))
    target = tmp_path / "results" / "sys.json"

    save_run(run, target, {"macro_f1": 0.5})

    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["summary"] == {"macro_f1": 0.5}
    assert saved["results"][0]["case_id"] == "a"


def test_markdown_table_formats_floats_and_escapes_pipes():
    table = markdown_table(["system", "f1"], [["a|b", 0.5]])

    assert table.splitlines() == ["| system | f1 |", "| --- | --- |", "| a\\|b | 0.500 |"]


def test_markdown_table_rejects_ragged_rows():
    with pytest.raises(ValueError, match="expected 2"):
        markdown_table(["a", "b"], [["only one"]])


def test_replace_block_swaps_only_the_text_between_markers():
    document = f"intro\n{START_MARKER}\nold\n{END_MARKER}\noutro"

    updated = replace_block(document, "new table")

    assert updated == f"intro\n{START_MARKER}\nnew table\n{END_MARKER}\noutro"


def test_replace_block_requires_both_markers():
    with pytest.raises(ValueError, match="must contain"):
        replace_block("no markers here", "x")
