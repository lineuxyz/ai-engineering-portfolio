"""Happy paths and expected failures of each tool through the full HTTP stack."""

import json

import pytest
from vh_core.contracts import AskResponse

from tests.conftest import ALL_SCOPES, ORDER_A01, ORDER_A05, READ_SCOPES, tool_result
from vh_mcp.audit import Outcome
from vh_mcp.kb import FakeKbClient, KbError

pytestmark = pytest.mark.anyio


async def test_buscar_pedido_sums_every_payment_and_reports_prior_refunds(harness, mint):
    # Arrange
    token = mint(ALL_SCOPES)
    refund = {
        "order_id": ORDER_A05,
        "amount": "76.00",
        "reason": "Cobrança duplicada no cartão",
        "confirmar": True,
        "idempotency_key": "dup-charge-0001",
    }
    await harness.call_tool("abrir_reembolso", refund, token)

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("buscar_pedido", {"order_id": ORDER_A05}, token)
    )

    # Assert
    assert not is_error
    assert payload["pedido"]["total_paid"] == "276.00"
    assert payload["reembolsos_anteriores_total"] == "76.00"
    assert payload["pedido"]["items"][0]["product_category"] == "beleza_saude"


async def test_buscar_pedido_for_unknown_id_explains_how_to_proceed(harness, mint):
    # Act
    payload, is_error = tool_result(
        await harness.call_tool("buscar_pedido", {"order_id": "e" * 32}, mint())
    )

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "pedido_nao_encontrado"
    assert "não invente" in payload["erro"]["mensagem"]
    assert harness.audit.entries[-1].outcome is Outcome.INVALID


async def test_listar_casos_filters_by_queue_and_respects_limit(harness, mint):
    # Act
    payload, _ = tool_result(
        await harness.call_tool("listar_casos", {"queue": "product_quality", "limit": 2}, mint())
    )

    # Assert
    assert 1 <= len(payload["casos"]) <= 2
    assert {c["queue"] for c in payload["casos"]} == {"product_quality"}


async def test_listar_casos_rejects_out_of_range_limit(harness, mint):
    # Act
    payload, is_error = tool_result(await harness.call_tool("listar_casos", {"limit": 500}, mint()))

    # Assert
    assert is_error and "- limit:" in payload["erro"]["mensagem"]
    assert harness.audit.entries[-1].outcome is Outcome.INVALID


async def test_consultar_politica_returns_the_kb_answer_with_citations(harness, mint):
    # Act
    payload, is_error = tool_result(
        await harness.call_tool(
            "consultar_politica", {"pergunta": "Posso desistir da compra?"}, mint()
        )
    )

    # Assert
    assert not is_error
    assert AskResponse.model_validate(payload).citations[0].section == "Art. 49"
    assert harness.kb.requests[0].question == "Posso desistir da compra?"


async def test_consultar_politica_reports_kb_outage_as_an_actionable_error(harness, mint):
    # Arrange
    harness.kb._error = KbError("A base de conhecimento está indisponível. Não invente a política.")

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("consultar_politica", {"pergunta": "Qual o prazo?"}, mint())
    )

    # Assert
    assert is_error and payload["erro"]["codigo"] == "base_indisponivel"
    assert "Não invente" in payload["erro"]["mensagem"]
    assert harness.audit.entries[-1].outcome is Outcome.ERROR


async def test_unexpected_crash_returns_generic_message_and_error_audit_row(harness, mint):
    # Arrange
    def explode(_request):
        raise RuntimeError("secret internal detail: db password=hunter2")

    harness.kb._handler = explode
    harness.kb._response = None

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("consultar_politica", {"pergunta": "Qual o prazo?"}, mint())
    )

    # Assert
    assert is_error and payload["erro"]["codigo"] == "erro_interno"
    assert "hunter2" not in json.dumps(payload)
    assert harness.audit.entries[-1].outcome is Outcome.ERROR


async def test_confirmed_refund_is_recorded_as_pending_for_the_token_subject(harness, mint):
    # Arrange
    arguments = {
        "order_id": ORDER_A01,
        "amount": "20.5",
        "reason": "Frete por atraso na entrega",
        "case_id": 1,
        "confirmar": True,
        "idempotency_key": "frete-atraso-001",
    }

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("abrir_reembolso", arguments, mint(ALL_SCOPES, subject="maria"))
    )

    # Assert
    refund = payload["reembolso"]
    assert not is_error
    assert (refund["status"], refund["requested_by"], refund["amount"]) == (
        "pending_approval",
        "maria",
        "20.50",
    )
    assert refund["case_id"] == 1


async def test_audit_row_keeps_actor_scopes_and_truncated_arguments(harness, mint):
    # Arrange
    long_question = "p" * 1500

    # Act
    await harness.call_tool(
        "consultar_politica", {"pergunta": long_question}, mint(READ_SCOPES, subject="ana")
    )

    # Assert
    entry = harness.audit.entries[-1]
    assert entry.actor == "ana"
    assert entry.scopes == tuple(sorted(READ_SCOPES))
    assert len(entry.arguments["pergunta"]) < len(long_question)


async def test_health_endpoint_is_public(harness):
    # Act
    response = await harness.client.get("/healthz")

    # Assert
    assert response.status_code == 200 and response.json()["status"] == "ok"


async def test_policy_resource_requires_a_valid_token(harness):
    # Act
    response = await harness.rpc("resources/list", {}, token=None)

    # Assert
    assert response.status_code == 401


def test_fake_kb_client_without_script_refuses_to_answer():
    import asyncio

    from vh_core.contracts import AskRequest

    with pytest.raises(AssertionError):
        asyncio.run(FakeKbClient().ask(AskRequest(question="uma pergunta")))
