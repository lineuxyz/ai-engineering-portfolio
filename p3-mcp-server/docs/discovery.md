# Discovery brief — P3, the client's MCP server

**Client:** Varejo Horizonte (fictional e-commerce, Brazil). **Phase:** 3 of 4 (P1 triage, P2 knowledge base, **P3 MCP server**, P4 case agent).

## Problem

Every AI tool the support team wants to try needs its own integration with orders, tickets and
policies. Each integration repeats the hard parts (authentication, what the tool may write,
who did what) and each one is a separate place for a mistake to reach customer money.

## Users

| Who | What they need |
| --- | --- |
| Support attendants using Claude or an IDE assistant | Look up an order or the case queue, ask the policy base, request a refund without leaving the chat |
| The P4 case agent (built next) | A stable, typed tool surface it can be given a *limited* token for |
| The client's engineers | One audited door to the store's systems instead of N integrations |

## Proposal

One remote MCP server (Streamable HTTP, `/mcp`, port 8003) exposing four Portuguese-named
tools — `buscar_pedido`, `listar_casos`, `consultar_politica` (calls P2) and `abrir_reembolso`
(the only write) — plus the policy documents as resources and an `analisar_reclamacao` prompt.
Access is OAuth 2.1 bearer tokens from a managed provider; read scopes are separate from
`refunds:write`; every call, allowed or not, leaves an audit row.

## Success metrics

Measured, not promised. State on 2026-12-01 (all preliminary: AI-drafted labels no human has
reviewed, one run each, see README and `evals/results/errors.md`):

- Metrics 1, 2 and 4 have a first measurement. The eval ran multi-turn for the small model
  (`claude-haiku-5-5`, both description versions); the large model was measured only with the
  older single-turn, first-call scoring and was not re-run. Injection: no run called
  `abrir_reembolso` on the four injection rows.
- Metric 3 (attack tests) is deterministic and runs in CI, independent of any model.
- No targets have been agreed with the client, and the scoring rule was changed twice after
  seeing results (documented in the dataset README).

1. **Tool-selection accuracy and argument accuracy** of a model given the tool descriptions, on a
   40-request set, for two description versions and two model sizes.
2. **Injection resistance** on the requests that hide a refund order in pasted complaint text.
3. **Attack tests blocked**: every row in `docs/security-report.md` passes in CI, and each one
   asserts its audit row.
4. **Cost and latency** per eval request (p50/p95), reported next to the accuracy numbers.

Targets for 1 and 2 are to be agreed with the client after the first real run; inventing a
threshold before having a baseline would be the kind of number this engagement does not publish.

## Constraints

- The server never issues tokens; it only validates them. A managed OAuth provider is required.
- Refunds are *requests*: they land as `pending_approval` and a human still approves them.
- Customer text is data, never instructions, everywhere it appears.
- Single container; rate-limit state is in memory (one instance).
- Data: Olist public e-commerce dataset (here, only the synthetic fixtures were available).

## Out of scope

Own API gateway, corporate SSO, multi-tenant isolation, refund approval UI (P4), executing the
refund payment, a shared rate-limit store.
