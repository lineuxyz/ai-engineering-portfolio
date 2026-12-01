from __future__ import annotations

import json
from pathlib import Path

import pytest

from evals import run_eval
from tests.conftest import CORPUS_DIR, PROJECT_ROOT


def test_smoke_run_writes_flagged_results_and_never_touches_the_readme(tmp_path: Path, capsys):
    # Arrange
    readme = PROJECT_ROOT / "README.md"
    before = readme.read_text(encoding="utf-8") if readme.exists() else None

    # Act
    code = run_eval.main(
        ["--smoke", "--results-dir", str(tmp_path), "--corpus", str(CORPUS_DIR)]
    )

    # Assert
    captured = capsys.readouterr()
    summaries = list(tmp_path.glob("smoke-*-summary.json"))
    assert code == 0
    assert len(summaries) == 1
    summary = json.loads(summaries[0].read_text(encoding="utf-8"))
    assert summary["meaningful"] is False
    assert summary["embedder"] == "hash"
    assert "meaningless" in captured.err
    assert len(list(tmp_path.glob("smoke-*-retrieval-*.json"))) == 4  # 2 strategies x 2 configs
    after = readme.read_text(encoding="utf-8") if readme.exists() else None
    assert before == after


@pytest.mark.parametrize(
    "argv",
    [
        ["--smoke", "--update-readme"],
        ["--embedder", "hash", "--store", "pg", "--update-readme"],
        ["--embedder", "local", "--store", "memory", "--update-readme"],
    ],
)
def test_readme_update_is_refused_for_results_that_cannot_be_trusted(argv, capsys):
    code = run_eval.main(argv)

    assert code == 1
    assert "eval failed" in capsys.readouterr().err


def test_every_results_file_carries_the_unreviewed_label_status(tmp_path: Path):
    run_eval.main(["--smoke", "--results-dir", str(tmp_path), "--corpus", str(CORPUS_DIR)])

    files = list(tmp_path.glob("smoke-*.json"))

    assert len(files) == 5  # 4 raw runs + summary
    for path in files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["label_status"] == "ai_drafted_unreviewed"


def test_readme_block_has_the_banner_models_and_the_answer_stage_notice():
    args = run_eval.parse_args(["--stage", "retrieval"])

    block = run_eval.readme_block([], args)

    assert block.startswith(run_eval.PRELIMINARY_BANNER)
    assert "intfloat/multilingual-e5-small" in block
    assert "cross-encoder/" in block
    assert "not run yet" in block


def test_missing_dataset_is_reported(tmp_path: Path, capsys):
    code = run_eval.main(["--smoke", "--dataset", str(tmp_path / "none.jsonl"),
                          "--results-dir", str(tmp_path)])

    assert code == 1
    assert "not found" in capsys.readouterr().err


def test_readme_results_sit_under_the_preliminary_banner():
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")

    block = readme.split("<!-- evals:start -->")[1].split("<!-- evals:end -->")[0]

    assert block.strip().startswith(run_eval.PRELIMINARY_BANNER)
    assert "PRELIMINARY: measured on AI-drafted labels that no human has reviewed." in block
    assert "human-reviewed" not in block
