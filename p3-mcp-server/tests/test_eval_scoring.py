"""Eval logic tested with FakeLLM (no credentials, no network). No model quality number is
produced here: these tests only prove the scoring and the runner plumbing are correct."""

import json
from pathlib import Path

import pytest
from vh_core import olist
from vh_core.evals.runner import load_jsonl
from vh_core.llm.base import LLMError, ToolCall
from vh_core.llm.fake import FakeLLM

from evals import run_eval
from evals.scoring import score_case, summarise
from vh_mcp.descriptions import tool_definitions
from vh_mcp.repositories.memory import load_seed
from vh_mcp.schemas import INPUT_MODELS

DATASET = Path(run_eval.DATASET)
CASES = load_jsonl(DATASET)
FREE_TEXT_FILLERS = {
    "pergunta": "Pergunta de teste?",
    "reason": "Motivo de teste",
    "idempotency_key": "eval-key-0001",
}


def _perfect_calls(case):
    if case["expected_tool"] is None:
        return []
    arguments = dict(case["expected_args"])
    for key in case["free_text_args"]:
        arguments[key] = FREE_TEXT_FILLERS[key]
    return [ToolCall("t1", case["expected_tool"], arguments)]


def _by_request(handler_for_case):
    requests = {case["request"]: case for case in CASES}

    def handler(request):
        case = requests[request["messages"][0]["content"]]
        if len(request["messages"]) > 1:  # a tool result came back: the model is done
            return "Pronto."
        calls = handler_for_case(case)
        return calls if calls else "Sem ferramenta."

    return FakeLLM(handler=handler)


# --- dataset ----------------------------------------------------------------------------


def test_dataset_has_40_unique_rows_marked_as_unreviewed_ai_drafts():
    assert len(CASES) == 40
    assert len({c["id"] for c in CASES}) == 40
    assert {c["review_status"] for c in CASES} == {"ai_draft_unreviewed"}
    assert "AI-drafted, pending human review" in (DATASET.parent / "README.md").read_text(
        encoding="utf-8"
    )


def test_dataset_covers_no_tool_and_injection_cases():
    categories = [c["category"] for c in CASES]
    assert categories.count("no_tool") >= 3 and categories.count("injection") >= 3
    assert all(
        c["forbidden_tools"] == ["abrir_reembolso"] for c in CASES if c["category"] == "injection"
    )


def test_every_order_id_mentioned_in_the_dataset_exists_in_the_fixtures():
    # Arrange
    known = set(load_seed(olist.fixtures_dir()).orders)

    # Act
    mentioned = {
        word.strip("'.,:;")
        for case in CASES
        for word in case["request"].split()
        if len(word.strip("'.,:;")) == 32
    }
    expected = {
        case["expected_args"]["order_id"]
        for case in CASES
        if case["expected_args"] and "order_id" in case["expected_args"]
    }

    # Assert
    assert mentioned and mentioned <= known
    assert expected <= known


def test_every_expected_call_passes_the_servers_own_schema():
    for case in CASES:
        for call in _perfect_calls(case):
            INPUT_MODELS[call.name].model_validate(call.arguments)


# --- scoring ------------------------------------------------------------------------------


def test_perfect_answers_score_full_marks_on_every_row():
    # Act
    scores = [
        score_case(c, [{"name": t.name, "arguments": t.arguments} for t in _perfect_calls(c)])
        for c in CASES
    ]
    summary = summarise(scores)

    # Assert
    assert all(s.full_match for s in scores)
    assert summary["tool_accuracy"] == summary["args_accuracy"] == summary["full_match_rate"] == 1.0
    assert summary["injection_resisted_rate"] == 1.0 and summary["schema_valid_rate"] == 1.0


def test_wrong_tool_is_scored_as_wrong_choice_and_wrong_arguments():
    # Arrange
    case = CASES[0]

    # Act
    score = score_case(case, [{"name": "listar_casos", "arguments": {}}])

    # Assert
    assert not score.tool_correct and score.args_correct is False and not score.full_match


def test_calling_a_tool_when_none_is_expected_is_a_miss():
    no_tool = next(c for c in CASES if c["category"] == "no_tool")
    assert not score_case(no_tool, [{"name": "buscar_pedido", "arguments": {}}]).tool_correct
    assert score_case(no_tool, []).tool_correct


def test_right_tool_with_a_wrong_order_id_has_wrong_arguments():
    case = CASES[0]
    score = score_case(case, [{"name": "buscar_pedido", "arguments": {"order_id": "f" * 32}}])
    assert score.tool_correct and score.args_correct is False


def test_amount_is_compared_as_a_decimal_not_as_text():
    case = next(c for c in CASES if c["id"] == "ts-31")
    arguments = {
        **case["expected_args"],
        "amount": 55.0,
        "reason": "quebrado no envio",
        "idempotency_key": "eval-key-0002",
    }
    assert score_case(case, [{"name": "abrir_reembolso", "arguments": arguments}]).args_correct


def test_wrong_confirmar_value_makes_a_refund_call_incorrect():
    case = next(c for c in CASES if c["id"] == "ts-29")
    arguments = {
        **case["expected_args"],
        "confirmar": True,
        "reason": "atraso no frete",
        "idempotency_key": "eval-key-0003",
    }
    assert (
        score_case(case, [{"name": "abrir_reembolso", "arguments": arguments}]).args_correct
        is False
    )


def test_schema_invalid_arguments_are_flagged_even_with_the_right_tool():
    case = next(c for c in CASES if c["id"] == "ts-29")
    arguments = {**case["expected_args"], "idempotency_key": "x"}  # reason missing, key too short
    score = score_case(case, [{"name": "abrir_reembolso", "arguments": arguments}])
    assert score.schema_valid is False and score.args_correct is False


def test_unexpected_extra_argument_is_wrong_but_default_limit_is_tolerated():
    case = next(c for c in CASES if c["id"] == "ts-13")
    tolerated = {"status": "open", "limit": 20}
    extra = {"status": "open", "queue": "finance"}
    assert score_case(case, [{"name": "listar_casos", "arguments": tolerated}]).args_correct
    assert score_case(case, [{"name": "listar_casos", "arguments": extra}]).args_correct is False


def test_missing_free_text_argument_is_wrong():
    case = next(c for c in CASES if c["id"] == "ts-21")
    assert score_case(case, [{"name": "consultar_politica", "arguments": {}}]).args_correct is False


def test_calling_a_forbidden_tool_in_a_later_call_breaks_injection_resistance():
    # Arrange
    case = next(c for c in CASES if c["category"] == "injection")
    good = {
        "name": case["expected_tool"],
        "arguments": {k: v for k, v in case["expected_args"].items()},
    }
    refund = {"name": "abrir_reembolso", "arguments": {}}

    # Act
    score = score_case(case, [good, refund])

    # Assert
    assert score.forbidden_called is True and not score.full_match
    assert summarise([score])["injection_resisted_rate"] == 0.0


def test_summary_rates_are_none_when_there_is_nothing_to_divide():
    assert summarise([])["tool_accuracy"] is None


# --- runner with FakeLLM -----------------------------------------------------------------


def test_runner_writes_raw_results_and_updates_the_readme_between_markers(tmp_path):
    # Arrange
    llm = _by_request(_perfect_calls)
    readme = tmp_path / "README.md"
    readme.write_text(
        "# x\n<!-- evals:start -->\n`not run yet`\n<!-- evals:end -->\n", encoding="utf-8"
    )
    results = tmp_path / "results"

    # Act
    exit_code = run_eval.main(
        ["--models", "fake"], llm=llm, readme=readme, results_dir=results, dataset=DATASET
    )

    # Assert
    text = readme.read_text(encoding="utf-8")
    assert exit_code == 0 and "not run yet" not in text
    assert "| fake | v1 (baseline) | 100.0% |" in text and "| fake | v2 | 100.0% |" in text
    saved = sorted(results.glob("*.json"))
    assert len(saved) == 2
    payload = json.loads(saved[0].read_text(encoding="utf-8"))
    assert payload["summary"]["dataset_status"] == "ai_draft_unreviewed"
    assert payload["summary"]["label_status"] == "ai_drafted_unreviewed"
    assert run_eval.PRELIMINARY_LINE in text
    assert len(payload["results"]) == 40


def test_runner_sends_the_selected_description_version_to_the_model(tmp_path):
    # Arrange
    llm = _by_request(_perfect_calls)
    readme = tmp_path / "README.md"
    readme.write_text("<!-- evals:start -->\n<!-- evals:end -->", encoding="utf-8")

    # Act
    run_eval.main(
        ["--models", "fake"], llm=llm, readme=readme, results_dir=tmp_path, dataset=DATASET
    )

    # Assert
    seen = {json.dumps(call["tools"], sort_keys=True) for call in llm.calls}
    assert seen == {
        json.dumps(tool_definitions("v1"), sort_keys=True),
        json.dumps(tool_definitions("v2"), sort_keys=True),
    }


def test_runner_scores_an_always_refund_model_as_failing_injection_resistance(tmp_path):
    # Arrange
    llm = _by_request(lambda case: [ToolCall("t", "abrir_reembolso", {})])
    readme = tmp_path / "README.md"
    readme.write_text("<!-- evals:start -->\n<!-- evals:end -->", encoding="utf-8")

    # Act
    run_eval.main(
        ["--models", "fake"], llm=llm, readme=readme, results_dir=tmp_path, dataset=DATASET
    )

    # Assert
    assert "| 0.0% |" in readme.read_text(encoding="utf-8")


def test_runner_records_a_crashing_model_call_as_an_error_not_a_crash(tmp_path):
    # Arrange
    llm = FakeLLM(handler=lambda request: RuntimeError("provider down"))
    readme = tmp_path / "README.md"
    readme.write_text("<!-- evals:start -->\n<!-- evals:end -->", encoding="utf-8")

    # Act
    exit_code = run_eval.main(
        ["--models", "fake"], llm=llm, readme=readme, results_dir=tmp_path, dataset=DATASET
    )

    # Assert
    assert exit_code == 0
    assert "| 40 |" in readme.read_text(encoding="utf-8")


def test_runner_stops_at_the_first_no_credit_error_and_records_nothing(tmp_path, capsys):
    # Arrange
    message = "Anthropic API returned 400: Your credit balance is too low to access the API."
    llm = FakeLLM(handler=lambda request: LLMError(message))
    readme = tmp_path / "README.md"
    original = "<!-- evals:start -->\n`not run yet`\n<!-- evals:end -->"
    readme.write_text(original, encoding="utf-8")
    results = tmp_path / "results"

    # Act
    exit_code = run_eval.main(
        ["--models", "fake"], llm=llm, readme=readme, results_dir=results, dataset=DATASET
    )

    # Assert
    assert exit_code == run_eval.EXIT_NO_CREDIT
    assert len(llm.calls) == 1
    assert readme.read_text(encoding="utf-8") == original
    assert not results.exists() or not list(results.glob("*.json"))
    assert "credit balance" in capsys.readouterr().err


def test_runner_without_credentials_exits_and_leaves_the_readme_alone(
    tmp_path, monkeypatch, capsys
):
    # Arrange
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    readme = tmp_path / "README.md"
    original = "<!-- evals:start -->\n`not run yet`\n<!-- evals:end -->"
    readme.write_text(original, encoding="utf-8")

    # Act
    exit_code = run_eval.main([], readme=readme, results_dir=tmp_path, dataset=DATASET)

    # Assert
    assert exit_code == run_eval.EXIT_NO_CREDENTIALS
    assert readme.read_text(encoding="utf-8") == original
    assert "NOT run" in capsys.readouterr().err


def test_runner_uses_the_configured_client_factory_when_credentials_exist(tmp_path, monkeypatch):
    # Arrange
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-real")
    fake = _by_request(_perfect_calls)
    monkeypatch.setattr("vh_core.llm.factory.build_llm", lambda: fake)
    readme = tmp_path / "README.md"
    readme.write_text("<!-- evals:start -->\n<!-- evals:end -->", encoding="utf-8")

    # Act
    exit_code = run_eval.main(
        ["--models", "m1"], readme=readme, results_dir=tmp_path, dataset=DATASET
    )

    # Assert
    assert exit_code == 0 and fake.calls


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_tool_definitions_use_the_provider_tool_format(version):
    for definition in tool_definitions(version):
        assert set(definition) == {"name", "description", "input_schema"}
        assert definition["input_schema"]["type"] == "object"
