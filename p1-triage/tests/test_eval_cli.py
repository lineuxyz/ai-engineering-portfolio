import json
from pathlib import Path

from vh_core.evals.report import END_MARKER, START_MARKER

from vh_triage.baseline import KeywordBaseline
from vh_triage.eval_cli import EVALS_DIR, label_main, run_eval_main, sample_main
from vh_triage.memory import InMemoryComplaintSource
from vh_triage.repository import Complaint

COMPLAINTS = [Complaint(f"r{i}", f"o{i}", "Veio com defeito.", 1) for i in range(6)]


def source_factory():
    return InMemoryComplaintSource(COMPLAINTS)


def test_sample_main_writes_unlabelled_rows_and_reports_the_count(tmp_path, capsys):
    out = tmp_path / "gold.jsonl"

    code = sample_main(["--n", "4", "--out", str(out)], source_factory=source_factory)

    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert code == 0 and len(rows) == 4
    assert all(row["reason"] == "" for row in rows)
    assert "4 complaints" in capsys.readouterr().out


def test_sample_main_refuses_to_overwrite_and_exits_nonzero(tmp_path, capsys):
    out = tmp_path / "gold.jsonl"
    out.write_text("precious labels", encoding="utf-8")

    code = sample_main(["--out", str(out)], source_factory=source_factory)

    assert code == 1
    assert out.read_text(encoding="utf-8") == "precious labels"
    assert "--force" in capsys.readouterr().err


def test_label_main_fails_clearly_when_the_file_is_missing(tmp_path, capsys):
    code = label_main(["--file", str(tmp_path / "missing.jsonl")], ask=lambda _: "q")

    assert code == 1
    assert "not found" in capsys.readouterr().err


def test_label_main_labels_a_row(tmp_path):
    path = tmp_path / "gold.jsonl"
    row = {
        "id": "1",
        "text": "t",
        "reason": "",
        "urgency": "",
        "desired_outcome": "",
        "product": "",
    }
    path.write_text(json.dumps(row), encoding="utf-8")

    answers = iter(["1", "1", "1", ""])

    code = label_main(["--file", str(path)], ask=lambda _: next(answers), say=lambda _: None)

    assert code == 0
    assert json.loads(path.read_text(encoding="utf-8"))["reason"] == "late_delivery"


def labelled_dataset(path: Path, reportable: bool = True) -> None:
    row = {
        "id": "1",
        "text": "Veio com defeito.",
        "reason": "wrong_or_defective",
        "urgency": "medium",
        "desired_outcome": "unknown",
        "product": None,
        "reportable": reportable,
    }
    path.write_text(json.dumps(row), encoding="utf-8")


def test_run_eval_main_writes_results_and_readme_for_a_reportable_set(tmp_path, capsys):
    dataset, readme, results = tmp_path / "gold.jsonl", tmp_path / "README.md", tmp_path / "res"
    labelled_dataset(dataset)
    readme.write_text(f"{START_MARKER}\nnot run yet\n{END_MARKER}\n", encoding="utf-8")

    code = run_eval_main(
        [
            "--dataset",
            str(dataset),
            "--readme",
            str(readme),
            "--results-dir",
            str(results),
            "--systems",
            "keyword",
        ],
        systems_factory=lambda names: [(KeywordBaseline(), "-")],
    )

    assert code == 0
    assert (results / "keyword.json").exists()
    assert "keyword" in readme.read_text(encoding="utf-8")
    assert "keyword" in capsys.readouterr().out


def test_run_eval_main_does_not_write_anything_for_the_smoke_set(tmp_path, capsys):
    dataset, readme, results = tmp_path / "smoke.jsonl", tmp_path / "README.md", tmp_path / "res"
    labelled_dataset(dataset, reportable=False)
    readme.write_text(f"{START_MARKER}\nnot run yet\n{END_MARKER}\n", encoding="utf-8")

    code = run_eval_main(
        ["--dataset", str(dataset), "--readme", str(readme), "--results-dir", str(results)],
        systems_factory=lambda names: [(KeywordBaseline(), "-")],
    )

    assert code == 0
    assert not results.exists()
    assert "not run yet" in readme.read_text(encoding="utf-8")
    assert "NOT REPORTABLE" in capsys.readouterr().out


def test_run_eval_main_explains_when_the_gold_set_is_missing(tmp_path, capsys):
    code = run_eval_main(
        ["--dataset", str(tmp_path / "gold.jsonl")],
        systems_factory=lambda names: [(KeywordBaseline(), "-")],
    )

    assert code == 1
    assert "evals/datasets/README.md" in capsys.readouterr().err


def test_shipped_smoke_set_loads_and_is_flagged_not_reportable():
    from vh_triage.evaluation import load_gold

    cases, reportable = load_gold(EVALS_DIR / "datasets" / "smoke.jsonl")

    assert len(cases) >= 5
    assert reportable is False
