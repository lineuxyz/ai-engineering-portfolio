"""ASGI middleware that makes the server an OAuth 2.1 resource server.

It validates the bearer token on every request to the MCP endpoint, answers 401 with a
``WWW-Authenticate`` header that points at the protected-resource metadata (RFC 9728 /
RFC 6750), writes an audit row for every rejected request, and hands the verified
``Principal`` to the tool layer through the ASGI scope. Token contents are never logged.
"""

import json
import logging
from collections.abc import Collection
from typing import Any

from anyio import to_thread
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from vh_mcp.access.verifier import ANONYMOUS_ACTOR, AuthError, TokenVerifier
from vh_mcp.audit import AuditEntry, AuditSink, Outcome, record_safely, redact_arguments
from vh_mcp.constants import AUDIT_MAX_BODY_BYTES, AUDIT_MAX_TOOL_NAME_CHARS
from vh_mcp.ratelimit import UnauthenticatedAuditLimiter

logger = logging.getLogger(__name__)

UNKNOWN_CLIENT = "unknown"

PRINCIPAL_SCOPE_KEY = "vh.principal"
BEARER_PREFIX = "bearer "
UNAUTHORIZED = 401

# ASCII-only texts for the WWW-Authenticate header (HTTP headers are not UTF-8 safe).
HEADER_DESCRIPTIONS: dict[str, str] = {
    "expired": "The access token expired",
    "wrong_audience": "The access token audience does not match this server",
    "wrong_issuer": "The access token issuer is not trusted",
    "bad_signature": "The access token signature is invalid",
    "missing_claim": "The access token lacks required claims",
    "bad_algorithm": "The access token algorithm is not accepted",
    "malformed": "The access token is malformed",
}
DEFAULT_HEADER_DESCRIPTION = "The access token is invalid"


def _authorization_token(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name.lower() == b"authorization":
            text = value.decode("latin-1")
            if text.lower().startswith(BEARER_PREFIX):
                return text[len(BEARER_PREFIX) :].strip() or None
    return None


def _client_address(scope: Scope) -> str:
    client = scope.get("client")
    return str(client[0]) if client else UNKNOWN_CLIENT


async def _read_body(receive: Receive) -> bytes:
    """Read (a bounded part of) the request body so a rejected call can still be audited."""
    chunks: list[bytes] = []
    size = 0
    while size < AUDIT_MAX_BODY_BYTES:
        message = await receive()
        if message["type"] != "http.request":
            break
        chunk = message.get("body", b"")
        chunks.append(chunk)
        size += len(chunk)
        if not message.get("more_body", False):
            break
    return b"".join(chunks)[:AUDIT_MAX_BODY_BYTES]


def describe_rpc(body: bytes) -> tuple[str, dict[str, Any]]:
    """Best-effort ``(tool_or_method, arguments)`` of a JSON-RPC body for the audit row."""
    try:
        message = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return "mcp:unparseable", {}
    if not isinstance(message, dict):
        return "mcp:unparseable", {}
    method = str(message.get("method", "unknown"))
    params = message.get("params")
    if method == "tools/call" and isinstance(params, dict) and isinstance(params.get("name"), str):
        arguments = params.get("arguments")
        return params["name"], arguments if isinstance(arguments, dict) else {}
    return f"mcp:{method}", {}


class BearerAuthMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        verifier: TokenVerifier,
        audit: AuditSink,
        resource_metadata_url: str,
        public_paths: Collection[str] = (),
        public_prefixes: Collection[str] = (),
        audit_limiter: UnauthenticatedAuditLimiter | None = None,
    ):
        self._audit_limiter = audit_limiter or UnauthenticatedAuditLimiter()
        self._app = app
        self._verifier = verifier
        self._audit = audit
        self._metadata_url = resource_metadata_url
        self._public_paths = frozenset(public_paths)
        self._public_prefixes = tuple(public_prefixes)

    def _is_public(self, path: str) -> bool:
        return path in self._public_paths or path.startswith(self._public_prefixes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self._is_public(scope["path"]):
            await self._app(scope, receive, send)
            return
        token = _authorization_token(scope)
        if token is None:
            error = AuthError("missing_token", "Credencial ausente.")
            await self._reject(scope, receive, send, error, with_error_code=False)
            return
        try:
            principal = await to_thread.run_sync(self._verifier.verify, token)
        except AuthError as error:
            await self._reject(scope, receive, send, error)
            return
        await self._app({**scope, PRINCIPAL_SCOPE_KEY: principal}, receive, send)

    async def _reject(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        error: AuthError,
        with_error_code: bool = True,
    ) -> None:
        body = await _read_body(receive) if scope["method"] == "POST" else b""
        tool, arguments = describe_rpc(body) if body else ("mcp:request", {})
        client = _client_address(scope)
        if self._audit_limiter.allow(client):
            record_safely(
                self._audit,
                AuditEntry(
                    actor=ANONYMOUS_ACTOR,
                    scopes=(),
                    tool=tool[:AUDIT_MAX_TOOL_NAME_CHARS],
                    arguments=redact_arguments(arguments),
                    outcome=Outcome.DENIED,
                    detail=f"auth_{error.reason}",
                ),
            )
        logger.info("request rejected reason=%s status=%s", error.reason, error.status)
        await self._respond(send, error, with_error_code)

    async def _respond(self, send: Send, error: AuthError, with_error_code: bool) -> None:
        parts = []
        if error.status == UNAUTHORIZED:
            if with_error_code:
                description = HEADER_DESCRIPTIONS.get(error.reason, DEFAULT_HEADER_DESCRIPTION)
                parts += ['error="invalid_token"', f'error_description="{description}"']
            parts.append(f'resource_metadata="{self._metadata_url}"')
        headers = [(b"content-type", b"application/json")]
        if parts:
            headers.append((b"www-authenticate", f"Bearer {', '.join(parts)}".encode("ascii")))
        payload = json.dumps({"erro": error.public_message}, ensure_ascii=False).encode()
        start: Message = {"type": "http.response.start", "status": error.status, "headers": headers}
        await send(start)
        await send({"type": "http.response.body", "body": payload})
