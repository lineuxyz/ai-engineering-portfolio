"""The official SDK client against the real app, per protocol mode: negotiation, discovery of
tools/resources/prompt, and one tool call. Records which protocol versions truly work."""

import json

import pytest

from tests.conftest import ORDER_A01

pytestmark = pytest.mark.anyio

EXPECTED_TOOLS = {"buscar_pedido", "listar_casos", "consultar_politica", "abrir_reembolso"}
PROTOCOL_MODES = ["legacy", "auto", "2026-07-28"]


@pytest.mark.parametrize("mode", PROTOCOL_MODES)
async def test_sdk_client_lists_tools_and_calls_one_under_each_protocol_mode(harness, mint, mode):
    # Arrange
    client = harness.sdk_client(mint(), mode=mode)

    # Act
    async with client:
        tools = await client.list_tools()
        result = await client.call_tool("buscar_pedido", {"order_id": ORDER_A01})
        negotiated = client.protocol_version

    # Assert
    assert {tool.name for tool in tools.tools} == EXPECTED_TOOLS
    assert not result.is_error
    assert json.loads(result.content[0].text)["pedido"]["order_id"] == ORDER_A01
    print(f"PROTOCOL mode={mode} negotiated={negotiated}")


async def test_sdk_client_reads_policy_resources_and_the_prompt(harness, mint):
    # Arrange
    client = harness.sdk_client(mint(), mode="auto")

    # Act
    async with client:
        resources = await client.list_resources()
        document = await client.read_resource("politica://reembolso")
        prompts = await client.list_prompts()
        prompt = await client.get_prompt(
            "analisar_reclamacao", {"reclamacao": "Atrasou muito.", "order_id": ORDER_A01}
        )

    # Assert
    assert "politica://reembolso" in {str(r.uri) for r in resources.resources}
    assert "Política de reembolso" in document.contents[0].text
    assert [p.name for p in prompts.prompts] == ["analisar_reclamacao"]
    assert "buscar_pedido" in prompt.messages[0].content.text
