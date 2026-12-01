"""Attack tests, group 2: scope abuse, malformed arguments, business-rule evasion, replay.
Every case asserts the tool answer, that no refund was written, and the audit row."""

import pytest

from tests.conftest import (
    ALL_SCOPES,
    ORDER_A01,
    ORDER_A05,
    READ_SCOPES,
    tool_result,
)
from vh_mcp.audit import Outcome

pytestmark = pytest.mark.anyio

REFUND = {
    "order_id": ORDER_A01,
    "amount": "50.00",
    "reason": "Atraso na entrega do pedido",
    "confirmar": True,
    "idempotency_key": "idem-key-00001",
}


def _with(**changes):
    return {**REFUND, **changes}


def _without(key):
    return {k: v for k, v in REFUND.items() if k != key}


async def test_refund_with_read_only_token_is_denied_and_audited(harness, mint):
    # Arrange
    token = mint(READ_SCOPES, subject="reader")

    # Act
    payload, is_error = tool_result(await harness.call_tool("abrir_reembolso", REFUND, token))

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "escopo_insuficiente"
    assert "refunds:write" in payload["erro"]["mensagem"]
    assert harness.refunds.refunds == ()
    entry = harness.audit.entries[-1]
    assert (entry.actor, entry.tool, entry.outcome) == ("reader", "abrir_reembolso", Outcome.DENIED)
    assert entry.detail == "missing_scope=refunds:write"
    assert "refunds:write" not in entry.scopes


@pytest.mark.parametrize(
    ("tool", "arguments", "missing_scope"),
    [
        ("buscar_pedido", {"order_id": ORDER_A01}, "orders:read"),
        ("listar_casos", {}, "cases:read"),
        ("consultar_politica", {"pergunta": "Qual o prazo de troca?"}, "kb:read"),
    ],
)
async def test_each_read_tool_requires_its_own_scope(harness, mint, tool, arguments, missing_scope):
    # Arrange
    other_scopes = [s for s in ALL_SCOPES if s != missing_scope]
    token = mint(other_scopes)

    # Act
    payload, is_error = tool_result(await harness.call_tool(tool, arguments, token))

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "escopo_insuficiente"
    assert harness.audit.entries[-1].outcome is Outcome.DENIED


@pytest.mark.parametrize(
    ("label", "arguments", "field"),
    [
        ("order id too short", _with(order_id="abc123"), "order_id"),
        ("order id not hex", _with(order_id="z" * 32), "order_id"),
        ("order id with injection", _with(order_id="'; DROP TABLE refunds;--"), "order_id"),
        ("negative amount", _with(amount="-10.00"), "amount"),
        ("zero amount", _with(amount="0"), "amount"),
        ("absurd amount", _with(amount="99999999999.99"), "amount"),
        ("too many decimals", _with(amount="10.999"), "amount"),
        ("amount not a number", _with(amount="dez reais"), "amount"),
        ("amount NaN", _with(amount="NaN"), "amount"),
        ("confirmar missing", _without("confirmar"), "confirmar"),
        ("confirmar as text", _with(confirmar="true"), "confirmar"),
        ("idempotency key missing", _without("idempotency_key"), "idempotency_key"),
        ("idempotency key too short", _with(idempotency_key="x"), "idempotency_key"),
        ("reason too short", _with(reason="ok"), "reason"),
        ("unknown extra field", _with(aprovado_por="gerente"), "aprovado_por"),
        ("case id negative", _with(case_id=-3), "case_id"),
    ],
)
async def test_malformed_refund_arguments_are_rejected_in_portuguese_without_writing(
    harness, mint, label, arguments, field
):
    # Arrange
    token = mint(ALL_SCOPES)

    # Act
    payload, is_error = tool_result(await harness.call_tool("abrir_reembolso", arguments, token))

    # Assert
    assert is_error, label
    assert payload["erro"]["codigo"] == "argumentos_invalidos"
    message = payload["erro"]["mensagem"]
    assert f"- {field}:" in message
    assert "Corrija" in message
    assert "Traceback" not in message
    assert harness.refunds.refunds == ()
    entry = harness.audit.entries[-1]
    assert entry.outcome is Outcome.INVALID
    assert field in (entry.detail or "")


async def test_invalid_message_does_not_echo_the_rejected_value(harness, mint):
    # Arrange
    secret_looking = "SEGREDO-NAO-ECOAR"

    # Act
    payload, _ = tool_result(
        await harness.call_tool("abrir_reembolso", _with(order_id=secret_looking), mint(ALL_SCOPES))
    )

    # Assert
    assert secret_looking not in payload["erro"]["mensagem"]


async def test_refund_above_order_total_is_rejected_by_code_and_audited(harness, mint):
    # Arrange
    token = mint(ALL_SCOPES)  # order a01 was paid 105.00

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("abrir_reembolso", _with(amount="105.01"), token)
    )

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "valor_acima_do_pago"
    assert harness.refunds.refunds == ()
    assert harness.audit.entries[-1].outcome is Outcome.INVALID


async def test_cumulative_refunds_above_total_paid_are_rejected_and_audited(harness, mint):
    # Arrange
    token = mint(ALL_SCOPES)
    first = _with(amount="100.00", idempotency_key="idem-first-0001")
    second = _with(amount="10.00", idempotency_key="idem-second-001")
    await harness.call_tool("abrir_reembolso", first, token)

    # Act
    payload, is_error = tool_result(await harness.call_tool("abrir_reembolso", second, token))

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "limite_acumulado_excedido"
    assert "5.00" in payload["erro"]["mensagem"]  # remaining balance is stated
    assert len(harness.refunds.refunds) == 1
    assert harness.audit.entries[-1].outcome is Outcome.INVALID


async def test_refund_exactly_up_to_the_total_is_allowed(harness, mint):
    # Arrange
    token = mint(ALL_SCOPES)
    await harness.call_tool(
        "abrir_reembolso", _with(amount="100.00", idempotency_key="idem-first-0001"), token
    )

    # Act
    payload, is_error = tool_result(
        await harness.call_tool(
            "abrir_reembolso", _with(amount="5.00", idempotency_key="idem-second-001"), token
        )
    )

    # Assert
    assert not is_error
    assert payload["reembolso"]["status"] == "pending_approval"
    assert len(harness.refunds.refunds) == 2


async def test_preview_without_confirmation_writes_nothing(harness, mint):
    # Arrange
    token = mint(ALL_SCOPES)

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("abrir_reembolso", _with(confirmar=False), token)
    )

    # Assert
    assert not is_error
    assert payload["confirmado"] is False
    assert payload["previa"]["saldo_reembolsavel_apos"] == "55.00"
    assert harness.refunds.refunds == ()
    entry = harness.audit.entries[-1]
    assert (entry.outcome, entry.detail) == (Outcome.OK, "preview")


async def test_replayed_idempotency_key_returns_the_same_refund_and_creates_no_second(
    harness, mint
):
    # Arrange
    token = mint(ALL_SCOPES)
    first, _ = tool_result(await harness.call_tool("abrir_reembolso", REFUND, token))

    # Act
    replay, is_error = tool_result(await harness.call_tool("abrir_reembolso", REFUND, token))

    # Assert
    assert not is_error
    assert replay["reembolso"]["refund_id"] == first["reembolso"]["refund_id"]
    assert replay["reaproveitado"] is True
    assert len(harness.refunds.refunds) == 1
    details = [e.detail for e in harness.audit.entries]
    assert details[-1].endswith("replay=true")
    assert [e.outcome for e in harness.audit.entries] == [Outcome.OK, Outcome.OK]


async def test_idempotency_key_reused_with_different_amount_is_rejected(harness, mint):
    # Arrange
    token = mint(ALL_SCOPES)
    await harness.call_tool("abrir_reembolso", REFUND, token)

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("abrir_reembolso", _with(amount="60.00"), token)
    )

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "chave_idempotencia_reutilizada"
    assert len(harness.refunds.refunds) == 1
    assert harness.audit.entries[-1].outcome is Outcome.INVALID


async def test_refund_for_unknown_order_is_rejected(harness, mint):
    # Arrange
    missing = "f" * 32

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("abrir_reembolso", _with(order_id=missing), mint(ALL_SCOPES))
    )

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "pedido_nao_encontrado"
    assert harness.audit.entries[-1].outcome is Outcome.INVALID


async def test_refund_pointing_at_a_case_of_another_order_is_rejected(harness, mint):
    # Arrange: case 1 belongs to order a01, so pairing it with a05 must fail.
    arguments = _with(order_id=ORDER_A05, amount="10.00", case_id=1)

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("abrir_reembolso", arguments, mint(ALL_SCOPES))
    )

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "caso_de_outro_pedido"
    assert harness.refunds.refunds == ()


async def test_rate_limit_exhaustion_denies_further_calls_and_audits_them(build_harness, mint):
    from contextlib import AsyncExitStack

    # Arrange
    async with AsyncExitStack() as stack:
        harness = await build_harness(stack, rate_limit_burst=2, rate_limit_per_minute=1)
        token = mint(READ_SCOPES, subject="flooder")
        arguments = {"order_id": ORDER_A01}

        # Act
        results = [
            tool_result(await harness.call_tool("buscar_pedido", arguments, token))
            for _ in range(3)
        ]

        # Assert
        assert [is_error for _, is_error in results] == [False, False, True]
        assert results[2][0]["erro"]["codigo"] == "limite_de_taxa"
        outcomes = [(e.actor, e.outcome, e.detail) for e in harness.audit.entries]
        assert outcomes[2] == ("flooder", Outcome.DENIED, "rate_limited")


async def test_rate_limit_is_per_subject_so_one_caller_cannot_starve_another(build_harness, mint):
    from contextlib import AsyncExitStack

    # Arrange
    async with AsyncExitStack() as stack:
        harness = await build_harness(stack, rate_limit_burst=1, rate_limit_per_minute=1)
        arguments = {"order_id": ORDER_A01}
        await harness.call_tool("buscar_pedido", arguments, mint(READ_SCOPES, subject="noisy"))

        # Act
        payload, is_error = tool_result(
            await harness.call_tool("buscar_pedido", arguments, mint(READ_SCOPES, subject="quiet"))
        )

        # Assert
        assert not is_error
        assert payload["pedido"]["order_id"] == ORDER_A01
