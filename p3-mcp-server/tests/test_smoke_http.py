"""End-to-end over the in-process ASGI app: the real SDK transport, middleware and dispatcher."""

import pytest

from tests.conftest import ORDER_A01, tool_result

pytestmark = pytest.mark.anyio


async def test_buscar_pedido_returns_order_for_token_with_orders_read(harness, mint):
    # Arrange
    token = mint()

    # Act
    response = await harness.call_tool("buscar_pedido", {"order_id": ORDER_A01}, token)

    # Assert
    payload, is_error = tool_result(response)
    assert not is_error
    assert payload["pedido"]["total_paid"] == "105.00"
    assert payload["reembolsos_anteriores_total"] == "0.00"
