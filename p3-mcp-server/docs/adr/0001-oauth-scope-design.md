# ADR 0001 — OAuth: resource server only, one scope per tool, writes separated

Status: accepted

## Context

Several unrelated clients (Claude, an IDE assistant, the P4 agent) must call the same tools,
and one of those tools moves money-adjacent state. The MCP authorization model casts the MCP
server as an OAuth 2.1 *resource server*: tokens come from an authorization server and the
server validates them. The installed SDK (`mcp` 2.3.0) can also act as a full authorization
server, so building one was possible.

## Options

1. **Server is its own authorization server** (SDK `OAuthAuthorizationServerProvider`).
   Fewer moving parts to deploy, but we would own user login, consent, client registration,
   key rotation and token revocation.
2. **Resource server + managed provider** (chosen). The server validates JWTs and publishes
   protected-resource metadata (RFC 9728) that points clients at the provider.
3. **Static API keys.** Simple, but no standard client discovery, no expiry, no per-tool scope.

## Decision

- Option 2. The server checks signature (allow-list of `RS256`/`ES256`; `none` and HMAC are
  rejected at configuration time), `exp`, `iss`, `aud` and requires `sub`. Issuer, audience and
  JWKS URL come from the environment. Verification sits behind a `TokenVerifier` interface; tests
  use a locally generated key pair. There is no switch that turns authentication off.
- **Scopes map one-to-one to tools:** `orders:read` → `buscar_pedido`, `cases:read` →
  `listar_casos`, `kb:read` → `consultar_politica`, `refunds:write` → `abrir_reembolso`.
  Read scopes never imply write; granting `refunds:write` is a separate decision per token.
- The scope is checked **per tool call**, not at the HTTP layer, because a client holding only
  read scopes must still be able to connect and use the read tools. A missing scope therefore
  returns a tool error (Portuguese, says which scope is missing) instead of HTTP 403.
- The token `sub` is the actor in the audit log, the rate-limit key and `requested_by` on refunds.
- `aud` is validated against this server's resource identifier so a token minted for another
  service cannot be replayed here.

## Consequences

- We depend on a provider being configured; local testing uses `scripts/dev_token.py`, clearly dev-only.
- Any valid token can list tools and read policy resources/prompt; only tool *calls* are scope-gated.
  (Hiding tools per scope is a possible hardening.)
- Because scope failures are tool-level results, clients that only look at HTTP status will not
  see them; the audit log records them as `denied`.
- Corporate SSO and a gateway in front are next steps, not part of this decision.
