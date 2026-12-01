# Security review: P3 MCP server and P4 case agent

Date: 2026-12-01. Scope: token validation and the refund write path in P3;
guardrails, execution and the approval flow in P4; secrets in logs.
Method: an independent read of the code by a reviewer that did not write it.
It is a code review, not a penetration test.

Result: no critical or high findings. Three medium findings, all in P4, were
fixed the same day. Of the low findings, L1, L2 and L3 (all P3) were fixed
afterwards; the rest remain open and are listed below.

## Areas found clean

- **P3 token validation.** Algorithms pinned to RS256/ES256 (`none` and HMAC
  rejected at configuration time); signature, expiry, issuer, audience and
  subject all required; JWKS fetched only from the configured URL with a
  timeout and a cache; no route reaches a tool without a verified token; error
  bodies are generic.
- **P3 refund write path** (apart from L1 and L2). The cumulative check locks
  the order row and sums prior refunds in the same transaction as the insert;
  SQL is parameterised; amounts are strict decimals; every path writes exactly
  one audit row.
- **P4 approval state machine.** A single conditional update decides an
  approval, so approve and reject cannot both win and a second approve returns
  409. The order always comes from the case; the model has no write tool; the
  executor re-checks the guardrails on fresh data before writing; the operator
  token uses a constant-time compare and an unset token closes the API.
- **Secrets in logs.** None found in either service.

## Fixed

| ID | Finding | Fix | Test |
| --- | --- | --- | --- |
| M1 | A "not received" complaint could be refunded up to the full amount even when the order record showed a delivery. The situation comes from the complaint text, which the customer controls. | New guardrail: "not received" on a delivered order is rejected and escalated to a human. | `test_not_received_is_rejected_when_the_order_record_says_delivered` |
| M2 | A case could be run again after being resolved, and each run got the full per-situation cap again, so repeated runs could open several refunds for one case. | `run_case` refuses a case that already has a resolved run or a pending approval (HTTP 409). | `test_a_resolved_case_cannot_be_run_again_so_no_second_refund_is_opened` and two more in `tests/test_review_fixes.py` |
| M3 | The model's free-text reply went to the customer unchecked, so injected text could plant a link in it. | The draft is kept only if it is short and has no link, e-mail or phone-like number; otherwise the fixed template is used. | `test_an_injected_link_in_the_model_reply_never_reaches_the_customer` |
| M2 (residual) | The re-run check was check-then-act, so two simultaneous runs of one case could both pass it. | A per-case lock held for the whole run (a Postgres advisory lock in production, shared by every API instance); a second run gets HTTP 409. | `test_a_case_being_processed_cannot_be_run_concurrently_and_nothing_is_written`, `test_postgres_lock_excludes_a_second_holder_across_connections_and_releases` (integration) |

Low findings fixed in P3 (2026-12-01, after the review; test run: 160 passed with the
Postgres integration tests, 7 of them real Postgres):

| ID | Finding | Fix | Test |
| --- | --- | --- | --- |
| L1 | The idempotency key was global: another principal with the write scope, the same key and fields got the first caller's refund back. | A replay returns the stored refund only when `requested_by` (token subject) matches. Another subject is refused with `chave_idempotencia_de_outro_solicitante` and an audit row (`denied`, actor = the second caller); nothing about the stored refund is revealed. Owner check runs before the field comparison. In-memory and Postgres paths. | `test_same_idempotency_key_from_another_subject_is_refused_and_audited`, `test_another_subject_changing_the_amount_still_gets_only_the_owner_error`, `test_replay_by_the_same_subject_still_returns_the_stored_refund`, `test_memory_repository_refuses_a_key_owned_by_another_subject`, `test_race_with_another_subject_is_refused_without_revealing_the_refund`, integration `test_postgres_refuses_an_idempotency_key_owned_by_another_subject` |
| L2 | In a race between two confirmations with the same key but different amounts, the second got the first refund back as a success. | Inside the transaction that holds the order row lock, the stored refund's order, amount and case are compared with the request before it is returned; a mismatch is `chave_idempotencia_reutilizada` (error, audited `invalid`). | `test_memory_repository_refuses_a_replay_whose_fields_differ[amount/case]`, `test_race_with_a_different_amount_is_an_error_not_a_replayed_success`, integration `test_postgres_replay_with_different_amount_is_an_error_not_a_success` and `test_postgres_concurrent_confirmations_with_different_amounts_create_one_refund` (two threads, one outcome `created`, one `mismatch`) |
| L3 | Requests without a token wrote one audit row each and the tool name from the body was not truncated, so a flood grew the audit table. | Tool name cut to `AUDIT_MAX_TOOL_NAME_CHARS` (64). New in-memory limit `UNAUTH_AUDIT_MAX_PER_MINUTE` (30) audit rows per client address per minute, plus a cap on tracked addresses; suppressed rows are counted in a log line. The request is still answered 401. Authenticated calls are not affected. **Single instance only**: with N replicas the limit is N times higher; behind a proxy the address seen is the proxy's. | `test_tool_name_from_an_unauthenticated_body_is_truncated_before_audit`, `test_unauthenticated_flood_writes_a_bounded_number_of_audit_rows`, `test_authenticated_calls_are_still_audited_during_an_unauthenticated_flood`, `test_audit_limiter_*` (3) |

M1 exposed a flaw in the AI-drafted eval scenarios: six "not received"
scenarios used orders marked as delivered. Five now use undelivered orders, and
the one whose text says "it shows as delivered but I got nothing" now expects
an escalation.

## Open

| ID | Severity | Finding | Why it is not fixed yet |
| --- | --- | --- | --- |
| L4 | Low | Any valid token can read policy resources and the prompt, whatever its scopes. | Policy text is not secret here. Documented in ADR 0001. |
| L5 | Low | The operator identity on approvals is self-declared behind one shared operator token. | Weakens audit attribution; not an authentication bypass. Fix: per-operator credentials or SSO, a listed next step. |

Also noted: the default database URL in `vh_core.config` carries a development
password. A deployment must set `VH_DATABASE_URL`.

## Not reviewed

P1 and P2 (no write path, no authentication of their own), the Streamlit
panels, the Dockerfiles and the CI workflow. None of the services has been
exercised by a real model, so model behaviour under prompt injection is
untested; only the code controls behind it are.
