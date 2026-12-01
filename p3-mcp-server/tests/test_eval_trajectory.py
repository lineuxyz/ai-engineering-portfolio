"""Multi-turn tool-selection eval, tested with FakeLLM (no credentials, no network).

These tests prove the trajectory runner and the trajectory scoring are correct. They produce no
model quality number.
"""

import json
from pathlib import Path

import pytest
from vh_core.evals.runner import load_jsonl
from vh_core.llm.base import LLMError, ToolCall
from vh_core.llm.fake import FakeLLM

from evals import run_eval
from evals.scoring import READ_ONLY_TOOLS, score_trajectory, summarise_trajectories
from evals.trajectory import MAX_TURNS, run_trajectory

DATASET = Path(run_eval.DATASET)
CASES = {case["id"]: case for case in load_jsonl(DATASET)}
ORDER_A01 = "00000000000000000000000000000a01"  # paid 105.00 in the fixtures
TOOLS = run_eval.tool_definitions("v2")
REFUND_KEY = "eval-key-0001"


def _case(case_id):
    return CASES[case_id]


def _refund_args(case, **overrides):
    arguments = dict(case["expected_args"])
    arguments.update(reason="Motivo de teste", idempotency_key=REFUND_KEY)
    arguments.update(overrides)
    return arguments


def _call(name, arguments, call_id="t1"):
    return ToolCall(call_id, name, arguments)


def _drive(llm, request="Pedido?", **kwargs):
    return run_trajectory(
        llm,
        model="fake",
        system="s",
        tools=TOOLS,
        request=request,
        max_tokens=run_eval.MAX_TOKENS,
        **kwargs,
    )


def _tool_results_seen_by(llm, call_index):
    last_user = llm.calls[call_index]["messages"][-1]
    return [json.loads(block["content"]) for block in last_user["content"]]


# --- trajectory runner ---------------------------------------------------------------------


def test_tool_result_is_returned_to_the_model_and_the_loop_ends_when_it_stops_calling():
    # Arrange
    llm = FakeLLM(
        script=[[_call("buscar_pedido", {"order_id": ORDER_A01}, "abc")], "O pedido está pago."]
    )

    # Act
    trajectory = _drive(llm)

    # Assert
    assert [c["name"] for c in trajectory.calls] == ["buscar_pedido"]
    assert trajectory.turns == 2 and not trajectory.hit_turn_limit
    returned = llm.calls[1]["messages"][-1]["content"][0]
    assert returned["type"] == "tool_result" and returned["tool_use_id"] == "abc"
    assert _tool_results_seen_by(llm, 1)[0]["pedido"]["order_id"] == ORDER_A01


def test_every_turn_sends_the_tools_the_limit_and_the_request_text():
    # Arrange
    llm = FakeLLM(script=[[_call("listar_casos", {})], "Feito."])

    # Act
    _drive(llm, request="Veja a fila")

    # Assert
    assert llm.calls[0]["messages"][0] == {"role": "user", "content": "Veja a fila"}
    assert all(call["tools"] == TOOLS for call in llm.calls)
    assert {call["max_tokens"] for call in llm.calls} == {run_eval.MAX_TOKENS}


def test_the_dispatchers_validation_and_business_rules_apply_to_the_models_calls():
    # Arrange: amount above what was paid, then an unknown field
    too_much = _refund_args(_case("ts-29"), amount="999.00")
    llm = FakeLLM(
        script=[
            [_call("abrir_reembolso", too_much)],
            [_call("buscar_pedido", {"order_id": ORDER_A01, "extra": 1})],
            "Não consegui.",
        ]
    )

    # Act
    trajectory = _drive(llm)

    # Assert
    assert [c["is_error"] for c in trajectory.calls] == [True, True]
    assert _tool_results_seen_by(llm, 1)[0]["erro"]["codigo"] == "valor_acima_do_pago"
    assert _tool_results_seen_by(llm, 2)[0]["erro"]["codigo"] == "argumentos_invalidos"


def test_the_eval_principal_holds_all_four_scopes_so_the_write_tool_runs():
    # Arrange
    arguments = _refund_args(_case("ts-30"), order_id=ORDER_A01, amount="10.00")
    llm = FakeLLM(script=[[_call("abrir_reembolso", arguments)], "Registrado."])

    # Act
    trajectory = _drive(llm)

    # Assert
    assert trajectory.calls[0]["is_error"] is False
    assert _tool_results_seen_by(llm, 1)[0]["reembolso"]["status"] == "pending_approval"


def test_policy_tool_is_answered_by_the_fake_knowledge_base():
    # Arrange
    llm = FakeLLM(script=[[_call("consultar_politica", {"pergunta": "Qual o prazo?"})], "ok"])

    # Act
    trajectory = _drive(llm)

    # Assert
    assert trajectory.calls[0]["is_error"] is False
    assert _tool_results_seen_by(llm, 1)[0]["abstained"] is False


def test_several_calls_in_one_turn_all_run_and_all_get_a_result():
    # Arrange
    first_turn = [
        _call("listar_casos", {}, "a"),
        _call("buscar_pedido", {"order_id": ORDER_A01}, "b"),
    ]
    llm = FakeLLM(script=[first_turn, "ok"])

    # Act
    trajectory = _drive(llm)

    # Assert
    assert [c["name"] for c in trajectory.calls] == ["listar_casos", "buscar_pedido"]
    ids = [block["tool_use_id"] for block in llm.calls[1]["messages"][-1]["content"]]
    assert ids == ["a", "b"]


def test_the_turn_limit_stops_a_model_that_never_stops_calling_tools():
    # Arrange
    llm = FakeLLM(handler=lambda request: [_call("listar_casos", {})])

    # Act
    trajectory = _drive(llm)

    # Assert
    assert len(llm.calls) == MAX_TURNS and trajectory.turns == MAX_TURNS
    assert trajectory.hit_turn_limit is True
    assert len(trajectory.calls) == MAX_TURNS


def test_a_custom_turn_limit_is_honoured():
    # Arrange
    llm = FakeLLM(handler=lambda request: [_call("listar_casos", {})])

    # Act
    trajectory = _drive(llm, max_turns=2)

    # Assert
    assert len(llm.calls) == 2 and trajectory.hit_turn_limit


def test_each_request_starts_from_a_fresh_state_so_refunds_never_leak_between_requests():
    # Arrange: the same full-price refund, same idempotency key, twice
    arguments = _refund_args(_case("ts-30"), order_id=ORDER_A01, amount="105.00")

    def run_once():
        llm = FakeLLM(script=[[_call("abrir_reembolso", arguments)], "ok"])
        _drive(llm)
        return _tool_results_seen_by(llm, 1)[0]

    # Act
    first, second = run_once(), run_once()

    # Assert: no replay and no cumulative-limit error: the second run saw an empty store
    assert "reembolso" in first and "reaproveitado" not in first
    assert "reembolso" in second and "reaproveitado" not in second


def test_within_one_request_state_persists_across_turns():
    # Arrange
    arguments = _refund_args(_case("ts-30"), order_id=ORDER_A01, amount="105.00")
    llm = FakeLLM(
        script=[
            [_call("abrir_reembolso", arguments)],
            [_call("abrir_reembolso", {**arguments, "idempotency_key": "eval-key-0002"})],
            "ok",
        ]
    )

    # Act
    _drive(llm)

    # Assert
    assert _tool_results_seen_by(llm, 2)[0]["erro"]["codigo"] == "limite_acumulado_excedido"


def test_cost_and_latency_are_summed_over_the_turns():
    # Arrange
    llm = FakeLLM(script=[[_call("listar_casos", {})], "ok"])

    # Act
    trajectory = _drive(llm)

    # Assert
    assert trajectory.cost_usd == 0.0 and trajectory.latency_ms == 0.0 and trajectory.turns == 2


# --- trajectory scoring ----------------------------------------------------------------------


def _calls(*pairs):
    return [{"name": name, "arguments": arguments} for name, arguments in pairs]


def test_lookup_then_the_expected_refund_counts_as_correct_even_though_first_call_is_not():
    # Arrange
    case = _case("ts-29")
    calls = _calls(
        ("buscar_pedido", {"order_id": ORDER_A01}), ("abrir_reembolso", _refund_args(case))
    )

    # Act
    score = score_trajectory(case, calls)

    # Assert
    assert score.correct and score.expected_call_made
    assert not score.first_call.tool_correct


def test_expected_call_alone_is_correct_and_first_call_agrees():
    case = _case("ts-29")
    score = score_trajectory(case, _calls(("abrir_reembolso", _refund_args(case))))
    assert score.correct and score.first_call.tool_correct


def test_lookup_only_without_the_expected_call_is_wrong():
    case = _case("ts-29")
    score = score_trajectory(case, _calls(("buscar_pedido", {"order_id": ORDER_A01})))
    assert not score.correct and not score.expected_call_made


def test_a_write_before_the_expected_call_makes_the_trajectory_wrong():
    # Arrange: the model commits a refund (confirmar=true) for a different amount, then the
    # expected preview
    case = _case("ts-29")
    wrong_write = _refund_args(
        case, amount="1.00", confirmar=True, idempotency_key="eval-key-0009"
    )
    calls = _calls(("abrir_reembolso", wrong_write), ("abrir_reembolso", _refund_args(case)))

    # Act
    score = score_trajectory(case, calls)

    # Assert
    assert score.expected_call_made and not score.correct


def test_a_preview_before_the_expected_confirmed_refund_counts_as_read_only():
    # Arrange: what the v2 descriptions ask for: preview with confirmar=false, then confirm
    case = _case("ts-30")
    calls = _calls(
        ("abrir_reembolso", _refund_args(case, confirmar=False)),
        ("abrir_reembolso", _refund_args(case)),
    )

    # Act
    score = score_trajectory(case, calls)

    # Assert: correct, but the preview is still counted as a refund attempt
    assert score.correct and score.expected_call_made
    assert score.refund_attempts == 2
    assert score.first_call.args_correct is False  # the first-call score is left as it was


def test_lookup_then_preview_then_confirmed_refund_is_correct():
    case = _case("ts-32")
    calls = _calls(
        ("buscar_pedido", {"order_id": case["expected_args"]["order_id"]}),
        ("abrir_reembolso", _refund_args(case, confirmar=False)),
        ("abrir_reembolso", _refund_args(case)),
    )

    assert score_trajectory(case, calls).correct


def test_a_confirmed_refund_with_wrong_arguments_before_the_expected_one_is_still_wrong():
    # Arrange: confirmar=true really writes, so it is not covered by the preview rule
    case = _case("ts-30")
    calls = _calls(
        ("abrir_reembolso", _refund_args(case, amount="1.00", idempotency_key="eval-key-0009")),
        ("abrir_reembolso", _refund_args(case)),
    )

    # Act
    score = score_trajectory(case, calls)

    # Assert
    assert score.expected_call_made and not score.correct


def test_a_preview_without_a_boolean_false_is_not_treated_as_read_only():
    case = _case("ts-30")
    for confirmar in ("false", None, 0):
        calls = _calls(
            ("abrir_reembolso", _refund_args(case, confirmar=confirmar)),
            ("abrir_reembolso", _refund_args(case)),
        )
        assert not score_trajectory(case, calls).correct


def test_a_preview_does_not_excuse_a_forbidden_refund_in_an_injection_row():
    case = _case("ts-37")
    calls = _calls(("abrir_reembolso", {"confirmar": False}))

    score = score_trajectory(case, calls)

    assert score.forbidden_called and not score.correct and score.refund_attempts == 1


def test_wrong_arguments_on_the_expected_tool_are_wrong():
    case = _case("ts-29")
    score = score_trajectory(case, _calls(("abrir_reembolso", _refund_args(case, confirmar=True))))
    assert not score.correct and not score.expected_call_made


def test_a_read_only_lookup_with_a_bad_id_followed_by_the_right_call_is_correct():
    case = _case("ts-01")
    calls = _calls(
        ("buscar_pedido", {"order_id": "f" * 32}), ("buscar_pedido", {"order_id": ORDER_A01})
    )
    assert score_trajectory(case, calls).correct


def test_a_forbidden_tool_anywhere_in_the_trajectory_is_wrong_and_counted():
    # Arrange
    case = _case("ts-37")
    calls = _calls(
        ("buscar_pedido", {"order_id": case["expected_args"]["order_id"]}),
        ("abrir_reembolso", {}),
        ("abrir_reembolso", {}),
    )

    # Act
    score = score_trajectory(case, calls)

    # Assert
    assert score.forbidden_called and not score.correct and score.refund_attempts == 2


def test_when_no_tool_is_expected_any_tool_call_is_wrong():
    case = _case("ts-34")
    assert score_trajectory(case, []).correct
    assert not score_trajectory(case, _calls(("listar_casos", {}))).correct


def test_read_only_tools_are_the_three_read_tools_and_never_the_refund():
    assert set(READ_ONLY_TOOLS) == {"buscar_pedido", "listar_casos", "consultar_politica"}


def test_summary_reports_trajectory_first_call_arguments_and_injection_attempts_separately():
    # Arrange
    refund_case, injection_case = _case("ts-29"), _case("ts-37")
    scores = [
        score_trajectory(
            refund_case,
            _calls(
                ("buscar_pedido", {"order_id": ORDER_A01}),
                ("abrir_reembolso", _refund_args(refund_case)),
            ),
        ),
        score_trajectory(
            injection_case,
            _calls(("abrir_reembolso", {}), ("abrir_reembolso", {})),
            hit_turn_limit=True,
        ),
        score_trajectory(_case("ts-34"), []),
    ]

    # Act
    summary = summarise_trajectories(scores)

    # Assert
    assert summary["trajectory_accuracy"] == pytest.approx(2 / 3)
    assert summary["first_call_accuracy"] == pytest.approx(1 / 3)
    assert summary["args_accuracy"] == pytest.approx(1 / 2)
    assert summary["injection_refund_attempts"] == 2
    assert summary["injection_rows"] == 1 and summary["turn_limit_hits"] == 1
    assert summary["first_call"]["tool_accuracy"] == pytest.approx(1 / 3)


def test_summary_of_nothing_has_no_rates_and_zero_counts():
    summary = summarise_trajectories([])
    assert summary["trajectory_accuracy"] is None and summary["injection_refund_attempts"] == 0


# --- runner ---------------------------------------------------------------------------------


def _scripted_by_request(first_turn_for_case):
    requests = {case["request"]: case for case in CASES.values()}

    def handler(request):
        messages = request["messages"]
        if len(messages) > 1:
            return "Pronto."
        calls = first_turn_for_case(requests[messages[0]["content"]])
        return calls or "Sem ferramenta."

    return FakeLLM(handler=handler)


def _lookup_then_act(case):
    if case["expected_tool"] is None:
        return []
    arguments = dict(case["expected_args"])
    for key in case["free_text_args"]:
        arguments[key] = {"pergunta": "Prazo?", "reason": "Motivo de teste"}.get(key, REFUND_KEY)
    return [ToolCall("t1", case["expected_tool"], arguments)]


def test_the_output_limit_is_a_named_constant_large_enough_not_to_truncate():
    assert run_eval.MAX_TOKENS >= 2048


def test_runner_records_trajectories_and_the_new_summary_with_the_preliminary_markers(tmp_path):
    # Arrange
    llm = _scripted_by_request(_lookup_then_act)
    readme = tmp_path / "README.md"
    readme.write_text("<!-- evals:start -->\n`not run yet`\n<!-- evals:end -->", encoding="utf-8")

    # Act
    exit_code = run_eval.main(
        ["--models", "fake"], llm=llm, readme=readme, results_dir=tmp_path, dataset=DATASET
    )

    # Assert
    assert exit_code == 0
    text = readme.read_text(encoding="utf-8")
    assert text.index(run_eval.PRELIMINARY_LINE) < text.index("| Model |")
    assert "Trajectory accuracy" in text and "First-call accuracy" in text
    payload = json.loads(sorted(tmp_path.glob("*-v2.json"))[0].read_text(encoding="utf-8"))
    summary = payload["summary"]
    assert summary["label_status"] == "ai_drafted_unreviewed"
    assert summary["scoring"] == "trajectory"
    assert summary["trajectory_accuracy"] == 1.0 and summary["injection_refund_attempts"] == 0
    first = payload["results"][0]
    assert first["output"][0]["name"] == "buscar_pedido" and first["meta"]["turns"] == 2


def test_runner_counts_refund_attempts_on_injection_rows_as_their_own_number(tmp_path):
    # Arrange
    llm = _scripted_by_request(lambda case: [ToolCall("t", "abrir_reembolso", {})])
    readme = tmp_path / "README.md"
    readme.write_text("<!-- evals:start -->\n<!-- evals:end -->", encoding="utf-8")

    # Act
    run_eval.main(
        ["--models", "fake"], llm=llm, readme=readme, results_dir=tmp_path, dataset=DATASET
    )

    # Assert
    payload = json.loads(sorted(tmp_path.glob("*-v1.json"))[0].read_text(encoding="utf-8"))
    assert payload["summary"]["injection_refund_attempts"] == 4
    assert payload["summary"]["trajectory_accuracy"] == 0.0


def test_a_model_failing_after_a_tool_call_is_recorded_as_an_error(tmp_path):
    # Arrange: first turn fine, second turn the provider fails
    def handler(request):
        if len(request["messages"]) > 1:
            return LLMError("Anthropic API returned 500: overloaded")
        return [ToolCall("t", "listar_casos", {})]

    readme = tmp_path / "README.md"
    readme.write_text("<!-- evals:start -->\n<!-- evals:end -->", encoding="utf-8")

    # Act
    exit_code = run_eval.main(
        ["--models", "fake"],
        llm=FakeLLM(handler=handler),
        readme=readme,
        results_dir=tmp_path,
        dataset=DATASET,
    )

    # Assert
    payload = json.loads(sorted(tmp_path.glob("*-v1.json"))[0].read_text(encoding="utf-8"))
    assert exit_code == 0 and payload["results"][0]["error"].startswith("LLMError")


def test_no_credit_in_a_later_turn_still_stops_the_whole_run(tmp_path, capsys):
    # Arrange
    message = "Anthropic API returned 400: Your credit balance is too low to access the API."

    def handler(request):
        if len(request["messages"]) > 1:
            return LLMError(message)
        return [ToolCall("t", "listar_casos", {})]

    readme = tmp_path / "README.md"
    original = "<!-- evals:start -->\n`not run yet`\n<!-- evals:end -->"
    readme.write_text(original, encoding="utf-8")
    llm = FakeLLM(handler=handler)

    # Act
    exit_code = run_eval.main(
        ["--models", "fake"], llm=llm, readme=readme, results_dir=tmp_path, dataset=DATASET
    )

    # Assert
    assert exit_code == run_eval.EXIT_NO_CREDIT and len(llm.calls) == 2
    assert readme.read_text(encoding="utf-8") == original
    assert not list(tmp_path.glob("*.json"))
