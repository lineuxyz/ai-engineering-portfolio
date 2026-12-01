import json

import pytest
from vh_core.config import Settings
from vh_core.contracts import ComplaintReason, DesiredOutcome, Urgency
from vh_core.evals.report import END_MARKER, START_MARKER
from vh_core.llm.fake import FakeLLM

from vh_triage.baseline import KeywordBaseline
from vh_triage.evaluation import (
    GoldCase,
    evaluate_system,
    load_gold,
    products_match,
    render_errors_md,
    render_readme_block,
    run_all,
)
from vh_triage.llm_systems import ZeroShotSmall
from vh_triage.schema import TriageExtraction

LABELLED = [
    {
        "id": "1",
        "text": "Chegou com 10 dias de atraso.",
        "reason": "late_delivery",
        "urgency": "medium",
        "desired_outcome": "refund",
        "product": None,
    },
    {
        "id": "2",
        "text": "Fui cobrado duas vezes.",
        "reason": "billing",
        "urgency": "medium",
        "desired_outcome": "refund",
        "product": "",
    },
    {
        "id": "3",
        "text": "Veio com defeito. Quero trocar.",
        "reason": "wrong_or_defective",
        "urgency": "medium",
        "desired_outcome": "exchange",
        "product": "geladeira",
    },
    {
        "id": "4",
        "text": "Nunca recebi.",
        "reason": "not_received",
        "urgency": "high",
        "desired_outcome": "unknown",
        "product": None,
    },
]


def write_jsonl(path, rows):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")


def gold_cases(rows=LABELLED) -> list[GoldCase]:
    return [GoldCase.model_validate(row) for row in rows]


# --- loading --------------------------------------------------------------------------


def test_load_gold_reads_labelled_rows_and_normalises_empty_product(tmp_path):
    path = tmp_path / "gold.jsonl"
    write_jsonl(path, LABELLED)

    cases, reportable = load_gold(path)

    assert len(cases) == 4
    assert cases[1].product is None
    assert reportable is True


def test_load_gold_rejects_unlabelled_rows_and_says_how_many(tmp_path):
    path = tmp_path / "gold.jsonl"
    unlabelled = {
        "id": "9",
        "text": "t",
        "reason": "",
        "urgency": "",
        "desired_outcome": "",
        "product": "",
    }
    write_jsonl(path, [*LABELLED, unlabelled])

    with pytest.raises(ValueError, match="1 of 5 rows are not labelled yet"):
        load_gold(path)


def test_load_gold_rejects_invalid_label_values_naming_the_row(tmp_path):
    path = tmp_path / "gold.jsonl"
    write_jsonl(path, [{**LABELLED[0], "reason": "atraso"}])

    with pytest.raises(ValueError, match="row '1'"):
        load_gold(path)


def test_load_gold_marks_synthetic_sets_as_not_reportable(tmp_path):
    path = tmp_path / "smoke.jsonl"
    write_jsonl(path, [{**LABELLED[0], "reportable": False}])

    _, reportable = load_gold(path)

    assert reportable is False


def test_load_gold_rejects_an_empty_file(tmp_path):
    path = tmp_path / "gold.jsonl"
    path.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="no rows"):
        load_gold(path)


# --- product matching ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("gold", "predicted", "expected"),
    [
        (None, None, True),
        ("geladeira", "Geladeira branca", True),
        ("capa de celular", "capa", True),
        ("Tênis", "tenis", True),
        ("geladeira", None, False),
        (None, "geladeira", False),
        ("geladeira", "fogão", False),
    ],
)
def test_products_match_is_loose_on_case_accents_and_containment(gold, predicted, expected):
    assert products_match(gold, predicted) is expected


# --- evaluating a system ---------------------------------------------------------------


def test_evaluate_system_reports_quality_cost_latency_and_confusion():
    evaluation = evaluate_system(KeywordBaseline(), gold_cases(), model="-")

    summary = evaluation.summary
    assert summary["system"] == "keyword"
    assert summary["n"] == 4
    assert set(summary["reason_f1"]) == {r.value for r in ComplaintReason}
    assert 0.0 <= summary["macro_f1"] <= 1.0
    assert summary["cost_per_1000_usd"] == 0.0
    assert summary["latency_p95_ms"] >= summary["latency_p50_ms"] >= 0.0
    assert summary["confusion_matrix"]["billing"]["billing"] == 1
    assert summary["human_review_rate"] == 0.0


def test_evaluate_system_scores_a_perfect_system_as_one():
    by_text = {
        row["text"]: TriageExtraction(
            reason=row["reason"],
            urgency=row["urgency"],
            desired_outcome=row["desired_outcome"],
            product=row["product"] or None,
            summary="Resumo.",
        )
        for row in LABELLED
    }

    def handler(request):
        text = request["messages"][-1]["content"]
        return next(e for t, e in by_text.items() if t in text)

    system = ZeroShotSmall(FakeLLM(handler=handler), Settings())

    summary = evaluate_system(system, gold_cases(), model="small").summary

    assert summary["macro_f1"] == pytest.approx(
        sum(1 for r in ComplaintReason if r.value in {c["reason"] for c in LABELLED}) / 5
    )
    assert summary["urgency_accuracy"] == 1.0
    assert summary["desired_outcome_accuracy"] == 1.0
    assert summary["product_accuracy"] == 1.0


def test_human_review_counts_as_a_miss_and_is_reported():
    system = ZeroShotSmall(FakeLLM(handler=lambda request: "lixo"), Settings())

    summary = evaluate_system(system, gold_cases(), model="small").summary

    assert summary["human_review_rate"] == 1.0
    assert summary["macro_f1"] == 0.0
    assert summary["urgency_accuracy"] == 0.0


def test_a_system_that_raises_is_recorded_as_an_error_not_a_crash():
    class Broken:
        name = "broken"

        def triage(self, text):
            raise RuntimeError("boom")

    summary = evaluate_system(Broken(), gold_cases(), model="-").summary

    assert summary["errors"] == 4
    assert summary["macro_f1"] == 0.0


# --- reports --------------------------------------------------------------------------


def test_errors_md_lists_at_most_ten_misclassified_cases_with_blank_comment_lines():
    rows = [
        {**LABELLED[0], "id": str(i), "text": "Não gostei.", "reason": "billing"} for i in range(15)
    ]
    cases = gold_cases(rows)
    evaluation = evaluate_system(KeywordBaseline(), cases, model="-")

    markdown = render_errors_md(evaluation, cases)

    assert markdown.count("**Comment:**") == 10
    assert "**Comment:** \n" in markdown
    assert "Não gostei." in markdown


def test_errors_md_says_so_when_there_are_no_errors():
    cases = gold_cases([LABELLED[1]])
    evaluation = evaluate_system(KeywordBaseline(), cases, model="-")

    assert "No misclassified" in render_errors_md(evaluation, cases)


def test_readme_block_has_one_row_per_system_and_the_confusion_matrix():
    cases = gold_cases()
    evaluations = [evaluate_system(KeywordBaseline(), cases, model="-")]

    block = render_readme_block(evaluations, dataset_note="4 rows")

    assert "| keyword |" in block
    assert "Macro F1" in block and "Cost / 1,000" in block and "p95" in block
    assert "Confusion matrix" in block


def test_run_all_writes_results_errors_and_readme_for_reportable_datasets(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text(f"intro\n{START_MARKER}\nnot run yet\n{END_MARKER}\n", encoding="utf-8")
    results_dir = tmp_path / "results"

    run_all(
        [(KeywordBaseline(), "-")], gold_cases(), "human_reviewed", results_dir, readme, "4 rows"
    )

    saved = json.loads((results_dir / "keyword.json").read_text(encoding="utf-8"))
    assert saved["summary"]["n"] == 4
    assert (results_dir / "errors.md").exists()
    assert "not run yet" not in readme.read_text(encoding="utf-8")


def test_run_all_writes_nothing_for_non_reportable_datasets(tmp_path):
    readme = tmp_path / "README.md"
    original = f"intro\n{START_MARKER}\nnot run yet\n{END_MARKER}\n"
    readme.write_text(original, encoding="utf-8")
    results_dir = tmp_path / "results"

    evaluations = run_all(
        [(KeywordBaseline(), "-")], gold_cases(), "synthetic", results_dir, readme, "x"
    )

    assert len(evaluations) == 1
    assert not results_dir.exists()
    assert readme.read_text(encoding="utf-8") == original


def test_enum_types_used_by_gold_cases_are_the_shared_contract_enums():
    case = gold_cases()[0]

    assert isinstance(case.reason, ComplaintReason)
    assert isinstance(case.urgency, Urgency)
    assert isinstance(case.desired_outcome, DesiredOutcome)
