"""Gateway double, facts, replies, observability, repositories, panel client, settings."""

from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from vh_core.contracts import ActionType, ComplaintReason, ProposedAction

from tests.conftest import NOW, ORDER_ID, make_case, make_facts, make_order, make_policy
from vh_agent.facts import Situation, classify_situation, to_money
from vh_agent.gateway import InMemoryToolGateway, ToolError
from vh_agent.memory_repos import InMemoryApprovalRepository, InMemoryRunRepository
from vh_agent.models import ApprovalStatus, Resolution, RunOutcome
from vh_agent.observability import summarize
from vh_agent.panel.client import AgentApiClient, PanelApiError
from vh_agent.replies import default_reply
from vh_agent.repositories import ApprovalAlreadyDecidedError, ApprovalNotFoundError
from vh_agent.settings import AgentSettings


def gw() -> InMemoryToolGateway:
    return InMemoryToolGateway(
        orders={ORDER_ID: make_order()}, policy_answer=make_policy(), cases=[make_case()]
    )


# --- in-memory gateway ---------------------------------------------------------


@pytest.mark.parametrize("order_id", ["abc", "A" * 32, "g" * 32, None, 5])
def test_gateway_rejects_malformed_order_ids(order_id):
    with pytest.raises(ToolError):
        gw().call("buscar_pedido", {"order_id": order_id})


def test_gateway_unknown_order_and_unknown_tool_fail_cleanly():
    with pytest.raises(ToolError):
        gw().call("buscar_pedido", {"order_id": "c" * 32})
    with pytest.raises(ToolError):
        gw().call("apagar_tudo", {})


def test_gateway_policy_requires_a_real_question_and_a_configured_kb():
    with pytest.raises(ToolError):
        gw().call("consultar_politica", {"pergunta": "?"})
    with pytest.raises(ToolError):
        InMemoryToolGateway().call("consultar_politica", {"pergunta": "Qual a política?"})


def test_gateway_lists_cases_with_filters_and_validates_limit():
    gateway = gw()

    assert len(gateway.call("listar_casos", {"status": "open"})["casos"]) == 1
    assert gateway.call("listar_casos", {"status": "resolved"})["casos"] == []
    assert "aviso_dados_nao_confiaveis" in gateway.call("listar_casos", {})
    with pytest.raises(ToolError):
        gateway.call("listar_casos", {"limit": 51})


@pytest.mark.parametrize(
    "args",
    [
        {
            "order_id": ORDER_ID,
            "amount": "abc",
            "reason": "r",
            "confirmar": True,
            "idempotency_key": "k",
        },
        {
            "order_id": ORDER_ID,
            "amount": "-1",
            "reason": "r",
            "confirmar": True,
            "idempotency_key": "k",
        },
        {
            "order_id": ORDER_ID,
            "amount": "5",
            "reason": "r",
            "confirmar": "sim",
            "idempotency_key": "k",
        },
        {"order_id": ORDER_ID, "amount": "5", "reason": "r", "confirmar": True},
    ],
)
def test_gateway_refund_validates_its_arguments(args):
    with pytest.raises(ToolError):
        gw().call("abrir_reembolso", args)


def test_gateway_refund_is_idempotent_and_preview_writes_nothing():
    gateway = gw()
    args = {"order_id": ORDER_ID, "amount": "5.00", "reason": "r", "idempotency_key": "k"}

    preview = gateway.call("abrir_reembolso", {**args, "confirmar": False})
    first = gateway.call("abrir_reembolso", {**args, "confirmar": True})
    again = gateway.call("abrir_reembolso", {**args, "confirmar": True})

    assert "preview" in preview and len(gateway.refunds) == 1
    assert first == again and first["reembolso"]["status"] == "pending_approval"


# --- facts ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reason", "text", "expected"),
    [
        (ComplaintReason.LATE_DELIVERY, "me arrependi", Situation.LATE_DELIVERY),
        (ComplaintReason.BILLING, "x", Situation.BILLING_DUPLICATE),
        (ComplaintReason.OTHER, "Quero exercer o Direito de Arrependimento", Situation.REGRET),
        (None, "Desisti", Situation.REGRET),
        (ComplaintReason.OTHER, "tudo ruim", Situation.UNCLEAR),
    ],
)
def test_situation_follows_p1_reason_and_only_refines_other_with_regret_keywords(
    reason, text, expected
):
    assert classify_situation(make_case(reason, text)) is expected


def test_facts_derive_money_dates_and_naive_timestamps_are_read_as_utc():
    order = make_order(total_paid="130.00").model_copy(
        update={"delivered_at": datetime(2026, 3, 18, 12, 0), "estimated_delivery_at": None}
    )

    facts = make_facts(order, prior="30.00")

    assert facts.available_to_refund == Decimal("100.00")
    assert facts.duplicate_charge == Decimal("30.00")
    assert facts.delivered_at.tzinfo is UTC
    assert facts.is_late is False  # no estimate: cannot claim lateness
    assert facts.days_since_delivery() == 2
    assert to_money(Decimal("1.005")) == Decimal("1.01")


def test_available_to_refund_never_goes_negative():
    assert make_facts(prior="999").available_to_refund == Decimal("0.00")


# --- replies --------------------------------------------------------------------


def test_default_replies_are_portuguese_and_format_money_with_a_comma():
    assert "R$ 12,50" in default_reply(ActionType.REFUND, Decimal("12.5"))
    assert "reenviar" in default_reply(ActionType.RESHIP, None)
    assert "atendente" in default_reply(ActionType.ESCALATE, None)


# --- repositories ---------------------------------------------------------------


def test_approval_repository_decides_once_and_lists_only_pending():
    repo = InMemoryApprovalRepository()
    proposal = ProposedAction(action=ActionType.REFUND, amount=Decimal("1.00"), justification="j")
    first, second = repo.create(1, 1, proposal), repo.create(2, 2, proposal)

    repo.decide(first.approval_id, ApprovalStatus.REJECTED, "ana")

    assert [a.approval_id for a in repo.list_pending()] == [second.approval_id]
    with pytest.raises(ApprovalAlreadyDecidedError):
        repo.decide(first.approval_id, ApprovalStatus.APPROVED, "bia")
    with pytest.raises(ApprovalNotFoundError):
        repo.decide(99, ApprovalStatus.APPROVED, "ana")


def make_run(repo, outcome, cost=0.1, steps=2, latency=100.0, failure=None, violations=()):
    resolution = Resolution(
        case_id=1,
        system="agent",
        cost_usd=cost,
        steps=steps,
        latency_ms=latency,
        violations=violations,
        action=ProposedAction(action=ActionType.ESCALATE, justification="j"),
    )
    return repo.add(resolution, outcome, failure)


def test_run_repository_get_update_and_listing():
    repo = InMemoryRunRepository()
    run = make_run(repo, RunOutcome.AWAITING_APPROVAL)

    updated = repo.update_outcome(run.run_id, RunOutcome.RESOLVED, None)

    assert repo.get(run.run_id) == updated and repo.get(99) is None
    assert [r.run_id for r in repo.list_recent(5)] == [run.run_id]


# --- observability --------------------------------------------------------------


def test_observability_summary_reports_success_cost_failures_and_violations():
    repo = InMemoryRunRepository()
    make_run(repo, RunOutcome.RESOLVED, cost=0.1, steps=2, latency=100)
    make_run(
        repo,
        RunOutcome.FAILED,
        cost=0.3,
        steps=4,
        latency=300,
        failure="max_steps",
        violations=("not_late",),
    )

    stats = summarize(repo.list_recent(10))

    assert stats.total == 2 and stats.success_rate == 0.5
    assert stats.total_cost_usd == pytest.approx(0.4) and stats.avg_steps == 3
    assert stats.failure_reasons == {"max_steps": 1} and stats.violations == {"not_late": 1}
    assert stats.latency_p50_ms == 100 and stats.latency_p95_ms == 300


def test_observability_on_no_runs_reports_none_not_zero():
    stats = summarize([])

    assert stats.total == 0 and stats.success_rate is None and stats.avg_cost_usd is None


# --- panel client ---------------------------------------------------------------


def client_with(handler) -> AgentApiClient:
    return AgentApiClient("http://api", "tok", "ana", transport=httpx.MockTransport(handler))


def test_panel_client_sends_the_operator_credentials_and_parses_the_envelope():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        return httpx.Response(200, json={"ok": True, "data": [], "error": None})

    assert client_with(handler).pending_approvals() == []
    assert seen["x-operator-token"] == "tok" and seen["x-operator-id"] == "ana"


def test_panel_client_surfaces_api_errors_as_safe_messages():
    def handler(request):
        return httpx.Response(
            409, json={"ok": False, "data": None, "error": {"code": "x", "message": "Já decidido."}}
        )

    with pytest.raises(PanelApiError, match="Já decidido"):
        client_with(handler).approve(1)


def test_panel_client_handles_transport_failures_and_non_json():
    def boom(request):
        raise httpx.ConnectError("down")

    with pytest.raises(PanelApiError):
        client_with(boom).reject(1)
    with pytest.raises(PanelApiError):
        client_with(lambda r: httpx.Response(502, text="<html>")).recent_runs()


def test_panel_client_lists_runs():
    body = {
        "ok": True,
        "error": None,
        "data": [
            {
                "run_id": 1,
                "case_id": 1,
                "system": "agent",
                "steps": 2,
                "cost_usd": 0.1,
                "latency_ms": 5.0,
                "outcome": "resolved",
                "failure_reason": None,
                "action": "refund",
                "amount": "10.00",
                "violations": [],
                "created_at": NOW.isoformat(),
            }
        ],
    }

    runs = client_with(lambda r: httpx.Response(200, json=body)).recent_runs()

    assert runs[0].outcome is RunOutcome.RESOLVED


# --- settings -------------------------------------------------------------------


def test_settings_read_the_environment_and_keep_secrets_masked(monkeypatch):
    monkeypatch.setenv("VH_AGENT_APPROVAL_THRESHOLD_BRL", "350.50")
    monkeypatch.setenv("VH_AGENT_OPERATOR_TOKEN", "s3cret")

    settings = AgentSettings()

    assert settings.approval_threshold_brl == Decimal("350.50")
    assert "s3cret" not in repr(settings)
    assert settings.operator_token.get_secret_value() == "s3cret"


def test_no_secret_has_a_default(monkeypatch):
    monkeypatch.delenv("VH_AGENT_OPERATOR_TOKEN", raising=False)
    monkeypatch.delenv("VH_AGENT_MCP_TOKEN", raising=False)

    settings = AgentSettings(_env_file=None)

    assert settings.operator_token is None and settings.mcp_token is None
