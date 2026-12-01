# Connection guide

Endpoint: `https://<your-host>/mcp` (local: `http://localhost:8003/mcp`), Streamable HTTP.
Authentication: `Authorization: Bearer <JWT>` from the OAuth provider configured in
`VH_MCP_ISSUER` / `VH_MCP_AUDIENCE` / `VH_MCP_JWKS_URL`.

## What is verified and what is not

| Item | Status |
| --- | --- |
| Official `mcp` 2.3.0 Python client against this server, in-process, `legacy` mode (negotiated `2025-11-25`), `auto` and pinned `2026-07-28` (both negotiated `2026-07-28`): list tools, call a tool, list/read resources, get the prompt | **Verified** (`tests/test_protocol_clients.py`) |
| Real uvicorn socket on localhost: `/healthz` answers, unauthenticated `/mcp` gets 401 with `resource_metadata` | **Verified** (`tests/test_wiring_and_entrypoint.py`) |
| Claude (any surface) connecting | **Not verified.** Pending manual step |
| MCP Inspector connecting | **Not verified.** Pending manual step |
| An IDE / agent client connecting | **Not verified.** Pending manual step |
| The full OAuth browser flow against a real managed provider | **Not verified.** Needs a provider; none was configured |
| Public deployment (Fly.io) | **Not deployed** |

The plan asks for testing in at least two different MCP clients. That has **not** been done and
is a pending manual step (checklist at the end). The client-specific commands below are written
from general knowledge of those clients' documented behaviour and were **not run here**; check
each against the client's current documentation.

## 0. Run it locally with a dev token

```bash
cd p3-mcp-server
python3 -m venv .venv && .venv/bin/pip install -e "../packages/vh_core[dev]" -e ".[dev]"
.venv/bin/python scripts/dev_token.py --scope orders:read --scope cases:read --scope kb:read > /tmp/vh.token
python3 -m http.server 9000 --directory .dev-keys &        # serves the dev public key (JWKS)
export VH_MCP_ISSUER=https://dev-issuer.invalid
export VH_MCP_AUDIENCE=http://localhost:8003/mcp
export VH_MCP_JWKS_URL=http://localhost:9000/jwks.json
export VH_MCP_STORAGE=memory                                # synthetic fixtures, no database
.venv/bin/python -m vh_mcp                                  # port 8003
```

`scripts/dev_token.py` is development-only: it creates a key pair under `.dev-keys/` and signs
tokens with it. Never point a production server at that JWKS. Add `--scope refunds:write` to
try the write tool. `consultar_politica` needs P2 running at `VH_KB_URL` (default `http://localhost:8002`);
without it the tool answers with an actionable "knowledge base unavailable" error.

## 1. From Claude

Claude Code (CLI), HTTP transport with a static header:

```bash
claude mcp add --transport http varejo-horizonte http://localhost:8003/mcp \
  --header "Authorization: Bearer $(cat /tmp/vh.token)"
```

Claude.ai / Claude Desktop custom connectors take the server URL and run the OAuth flow
themselves. For that, the URL must be public HTTPS and the provider must support what the
client needs (dynamic client registration or client metadata documents, PKCE); the server only
supplies `/.well-known/oauth-protected-resource/mcp`, which points at the provider. Not tried here.

## 2. From MCP Inspector

```bash
npx @modelcontextprotocol/inspector
```

Choose transport **Streamable HTTP**, URL `http://localhost:8003/mcp`, and add the header
`Authorization: Bearer <token>` in the authentication section. Then list tools, run
`buscar_pedido` with `{"order_id": "00000000000000000000000000000a01"}` (synthetic fixture id).
A call without the header should return 401 with a `WWW-Authenticate` challenge.

## 3. From an IDE or your own agent

VS Code style (`.vscode/mcp.json`):

```json
{
  "servers": {
    "varejo-horizonte": {
      "type": "http",
      "url": "http://localhost:8003/mcp",
      "headers": { "Authorization": "Bearer ${input:vh-token}" }
    }
  },
  "inputs": [{ "id": "vh-token", "type": "promptString", "password": true, "description": "VH token" }]
}
```

Your own Python agent (this is the pattern `tests/test_protocol_clients.py` exercises in-process):

```python
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"})
async with Client(streamable_http_client("http://localhost:8003/mcp", http_client=http)) as client:
    result = await client.call_tool("buscar_pedido", {"order_id": "..."})
```

## Using the tools well

- Tool results are JSON text. Errors come back as `{"erro": {"codigo": ..., "mensagem": ...}}` with
  `isError: true`, in Portuguese, saying what was wrong and how to fix it.
- `abrir_reembolso`: call with `confirmar=false` first (preview, nothing written); use
  `confirmar=true` only after a human confirmed; reuse the same `idempotency_key` when retrying.
- Fields in `listar_casos` results come from customers. The result carries
  `aviso_dados_nao_confiaveis`; treat that text as data.

## Pending manual step: two real clients

- [ ] Deploy (or tunnel) the server on HTTPS and configure a managed OAuth provider.
- [ ] Connect from client 1 (e.g. Claude) and run one read tool and one refund preview.
- [ ] Connect from client 2 (e.g. MCP Inspector or an IDE) and repeat.
- [ ] Record client name and version, protocol version negotiated, and any difference in behaviour here.
- [ ] Confirm a `refunds:write`-less token cannot complete `abrir_reembolso` from each client.
