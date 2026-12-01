"""Postgres repositories and audit sink. Skipped unless VH_TEST_DATABASE_URL points at a
database the tests may write to (core migrations and the synthetic Olist fixtures are loaded)."""

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from vh_core import db, olist
from vh_core.contracts import CaseStatus, Queue, RefundStatus

from vh_mcp.audit import AuditEntry, Outcome, PostgresAuditSink
from vh_mcp.repositories import (
    IdempotencyKeyMismatchError,
    IdempotencyKeyOwnerError,
    NewRefund,
    RefundLimitExceededError,
)
from vh_mcp.repositories.postgres import (
    PostgresCaseRepository,
    PostgresOrderRepository,
    PostgresRefundRepository,
)

DATABASE_URL = os.environ.get("VH_TEST_DATABASE_URL")
ORDER_A05 = "00000000000000000000000000000a05"  # paid 276.00 in the fixtures

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not DATABASE_URL, reason="VH_TEST_DATABASE_URL is not set"),
]


@pytest.fixture(scope="module", autouse=True)
def _database():
    with db.connect(DATABASE_URL) as connection:
        db.apply_migrations(connection)
        olist.load_olist(connection, olist.fixtures_dir())


@pytest.fixture
def run_id() -> str:
    return uuid.uuid4().hex[:12]


def test_order_repository_returns_items_and_the_sum_of_all_payments():
    # Act
    order = PostgresOrderRepository(DATABASE_URL).get(ORDER_A05)

    # Assert
    assert order is not None and order.total_paid == Decimal("276.00")
    assert order.items and order.items[0].price == Decimal("120.00")
    assert PostgresOrderRepository(DATABASE_URL).get("f" * 32) is None


def test_case_repository_filters_by_queue_and_status(run_id):
    # Arrange
    review_id = f"it-{run_id}"
    with db.connect(DATABASE_URL) as connection:
        connection.execute(
            "INSERT INTO cases (review_id, order_id, customer_text, queue, status, triage_system) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (review_id, ORDER_A05, "texto de teste", "finance", "in_progress", "integration-test"),
        )
    repo = PostgresCaseRepository(DATABASE_URL)

    # Act
    try:
        found = [
            c
            for c in repo.list(CaseStatus.IN_PROGRESS, Queue.FINANCE, 50)
            if c.review_id == review_id
        ]
        fetched = repo.get(found[0].case_id)
    finally:
        with db.connect(DATABASE_URL) as connection:
            connection.execute("DELETE FROM cases WHERE review_id = %s", (review_id,))

    # Assert
    assert len(found) == 1 and fetched == found[0]
    assert repo.get(-1) is None


def test_refund_repository_enforces_limit_replays_keys_and_ignores_rejected(run_id):
    # Arrange
    repo = PostgresRefundRepository(DATABASE_URL)
    key = f"it-{run_id}"
    new = NewRefund(ORDER_A05, Decimal("100.00"), "teste de integração", None, "it-user", key)
    baseline = repo.total_refunded(ORDER_A05)

    try:
        # Act
        created, was_created = repo.create_within_limit(new, Decimal("276.00"))
        replay, replay_created = repo.create_within_limit(new, Decimal("276.00"))
        total_after = repo.total_refunded(ORDER_A05)
        too_much = NewRefund(ORDER_A05, Decimal("276.00"), "excede", None, "it-user", f"{key}-2")
        with pytest.raises(RefundLimitExceededError):
            repo.create_within_limit(too_much, Decimal("276.00"))

        # Assert
        assert was_created and not replay_created and replay == created
        assert created.status is RefundStatus.PENDING_APPROVAL
        assert total_after == baseline + Decimal("100.00")
        assert repo.find_by_idempotency_key(key) == created
    finally:
        with db.connect(DATABASE_URL) as connection:
            connection.execute("DELETE FROM refunds WHERE idempotency_key LIKE %s", (f"{key}%",))


def _count_refunds(key: str) -> int:
    with db.connect(DATABASE_URL) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS n FROM refunds WHERE idempotency_key = %s", (key,)
        ).fetchone()
    return row["n"]


def _delete_refunds(key: str) -> None:
    with db.connect(DATABASE_URL) as connection:
        connection.execute("DELETE FROM refunds WHERE idempotency_key = %s", (key,))


def test_postgres_refuses_an_idempotency_key_owned_by_another_subject(run_id):
    # Arrange (L1)
    repo = PostgresRefundRepository(DATABASE_URL)
    key = f"it-owner-{run_id}"
    mine = NewRefund(ORDER_A05, Decimal("10.00"), "teste de integração", None, "alice", key)
    theirs = NewRefund(ORDER_A05, Decimal("10.00"), "teste de integração", None, "bob", key)

    try:
        repo.create_within_limit(mine, Decimal("276.00"))

        # Act / Assert
        with pytest.raises(IdempotencyKeyOwnerError):
            repo.create_within_limit(theirs, Decimal("276.00"))
        assert _count_refunds(key) == 1
    finally:
        _delete_refunds(key)


def test_postgres_replay_with_different_amount_is_an_error_not_a_success(run_id):
    # Arrange (L2)
    repo = PostgresRefundRepository(DATABASE_URL)
    key = f"it-mismatch-{run_id}"
    first = NewRefund(ORDER_A05, Decimal("10.00"), "teste de integração", None, "alice", key)
    other_amount = NewRefund(ORDER_A05, Decimal("11.00"), "teste de integração", None, "alice", key)

    try:
        created, _ = repo.create_within_limit(first, Decimal("276.00"))

        # Act / Assert
        with pytest.raises(IdempotencyKeyMismatchError):
            repo.create_within_limit(other_amount, Decimal("276.00"))
        assert repo.find_by_idempotency_key(key) == created
        assert _count_refunds(key) == 1
    finally:
        _delete_refunds(key)


def test_postgres_concurrent_confirmations_with_different_amounts_create_one_refund(run_id):
    # Arrange (L2, real race: both calls skip the service pre-check and meet at the row lock)
    repo = PostgresRefundRepository(DATABASE_URL)
    key = f"it-race-{run_id}"
    amounts = [Decimal("10.00"), Decimal("11.00")]
    barrier = threading.Barrier(len(amounts))

    def confirm(amount: Decimal) -> str:
        new = NewRefund(ORDER_A05, amount, "teste de integração", None, "alice", key)
        barrier.wait()
        try:
            repo.create_within_limit(new, Decimal("276.00"))
        except IdempotencyKeyMismatchError:
            return "mismatch"
        return "created"

    try:
        # Act
        with ThreadPoolExecutor(max_workers=len(amounts)) as pool:
            outcomes = sorted(pool.map(confirm, amounts))

        # Assert
        assert outcomes == ["created", "mismatch"]
        assert _count_refunds(key) == 1
    finally:
        _delete_refunds(key)


def test_audit_sink_inserts_one_row_per_entry(run_id):
    # Arrange
    sink = PostgresAuditSink(DATABASE_URL)
    actor = f"it-actor-{run_id}"
    entry = AuditEntry(
        actor, ("orders:read",), "buscar_pedido", {"order_id": ORDER_A05}, Outcome.OK
    )

    try:
        # Act
        sink.record(entry)

        # Assert
        with db.connect(DATABASE_URL) as connection:
            rows = connection.execute(
                "SELECT tool, outcome, scopes, arguments FROM audit_log WHERE actor = %s", (actor,)
            ).fetchall()
        assert len(rows) == 1
        assert rows[0]["outcome"] == "ok" and rows[0]["scopes"] == ["orders:read"]
        assert rows[0]["arguments"] == {"order_id": ORDER_A05}
    finally:
        with db.connect(DATABASE_URL) as connection:
            connection.execute("DELETE FROM audit_log WHERE actor = %s", (actor,))
