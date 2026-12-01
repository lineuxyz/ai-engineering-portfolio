"""Composes the ASGI application: MCP endpoint + OAuth metadata + health, behind the bearer
middleware. Dependencies are injected so tests build the same app with fakes."""

from dataclasses import dataclass

from mcp.server.auth.routes import build_resource_metadata_url, create_protected_resource_routes
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from vh_core.contracts import Scope

from vh_mcp.access.middleware import BearerAuthMiddleware
from vh_mcp.access.verifier import TokenVerifier
from vh_mcp.audit import AuditSink
from vh_mcp.constants import HEALTH_PATH, MCP_PATH, SERVER_NAME
from vh_mcp.dispatcher import ToolDispatcher
from vh_mcp.policies import PolicyDocument
from vh_mcp.ratelimit import TokenBucketLimiter
from vh_mcp.server import build_mcp_server
from vh_mcp.service import ToolService
from vh_mcp.settings import McpSettings

WELL_KNOWN_PREFIX = "/.well-known/"
LOCAL_HOSTS = ["localhost:*", "127.0.0.1:*", "[::1]:*"]
LOCAL_ORIGINS = ["http://localhost:*", "http://127.0.0.1:*", "http://[::1]:*"]


@dataclass(frozen=True)
class Dependencies:
    verifier: TokenVerifier
    audit: AuditSink
    limiter: TokenBucketLimiter
    service: ToolService
    policies: tuple[PolicyDocument, ...]


async def _health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "service": SERVER_NAME})


def _transport_security(settings: McpSettings) -> TransportSecuritySettings:
    """DNS-rebinding protection: only the public host and localhost may address this server."""
    public = settings.public_host
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[*LOCAL_HOSTS, public],
        allowed_origins=[*LOCAL_ORIGINS, f"https://{public}", f"http://{public}"],
    )


def build_app(settings: McpSettings, deps: Dependencies) -> Starlette:
    dispatcher = ToolDispatcher(deps.service, deps.audit, deps.limiter)
    mcp = build_mcp_server(dispatcher, deps.policies, settings.description_version)
    app = mcp.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        transport_security=_transport_security(settings),
    )
    resource_url = AnyHttpUrl(settings.resource_url)
    app.router.routes.extend(
        create_protected_resource_routes(
            resource_url=resource_url,
            authorization_servers=[AnyHttpUrl(settings.issuer)],
            scopes_supported=[scope.value for scope in Scope],
            resource_name=SERVER_NAME,
        )
    )
    app.router.routes.append(Route(HEALTH_PATH, _health, methods=["GET"]))
    app.add_middleware(
        BearerAuthMiddleware,
        verifier=deps.verifier,
        audit=deps.audit,
        resource_metadata_url=str(build_resource_metadata_url(resource_url)),
        public_paths=[HEALTH_PATH],
        public_prefixes=[WELL_KNOWN_PREFIX],
    )
    return app
