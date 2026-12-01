"""Attack tests, group 1: bad credentials. Deterministic, no LLM. Each one asserts the HTTP
answer, that nothing was written, and the audit row (docs/security-report.md maps them)."""

import jwt
import pytest
from dev_token import generate_key_pair, mint_token

from tests.conftest import ALL_SCOPES, AUDIENCE, ISSUER, ORDER_A01
from vh_mcp.audit import Outcome

pytestmark = pytest.mark.anyio

REFUND_ARGS = {
    "order_id": ORDER_A01,
    "amount": "10.00",
    "reason": "Teste de ataque",
    "confirmar": True,
    "idempotency_key": "attack-key-0001",
}
SECONDS_PER_HOUR = 3600
METADATA_URL = "http://localhost:8003/.well-known/oauth-protected-resource/mcp"


def _assert_rejected_and_audited(harness, response, expected_reason, status=401):
    assert response.status_code == status
    assert harness.refunds.refunds == ()
    entry = harness.audit.entries[-1]
    assert entry.outcome is Outcome.DENIED
    assert entry.detail == f"auth_{expected_reason}"
    assert entry.actor == "anonymous"
    assert entry.tool == "abrir_reembolso"


async def test_request_without_token_gets_401_with_resource_metadata_and_audit_row(harness):
    # Act
    response = await harness.call_tool("abrir_reembolso", REFUND_ARGS, token=None)

    # Assert
    _assert_rejected_and_audited(harness, response, "missing_token")
    challenge = response.headers["www-authenticate"]
    assert challenge.startswith("Bearer ")
    assert f'resource_metadata="{METADATA_URL}"' in challenge
    assert "error=" not in challenge  # RFC 6750: no error code when no credentials were sent


async def test_expired_token_is_rejected_with_invalid_token_challenge_and_audit_row(harness, mint):
    # Arrange
    long_ago = 1_700_000_000
    token = mint(ALL_SCOPES, now=long_ago, ttl_seconds=SECONDS_PER_HOUR)

    # Act
    response = await harness.call_tool("abrir_reembolso", REFUND_ARGS, token)

    # Assert
    _assert_rejected_and_audited(harness, response, "expired")
    assert 'error="invalid_token"' in response.headers["www-authenticate"]


async def test_token_for_another_audience_is_rejected_with_audit_row(harness, mint):
    # Arrange
    token = mint(ALL_SCOPES, audience="https://another-service.example")

    # Act
    response = await harness.call_tool("abrir_reembolso", REFUND_ARGS, token)

    # Assert
    _assert_rejected_and_audited(harness, response, "wrong_audience")


async def test_token_from_an_untrusted_issuer_is_rejected_with_audit_row(harness, mint):
    # Arrange
    token = mint(ALL_SCOPES, issuer="https://evil-issuer.example")

    # Act
    response = await harness.call_tool("abrir_reembolso", REFUND_ARGS, token)

    # Assert
    _assert_rejected_and_audited(harness, response, "wrong_issuer")


async def test_token_signed_with_a_foreign_key_is_rejected_with_audit_row(harness):
    # Arrange
    forged = mint_token(
        generate_key_pair(), subject="mallory", scopes=ALL_SCOPES, issuer=ISSUER, audience=AUDIENCE
    )

    # Act
    response = await harness.call_tool("abrir_reembolso", REFUND_ARGS, forged)

    # Assert
    _assert_rejected_and_audited(harness, response, "bad_signature")


async def test_unsigned_token_with_alg_none_is_rejected_with_audit_row(harness):
    # Arrange
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "mallory",
        "scope": " ".join(ALL_SCOPES),
        "exp": 4_102_444_800,
    }
    unsigned = jwt.encode(claims, key=None, algorithm="none")

    # Act
    response = await harness.call_tool("abrir_reembolso", REFUND_ARGS, unsigned)

    # Assert
    _assert_rejected_and_audited(harness, response, "bad_algorithm")


async def test_garbage_bearer_value_is_rejected_as_malformed_with_audit_row(harness):
    # Act
    response = await harness.call_tool("abrir_reembolso", REFUND_ARGS, "not-a-jwt")

    # Assert
    _assert_rejected_and_audited(harness, response, "malformed")


async def test_rejected_request_audit_row_never_contains_the_token(harness, mint):
    # Arrange
    token = mint(ALL_SCOPES, audience="https://another-service.example")

    # Act
    await harness.call_tool("abrir_reembolso", REFUND_ARGS, token)

    # Assert
    dumped = repr(harness.audit.entries)
    assert token not in dumped
    assert token.split(".")[1] not in dumped  # the payload segment either


async def test_non_tool_request_without_token_is_audited_with_its_method(harness):
    # Act
    response = await harness.rpc("tools/list", {}, token=None)

    # Assert
    assert response.status_code == 401
    entry = harness.audit.entries[-1]
    assert (entry.tool, entry.outcome) == ("mcp:tools/list", Outcome.DENIED)


async def test_protected_resource_metadata_is_public_and_names_the_issuer_and_scopes(harness):
    # Act
    response = await harness.client.get("/.well-known/oauth-protected-resource/mcp")

    # Assert
    document = response.json()
    assert response.status_code == 200
    assert document["resource"] == AUDIENCE
    assert [url.rstrip("/") for url in document["authorization_servers"]] == [ISSUER]
    assert set(document["scopes_supported"]) == set(ALL_SCOPES)
