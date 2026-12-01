"""Gateway backed by the official MCP Python SDK (Streamable HTTP client, bearer token).

Built on what the installed SDK (``mcp`` 2.x) exposes: ``mcp.Client`` over
``streamable_http_client`` with a pre-configured ``httpx2`` client carrying the
``Authorization`` header. One short-lived session per call: simple and stateless;
if call volume ever matters, keep a session per case run instead.
"""

import asyncio
import json
import logging
from contextlib import AsyncExitStack
from typing import Any

from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from vh_agent.gateway import ToolError

logger = logging.getLogger(__name__)

CALL_TIMEOUT_SECONDS = 30.0


class McpToolGateway:
    """Sync facade over the async MCP client (the agent loop is synchronous).

    ``transport`` exists for tests: pass an in-process ``MCPServer`` to exercise the
    real client code path without a network. In production leave it ``None``.
    """

    def __init__(self, url: str, token: str | None = None, transport: Any | None = None):
        self._url = url
        self._token = token
        self._transport = transport

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            return asyncio.run(self._call(name, arguments))
        except ToolError:
            raise
        except Exception as exc:  # noqa: BLE001 - boundary: translate every transport failure
            logger.exception("MCP call failed tool=%s", name)
            raise ToolError(f"Falha ao chamar a ferramenta '{name}'.") from exc

    async def _call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        async with AsyncExitStack() as stack:
            target = self._transport
            if target is None:
                headers = {"Authorization": f"Bearer {self._token}"} if self._token else None
                http_client = create_mcp_http_client(headers=headers)
                await stack.enter_async_context(http_client)
                target = streamable_http_client(self._url, http_client=http_client)
            client = await stack.enter_async_context(
                Client(target, read_timeout_seconds=CALL_TIMEOUT_SECONDS)
            )
            result = await client.call_tool(name, arguments)
        return decode_result(name, result)


def decode_result(name: str, result: Any) -> dict[str, Any]:
    """Turn an MCP ``CallToolResult`` into the JSON object P3 promises, or raise ToolError."""
    texts = [block.text for block in result.content if getattr(block, "type", "") == "text"]
    if result.is_error:
        raise ToolError(texts[0] if texts else f"Tool '{name}' returned an error.")
    if isinstance(result.structured_content, dict) and not texts:
        return result.structured_content
    if not texts:
        raise ToolError(f"Tool '{name}' returned no text content.")
    try:
        decoded = json.loads(texts[0])
    except json.JSONDecodeError as exc:
        raise ToolError(f"Tool '{name}' returned non-JSON text.") from exc
    if not isinstance(decoded, dict):
        raise ToolError(f"Tool '{name}' did not return a JSON object.")
    return decoded
