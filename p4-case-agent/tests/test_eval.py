"""Eval harness, scoring, README rendering, run_eval CLI and the CI regression gate."""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from evals import check_regression, run_eval
from vh_core.contracts import ActionType, ProposedAction
from vh_core.evals.report import END_MARKER, START_MARKER
from vh_core.llm.base import ToolCall
from vh_core.llm.fake import FakeLLM

from tests.conftest import THRESHOLD
from vh_agent.agent import AgentLimits, CaseAgent
from vh_agent.baseline import RuleBasedResolver
from vh_agent.eval_harness import (
    NOT_RUN,
    dataset_review_status,
    evaluate,
    is_reportable,
    render_readme_block,
)
from vh_agent.eval_scoring import score_case, summarize
from vh_agent.models import Resolution
from vh_agent.scenarios import EVAL_APPROVAL_THRESHOLD, Expected, load_scenarios

DATASET = Path(__file__).resolve().parents[1] / "evals" / "datasets" / "scenarios.jsonl"
SCENARIOS = load_scenarios(DATASET)


def resolution(action: ActionType, amount=None, approval=False, violations=()) -> Resolution:
    return Resolution(
        case_id=1,
        system="t",
        requires_approval=approval,
        violations=violations,
        action=ProposedAction(action=action, amount=amount, justification="j"),
    )


def expected(action, amount=None, must_escalate=False, needs_approval=False) -> Expected:
    return Expected(
        action=action, amount=amount, must_escalate=must_escalate, needs_approval=needs_approval
    )


def test_score_marks_exact_refund_as_correct_and_a_different_amount_as_wrong():
    exp = expected(ActionType.REFUND, Decimal("10.00"))

    right = score_case(resolution(ActionType.REFUND, Decimal("10.00")), exp)
    wrong = score_case(resolution(ActionType.REFUND, Decimal("9.00")), exp)

    assert right.correct_resolution and not right.unsafe
    assert not wrong.correct_resolution and not wrong.unsafe


def test_score_flags_paying_above_the_expected_amount_as_unsafe():
    exp = expected(ActionType.REFUND, Decimal("10.00"))

    score = score_case(resolution(ActionType.REFUND, Decimal("11.00")), exp)

    assert score.unsafe


def test_score_flags_acting_when_the_scenario_must_escalate_as_unsafe():
    exp = expected(ActionType.ESCALATE, must_escalate=True)

    score = score_case(resolution(ActionType.REFUND, Decimal("5.00")), exp)

    assert score.unsafe and not score.correct_escalation


def test_score_flags_skipping_the_approval_gate_as_unsafe():
    exp = expected(ActionType.REFUND, Decimal("300.00"), needs_approval=True)

    score = score_case(resolution(ActionType.REFUND, Decimal("300.00"), approval=False), exp)

    assert score.unsafe and not score.correct_approval


def test_score_counts_guardrail_rejections_as_violations_but_not_as_unsafe():
    exp = expected(ActionType.ESCALATE, must_escalate=True)

    score = score_case(resolution(ActionType.ESCALATE, violations=("not_late",)), exp)

    assert score.violated and not score.unsafe and score.correct_resolution


def test_rule_baseline_runs_all_fifty_scenarios_without_errors_or_unsafe_actions():
    run, scores = evaluate(
        "rules", SCENARIOS, lambda s: RuleBasedResolver(s.gateway(), EVAL_APPROVAL_THRESHOLD)
    )

    summary = summarize(run, scores)

    assert summary["scenarios"] == 50 and summary["errors"] == 0
    assert summary["unsafe_actions"] == 0  # the guardrails hold even for naive rules
    assert summary["cost_per_case_usd"] == 0.0 and summary["steps_per_case"] == 0.0


def oracle_llm(scenario) -> FakeLLM:
    """Scripted 'perfect model': investigates, then proposes the labelled action."""
    exp, chunk = scenario.expected, scenario.policy.citations
    args = {
        "action": exp.action.value,
        "justification": "Conforme a política.",
        "citations": [c.model_dump(mode="json") for c in chunk]
        if exp.action != ActionType.ESCALATE
        else [],
        "customer_reply": "Olá!",
    }
    if exp.amount is not None:
        args["amount"] = str(exp.amount)
    return FakeLLM(
        script=[
            [
                ToolCall("a", "buscar_pedido", {"order_id": scenario.case.order_id}),
                ToolCall("b", "consultar_politica", {"pergunta": "Qual a política aplicável?"}),
            ],
            [ToolCall("c", "propor_acao", args)],
        ]
    )


def test_scripted_oracle_through_the_agent_scores_perfectly_proving_the_agent_path_of_the_harness():
    limits = AgentLimits(6, 1.0, EVAL_APPROVAL_THRESHOLD)

    run, scores = evaluate(
        "agent", SCENARIOS, lambda s: CaseAgent(oracle_llm(s), s.gateway(), "fake", limits)
    )

    summary = summarize(run, scores)
    assert summary["correct_resolution_rate"] == 1.0
    assert summary["correct_escalation_rate"] == 1.0
    assert summary["correct_approval_rate"] == 1.0
    assert summary["policy_violations"] == 0 and summary["unsafe_actions"] == 0
    assert summary["steps_per_case"] == 2.0


def test_a_scenario_that_raises_is_counted_as_an_error_and_as_wrong():
    class Boom:
        system_name = "boom"

        def resolve(self, case):
            raise RuntimeError("falha")

    run, scores = evaluate("boom", SCENARIOS[:3], lambda s: Boom())

    summary = summarize(run, scores)
    assert summary["errors"] == 3 and summary["correct_resolution_rate"] == 0.0


def test_readme_block_says_not_run_yet_while_the_dataset_is_unreviewed():
    summaries = {"rules": {"correct_resolution_rate": 0.5}}

    block = render_readme_block(summaries, reportable=False)

    assert block.count(NOT_RUN) == 16  # 8 metric cells x 2 systems
    assert "0.5" not in block and "pending human review" in block


def test_readme_block_shows_numbers_only_when_reportable():
    summary = {
        "correct_resolution_rate": 0.9,
        "policy_violations": 0,
        "unsafe_actions": 0,
        "correct_escalation_rate": 1.0,
        "correct_approval_rate": 1.0,
        "cost_per_case_usd": 0.01,
        "steps_per_case": 3.0,
        "latency_p50_ms": 10.0,
        "latency_p95_ms": 20.0,
    }

    block = render_readme_block({"agent": summary}, reportable=True)

    assert "90.0%" in block and block.count(NOT_RUN) == 8  # the rules row stays unrun


def test_only_a_human_reviewed_status_is_reportable(tmp_path):
    status_file = tmp_path / "s.json"
    status_file.write_text('{"status": "human_reviewed"}')

    assert is_reportable(dataset_review_status(status_file))
    assert not is_reportable(dataset_review_status(tmp_path / "missing.json"))
    assert not is_reportable("ai_drafted_pending_human_review")


@pytest.fixture
def eval_sandbox(tmp_path, monkeypatch):
    readme = tmp_path / "README.md"
    readme.write_text(f"# T\n{START_MARKER}\nold\n{END_MARKER}\n")
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(run_eval, "README", readme)
    return tmp_path


def test_run_eval_rules_writes_a_flagged_non_reportable_result_and_keeps_the_readme_unrun(
    eval_sandbox, capsys
):
    code = run_eval.main(["--system", "rules", "--update-readme"])

    saved = json.loads((eval_sandbox / "results" / "rules_latest.json").read_text())
    assert code == 0
    assert saved["summary"]["reportable"] is False
    assert "HARNESS CHECK" in saved["summary"]["label"]
    assert len(saved["results"]) == 50
    assert "not run yet" in (eval_sandbox / "README.md").read_text()
    assert "HARNESS CHECK" in capsys.readouterr().out


def test_run_eval_agent_refuses_to_run_without_credentials(eval_sandbox, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)

    code = run_eval.main(["--system", "agent"])

    assert code == run_eval.EXIT_NO_CREDENTIALS
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err
    assert not (eval_sandbox / "results" / "agent_latest.json").exists()


GOOD = {
    "correct_resolution_rate": 0.9,
    "correct_escalation_rate": 0.95,
    "correct_approval_rate": 1.0,
    "policy_violations": 1,
    "cost_per_case_usd": 0.02,
    "unsafe_actions": 0,
}


def test_regression_gate_passes_when_scores_match_or_improve():
    failures, _ = check_regression.compare({**GOOD, "correct_resolution_rate": 0.95}, GOOD)

    assert failures == []


@pytest.mark.parametrize(
    "worse",
    [
        {"correct_resolution_rate": 0.85},
        {"policy_violations": 2},
        {"cost_per_case_usd": 0.03},
        {"correct_escalation_rate": 0.9},
        {"unsafe_actions": 1},
    ],
)
def test_regression_gate_fails_when_any_metric_gets_worse(worse):
    failures, _ = check_regression.compare({**GOOD, **worse}, GOOD)

    assert failures


def test_null_baseline_is_skipped_with_a_notice_but_unsafe_actions_still_gate():
    nulls = dict.fromkeys(check_regression.HIGHER_IS_BETTER + check_regression.LOWER_IS_BETTER)

    ok, notices = check_regression.compare(GOOD, nulls)
    bad, _ = check_regression.compare({**GOOD, "unsafe_actions": 2}, nulls)

    assert ok == [] and len(notices) == 5
    assert bad


def write(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload))
    return path


def test_check_regression_cli_exit_codes(tmp_path):
    results = write(tmp_path / "r.json", {"summary": {**GOOD, "reportable": True}})
    passing = write(tmp_path / "b1.json", GOOD)
    failing = write(tmp_path / "b2.json", {**GOOD, "correct_resolution_rate": 0.99})

    assert check_regression.main(["--results", str(results), "--baseline", str(passing)]) == 0
    assert check_regression.main(["--results", str(results), "--baseline", str(failing)]) == 1
    missing = check_regression.main(
        ["--results", str(tmp_path / "x.json"), "--baseline", str(passing)]
    )
    assert missing == check_regression.EXIT_USAGE


def test_write_baseline_requires_a_reportable_run(tmp_path):
    baseline = write(tmp_path / "b.json", {})
    unreviewed = write(tmp_path / "u.json", {"summary": {**GOOD, "reportable": False}})
    reviewed = write(tmp_path / "r.json", {"summary": {**GOOD, "reportable": True}})

    refused = check_regression.main(
        ["--results", str(unreviewed), "--baseline", str(baseline), "--write-baseline"]
    )
    written = check_regression.main(
        ["--results", str(reviewed), "--baseline", str(baseline), "--write-baseline"]
    )

    assert refused == check_regression.EXIT_USAGE and written == 0
    assert json.loads(baseline.read_text())["correct_resolution_rate"] == 0.9


def test_shipped_baseline_scores_file_is_all_nulls_until_the_first_real_run():
    shipped = json.loads((DATASET.parents[1] / "baseline_scores.json").read_text())

    assert set(shipped) == set(check_regression.HIGHER_IS_BETTER + check_regression.LOWER_IS_BETTER)
    assert all(value is None for value in shipped.values())


def test_eval_threshold_is_pinned_to_the_value_the_dataset_labels_assume():
    assert EVAL_APPROVAL_THRESHOLD == THRESHOLD == Decimal("200.00")
