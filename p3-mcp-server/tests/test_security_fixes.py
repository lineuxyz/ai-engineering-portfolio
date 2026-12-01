"""Regression tests for security-review findings L1, L2 and L3 (docs/security-review.md).

Written before the fixes: each one failed against the old code."""

import logging
from decimal import Decimal

import pytest
from vh_core import olist
from vh_core.contracts import AskResponse

from tests.conftest import ALL_SCOPES, ORDER_A01, tool_result
from vh_mcp.audit import Outcome
from vh_mcp.constants import AUDIT_MAX_TOOL_NAME_CHARS, UNAUTH_AUDIT_MAX_PER_MINUTE
from vh_mcp.kb import FakeKbClient
from vh_mcp.ratelimit import UnauthenticatedAuditLimiter
from vh_mcp.repositories import (
    IdempotencyKeyMismatchError,
    IdempotencyKeyOwnerError,
    NewRefund,
)
from vh_mcp.repositories.memory import (
    InMemoryCaseRepository,
    InMemoryOrderRepository,
    InMemoryRefundRepository,
    load_seed,
)
from vh_mcp.schemas import OpenRefundInput
from vh_mcp.service import ToolFailure, ToolService

pytestmark = pytest.mark.anyio

REFUND = {
    "order_id": ORDER_A01,
    "amount": "50.00",
    "reason": "Atraso na entrega do pedido",
    "confirmar": True,
    "idempotency_key": "idem-shared-0001",
}
TOTAL_PAID = Decimal("105.00")
EXTRA_REQUESTS = 10
ONE_MINUTE = 60.0


def _new(requested_by="alice", amount="50.00", case_id=None, key="idem-shared-0001"):
    return NewRefund(ORDER_A01, Decimal(amount), "motivo de teste", case_id, requested_by, key)


# --- L1: idempotency key scoped to the caller -------------------------------------------------


async def test_same_idempotency_key_from_another_subject_is_refused_and_audited(harness, mint):
    # Arrange
    alice = mint(ALL_SCOPES, subject="alice")
    bob = mint(ALL_SCOPES, subject="bob")
    first, _ = tool_result(await harness.call_tool("abrir_reembolso", REFUND, alice))

    # Act
    payload, is_error = tool_result(await harness.call_tool("abrir_reembolso", REFUND, bob))

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "chave_idempotencia_de_outro_solicitante"
    assert "idempotency_key" in payload["erro"]["mensagem"]
    assert "reembolso" not in payload
    assert str(first["reembolso"]["refund_id"]) not in str(payload)
    assert "alice" not in str(payload)
    assert len(harness.refunds.refunds) == 1
    entry = harness.audit.entries[-1]
    assert (entry.actor, entry.outcome) == ("bob", Outcome.DENIED)
    assert entry.detail == "chave_idempotencia_de_outro_solicitante"


async def test_replay_by_the_same_subject_still_returns_the_stored_refund(harness, mint):
    # Arrange
    alice = mint(ALL_SCOPES, subject="alice")
    first, _ = tool_result(await harness.call_tool("abrir_reembolso", REFUND, alice))

    # Act
    replay, is_error = tool_result(await harness.call_tool("abrir_reembolso", REFUND, alice))

    # Assert
    assert not is_error and replay["reaproveitado"] is True
    assert replay["reembolso"]["refund_id"] == first["reembolso"]["refund_id"]
    assert harness.audit.entries[-1].actor == "alice"


async def test_another_subject_changing_the_amount_still_gets_only_the_owner_error(harness, mint):
    # Arrange
    alice = mint(ALL_SCOPES, subject="alice")
    bob = mint(ALL_SCOPES, subject="bob")
    await harness.call_tool("abrir_reembolso", REFUND, alice)

    # Act
    payload, is_error = tool_result(
        await harness.call_tool("abrir_reembolso", {**REFUND, "amount": "10.00"}, bob)
    )

    # Assert
    assert is_error
    assert payload["erro"]["codigo"] == "chave_idempotencia_de_outro_solicitante"
    assert harness.audit.entries[-1].outcome is Outcome.DENIED


def test_memory_repository_refuses_a_key_owned_by_another_subject():
    # Arrange
    repo = InMemoryRefundRepository()
    repo.create_within_limit(_new("alice"), TOTAL_PAID)

    # Act / Assert
    with pytest.raises(IdempotencyKeyOwnerError):
        repo.create_within_limit(_new("bob"), TOTAL_PAID)
    assert len(repo.refunds) == 1


# --- L2: replay re-compares the stored refund inside the repository ---------------------------


@pytest.mark.parametrize("changes", [{"amount": "60.00"}, {"case_id": 7}], ids=["amount", "case"])
def test_memory_repository_refuses_a_replay_whose_fields_differ(changes):
    # Arrange
    repo = InMemoryRefundRepository()
    repo.create_within_limit(_new("alice"), TOTAL_PAID)

    # Act / Assert
    with pytest.raises(IdempotencyKeyMismatchError):
        repo.create_within_limit(_new("alice", **changes), TOTAL_PAID)
    assert len(repo.refunds) == 1


class _RacyRefunds(InMemoryRefundRepository):
    """Simulates the race: the service pre-check misses the key, the locked insert finds it."""

    def find_by_idempotency_key(self, key):
        return None


def _service_over(refunds) -> ToolService:
    seed = load_seed(olist.fixtures_dir())
    kb = FakeKbClient(response=AskResponse(answer="x", citations=[], abstained=True))
    return ToolService(
        InMemoryOrderRepository(seed.orders), InMemoryCaseRepository(seed.cases), refunds, kb
    )


async def test_race_with_a_different_amount_is_an_error_not_a_replayed_success():
    # Arrange
    racy = _RacyRefunds()
    racy.create_within_limit(_new("alice"), TOTAL_PAID)
    service = _service_over(racy)

    # Act
    with pytest.raises(ToolFailure) as caught:
        await service.open_refund(OpenRefundInput(**{**REFUND, "amount": "55.00"}), "alice")

    # Assert
    assert caught.value.code == "chave_idempotencia_reutilizada"
    assert caught.value.outcome is Outcome.INVALID
    assert len(racy.refunds) == 1


async def test_race_with_another_subject_is_refused_without_revealing_the_refund():
    # Arrange
    racy = _RacyRefunds()
    racy.create_within_limit(_new("alice"), TOTAL_PAID)
    service = _service_over(racy)

    # Act
    with pytest.raises(ToolFailure) as caught:
        await service.open_refund(OpenRefundInput(**REFUND), "bob")

    # Assert
    assert caught.value.code == "chave_idempotencia_de_outro_solicitante"
    assert caught.value.outcome is Outcome.DENIED
    assert "alice" not in caught.value.message


# --- L3: unauthenticated audit rows are bounded -----------------------------------------------


async def test_tool_name_from_an_unauthenticated_body_is_truncated_before_audit(harness):
    # Arrange
    long_name = "x" * 5000

    # Act
    response = await harness.call_tool(long_name, {}, token=None)

    # Assert
    assert response.status_code == 401
    entry = harness.audit.entries[-1]
    assert len(entry.tool) == AUDIT_MAX_TOOL_NAME_CHARS
    assert entry.tool == long_name[:AUDIT_MAX_TOOL_NAME_CHARS]


async def test_unauthenticated_flood_writes_a_bounded_number_of_audit_rows(harness, caplog):
    # Arrange
    attempts = UNAUTH_AUDIT_MAX_PER_MINUTE + EXTRA_REQUESTS

    # Act
    with caplog.at_level(logging.WARNING):
        responses = []
        for _ in range(attempts):
            responses.append(await harness.call_tool("buscar_pedido", {}, token=None))

    # Assert
    assert {r.status_code for r in responses} == {401}
    assert len(harness.audit.entries) == UNAUTH_AUDIT_MAX_PER_MINUTE
    assert any("suppressed" in record.getMessage() for record in caplog.records)


async def test_authenticated_calls_are_still_audited_during_an_unauthenticated_flood(harness, mint):
    # Arrange
    for _ in range(UNAUTH_AUDIT_MAX_PER_MINUTE + EXTRA_REQUESTS):
        await harness.call_tool("buscar_pedido", {}, token=None)
    before = len(harness.audit.entries)

    # Act
    await harness.call_tool("buscar_pedido", {"order_id": ORDER_A01}, mint(ALL_SCOPES))

    # Assert
    assert len(harness.audit.entries) == before + 1
    assert harness.audit.entries[-1].outcome is Outcome.OK


def test_audit_limiter_allows_the_budget_then_suppresses_and_counts(caplog):
    # Arrange
    now = [0.0]
    limiter = UnauthenticatedAuditLimiter(max_per_minute=3, clock=lambda: now[0])

    # Act
    with caplog.at_level(logging.WARNING):
        decisions = [limiter.allow("10.0.0.1") for _ in range(5)]
        now[0] += ONE_MINUTE + 1
        after_window = limiter.allow("10.0.0.1")

    # Assert
    assert decisions == [True, True, True, False, False]
    assert after_window is True
    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "suppressed=2" in messages and "client=10.0.0.1" in messages


def test_audit_limiter_budgets_each_client_address_separately():
    # Arrange
    limiter = UnauthenticatedAuditLimiter(max_per_minute=1, clock=lambda: 0.0)

    # Act / Assert
    assert limiter.allow("10.0.0.1") is True
    assert limiter.allow("10.0.0.1") is False
    assert limiter.allow("10.0.0.2") is True


def test_audit_limiter_memory_is_bounded_when_many_addresses_appear():
    # Arrange
    limiter = UnauthenticatedAuditLimiter(max_per_minute=1, max_clients=5, clock=lambda: 0.0)

    # Act
    results = [limiter.allow(f"10.0.0.{n}") for n in range(20)]

    # Assert
    assert results[:5] == [True] * 5
    assert not any(results[5:])
    assert limiter.tracked_clients <= 5
