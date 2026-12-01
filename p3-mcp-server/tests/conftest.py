"""Shared fixtures: a locally generated key pair, fake KB, in-memory repositories and the full
ASGI app driven in-process (no sockets, no real LLM, no Postgres)."""

import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

import httpx
import httpx2
import pytest
from dev_token import generate_key_pair, mint_token
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from vh_core import olist
from vh_core.contracts import AskResponse, Citation, SourceKind

from vh_mcp.access.verifier import JwtVerifier, StaticKeyResolver
from vh_mcp.app import Dependencies, build_app
from vh_mcp.audit import InMemoryAuditSink
from vh_mcp.kb import FakeKbClient
from vh_mcp.policies import discover_policies
from vh_mcp.ratelimit import TokenBucketLimiter
from vh_mcp.repositories.memory import (
    InMemoryCaseRepository,
    InMemoryOrderRepository,
    InMemoryRefundRepository,
    load_seed,
)
from vh_mcp.service import ToolService
from vh_mcp.settings import McpSettings

ISSUER = "https://issuer.test"
AUDIENCE = "http://localhost:8003/mcp"
BASE_URL = "http://localhost:8003"
MCP_URL = "/mcp"
ORDER_A01 = "00000000000000000000000000000a01"  # paid 105.00
ORDER_A05 = "00000000000000000000000000000a05"  # paid 276.00 (two payments)
ORDER_A08 = "00000000000000000000000000000a08"  # review text carries a prompt injection
ALL_SCOPES = ["orders:read", "cases:read", "kb:read", "refunds:write"]
READ_SCOPES = ["orders:read", "cases:read", "kb:read"]
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
FAR_FUTURE_BURST = 10_000


@dataclass
class Harness:
    client: httpx.AsyncClient
    audit: InMemoryAuditSink
    refunds: InMemoryRefundRepository
    kb: FakeKbClient
    private_key: Any
    mint: Callable[..., str]
    app: Any

    def sdk_client(self, token: str | None, mode: str = "auto") -> Client:
        """The official SDK client wired to this app in-process (real protocol negotiation)."""
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        http_client = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app), base_url=BASE_URL, headers=headers
        )
        return Client(
            streamable_http_client(BASE_URL + MCP_URL, http_client=http_client), mode=mode
        )

    async def call_tool(
        self, name: str, arguments: dict[str, Any], token: str | None = None
    ) -> httpx.Response:
        return await self.rpc("tools/call", {"name": name, "arguments": arguments}, token)

    async def rpc(self, method: str, params: dict[str, Any], token: str | None) -> httpx.Response:
        headers = dict(MCP_HEADERS)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        return await self.client.post(MCP_URL, json=body, headers=headers)


def tool_result(response: httpx.Response) -> tuple[dict[str, Any], bool]:
    """Decode a tools/call response into (payload, is_error)."""
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    return json.loads(result["content"][0]["text"]), bool(result.get("isError"))


def make_settings(**overrides: Any) -> McpSettings:
    values: dict[str, Any] = {
        "issuer": ISSUER,
        "audience": AUDIENCE,
        "jwks_url": "https://issuer.test/jwks.json",
        "resource_url": AUDIENCE,
        "storage": "memory",
        "policy_dir": "policies",
        "rate_limit_burst": FAR_FUTURE_BURST,
        "rate_limit_per_minute": FAR_FUTURE_BURST,
    }
    values.update(overrides)
    return McpSettings(**values)


@pytest.fixture(scope="session")
def private_key() -> Any:
    return generate_key_pair()


@pytest.fixture
def mint(private_key: Any) -> Callable[..., str]:
    def _mint(scopes: list[str] | None = None, **overrides: Any) -> str:
        options: dict[str, Any] = {
            "subject": "tester",
            "scopes": READ_SCOPES if scopes is None else scopes,
            "issuer": ISSUER,
            "audience": AUDIENCE,
        }
        options.update(overrides)
        return mint_token(private_key, **options)

    return _mint


@pytest.fixture
def kb_answer() -> AskResponse:
    citation = Citation(
        chunk_id="cdc-49",
        source="CDC (Lei 8.078/1990)",
        section="Art. 49",
        kind=SourceKind.LAW,
        quote="O consumidor pode desistir do contrato no prazo de 7 dias.",
    )
    return AskResponse(
        answer="Você pode desistir em até 7 dias.", citations=[citation], abstained=False
    )


@pytest.fixture
def build_harness(
    private_key: Any, mint: Callable[..., str], kb_answer: AskResponse
) -> Callable[..., Any]:
    """Factory so a test can override settings (e.g. a tiny rate limit)."""

    async def _factory(stack: Any, **settings_overrides: Any) -> Harness:
        settings = make_settings(**settings_overrides)
        seed = load_seed(olist.fixtures_dir())
        audit = InMemoryAuditSink()
        refunds = InMemoryRefundRepository()
        kb = FakeKbClient(response=kb_answer)
        verifier = JwtVerifier(
            StaticKeyResolver(private_key.public_key()),
            issuer=ISSUER,
            audience=AUDIENCE,
            algorithms=settings.algorithms,
        )
        deps = Dependencies(
            verifier=verifier,
            audit=audit,
            limiter=TokenBucketLimiter(
                burst=settings.rate_limit_burst, per_minute=settings.rate_limit_per_minute
            ),
            service=ToolService(
                InMemoryOrderRepository(seed.orders),
                InMemoryCaseRepository(seed.cases),
                refunds,
                kb,
            ),
            policies=discover_policies(settings.policy_dir),
        )
        app = build_app(settings, deps)
        await stack.enter_async_context(app.router.lifespan_context(app))
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL)
        stack.push_async_callback(client.aclose)
        return Harness(client, audit, refunds, kb, private_key, mint, app)

    return _factory


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def harness(build_harness: Callable[..., Any]) -> AsyncIterator[Harness]:
    from contextlib import AsyncExitStack

    async with AsyncExitStack() as stack:
        yield await build_harness(stack)
