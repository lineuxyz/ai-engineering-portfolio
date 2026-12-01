"""McpToolGateway through the real MCP client against an in-process MCPServer (no network)."""

import json

import pytest
from mcp.server.mcpserver import MCPServer

from vh_agent.gateway import ToolError
from vh_agent.mcp_gateway import McpToolGateway


def _server() -> MCPServer:
    server = MCPServer("p3-double")

    @server.tool()
    def buscar_pedido(order_id: str) -> str:
        return json.dumps({"pedido": {"order_id": order_id}, "reembolsos_anteriores_total": "0"})

    @server.tool()
    def quebrada() -> str:
        raise ValueError("falha controlada")

    @server.tool()
    def nao_json() -> str:
        return "isto não é json"

    @server.tool()
    def lista() -> str:
        return json.dumps([1, 2])

    return server


def test_call_decodes_json_object_from_text_content():
    # Arrange
    gateway = McpToolGateway("http://unused/mcp", transport=_server())

    # Act
    result = gateway.call("buscar_pedido", {"order_id": "a" * 32})

    # Assert
    assert result["pedido"]["order_id"] == "a" * 32


def test_call_turns_tool_error_result_into_tool_error():
    gateway = McpToolGateway("http://unused/mcp", transport=_server())

    with pytest.raises(ToolError):
        gateway.call("quebrada", {})


@pytest.mark.parametrize("tool", ["nao_json", "lista"])
def test_call_rejects_text_that_is_not_a_json_object(tool):
    gateway = McpToolGateway("http://unused/mcp", transport=_server())

    with pytest.raises(ToolError):
        gateway.call(tool, {})


def test_call_translates_unknown_tool_into_tool_error_without_leaking_internals():
    gateway = McpToolGateway("http://unused/mcp", transport=_server())

    with pytest.raises(ToolError) as caught:
        gateway.call("inexistente", {})

    assert "Traceback" not in str(caught.value)


def test_call_to_unreachable_server_raises_tool_error():
    gateway = McpToolGateway("http://127.0.0.1:9/mcp", token="x")

    with pytest.raises(ToolError):
        gateway.call("buscar_pedido", {"order_id": "a" * 32})
