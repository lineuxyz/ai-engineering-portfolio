"""Preliminary results: evals on AI-drafted, unreviewed labels are written only on request
and always carry the banner and the label status."""

import json

from vh_core.evals.report import END_MARKER, START_MARKER

from vh_triage.baseline import KeywordBaseline
from vh_triage.eval_cli import run_eval_main
from vh_triage.evaluation import (
    PRELIMINARY_BANNER,
    STATUS_AI_DRAFT,
    STATUS_REVIEWED,
    STATUS_SYNTHETIC,
    label_status,
)


def row(n: int, **extra) -> dict:
    return {
        "id": str(n),
        "text": "Veio com defeito.",
        "reason": "wrong_or_defective",
        "urgency": "medium",
        "desired_outcome": "unknown",
        "product": None,
        **extra,
    }


DRAFT = {"label_source": "ai_draft", "reviewed": False, "reportable": False}


def write_workspace(tmp_path, rows: list[dict]):
    dataset = tmp_path / "gold.jsonl"
    dataset.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    readme = tmp_path / "README.md"
    readme.write_text(f"{START_MARKER}\nnot run yet\n{END_MARKER}\n", encoding="utf-8")
    return dataset, readme, tmp_path / "results"


def run(dataset, readme, results, *flags: str) -> int:
    argv = [
        "--dataset",
        str(dataset),
        "--systems",
        "keyword",
        "--readme",
        str(readme),
        "--results-dir",
        str(results),
        *flags,
    ]
    return run_eval_main(argv, systems_factory=lambda names: [(KeywordBaseline(), "-")])


def test_label_status_tells_reviewed_drafted_and_synthetic_sets_apart():
    assert label_status([row(1), row(2, reviewed=True)]) == STATUS_REVIEWED
    assert label_status([row(1, **DRAFT), row(2)]) == STATUS_AI_DRAFT
    assert label_status([row(1, reportable=False)]) == STATUS_SYNTHETIC
    assert label_status([row(1, **DRAFT), row(2, reportable=False)]) == STATUS_SYNTHETIC


def test_a_draft_set_writes_nothing_unless_allow_draft_is_passed(tmp_path):
    dataset, readme, results = write_workspace(tmp_path, [row(1, **DRAFT), row(2, **DRAFT)])

    code = run(dataset, readme, results)

    assert code == 0
    assert not results.exists()
    assert "not run yet" in readme.read_text(encoding="utf-8")


def test_allow_draft_writes_results_with_the_banner_and_the_label_status(tmp_path):
    dataset, readme, results = write_workspace(tmp_path, [row(1, **DRAFT), row(2, **DRAFT)])

    code = run(dataset, readme, results, "--allow-draft")

    saved = json.loads((results / "keyword.json").read_text(encoding="utf-8"))
    text = readme.read_text(encoding="utf-8")
    assert code == 0
    assert saved["summary"]["label_status"] == STATUS_AI_DRAFT
    assert PRELIMINARY_BANNER in text and "not run yet" not in text
    assert text.index(PRELIMINARY_BANNER) < text.index("| System |")


def test_allow_draft_never_publishes_a_synthetic_set(tmp_path):
    dataset, readme, results = write_workspace(tmp_path, [row(1, reportable=False)])

    run(dataset, readme, results, "--allow-draft")

    assert not results.exists()
    assert "not run yet" in readme.read_text(encoding="utf-8")


def test_a_reviewed_set_is_written_without_the_banner(tmp_path):
    dataset, readme, results = write_workspace(tmp_path, [row(1, reviewed=True), row(2)])

    run(dataset, readme, results)

    saved = json.loads((results / "keyword.json").read_text(encoding="utf-8"))
    assert saved["summary"]["label_status"] == STATUS_REVIEWED
    assert PRELIMINARY_BANNER not in readme.read_text(encoding="utf-8")


class AlwaysFailing:
    name = "broken"

    def triage(self, text: str):
        raise RuntimeError("credit balance is too low")


def test_a_run_where_every_call_failed_writes_nothing_and_exits_nonzero(tmp_path, capsys):
    dataset, readme, results = write_workspace(tmp_path, [row(1, reviewed=True), row(2)])
    argv = ["--dataset", str(dataset), "--systems", "keyword", "--readme", str(readme)]

    code = run_eval_main(
        [*argv, "--results-dir", str(results)],
        systems_factory=lambda names: [(AlwaysFailing(), "some-model")],
    )

    assert code == 1
    assert not results.exists()
    assert "not run yet" in readme.read_text(encoding="utf-8")
    assert "every call failed" in capsys.readouterr().err


def test_limit_scores_only_the_first_rows_and_never_writes(tmp_path, capsys):
    dataset, readme, results = write_workspace(tmp_path, [row(n, reviewed=True) for n in range(5)])

    code = run(dataset, readme, results, "--limit", "2")

    assert code == 0
    assert not results.exists()
    assert "not run yet" in readme.read_text(encoding="utf-8")
    assert "first 2 of 5" in capsys.readouterr().out
