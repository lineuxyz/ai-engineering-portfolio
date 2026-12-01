"""Postgres repositories. Every statement is parameterised; integration-tested only when
``VH_TEST_DATABASE_URL`` is set. One short-lived connection per call (no pool yet)."""

from decimal import Decimal
from typing import Any

from vh_core import db
from vh_core.contracts import (
    Case,
    CaseStatus,
    OrderItem,
    OrderView,
    Queue,
    Refund,
)

from vh_mcp.repositories.base import NewRefund, RefundLimitExceededError, ensure_same_request

ORDER_SQL = """
SELECT o.order_id, o.order_status, o.order_purchase_timestamp,
       o.order_delivered_customer_date, o.order_estimated_delivery_date,
       c.customer_city, c.customer_state,
       COALESCE((SELECT SUM(p.payment_value) FROM order_payments p
                 WHERE p.order_id = o.order_id), 0) AS total_paid
FROM orders o
LEFT JOIN customers c ON c.customer_id = o.customer_id
WHERE o.order_id = %s
"""
ITEMS_SQL = """
SELECT oi.product_id, pr.product_category_name AS product_category, oi.price, oi.freight_value
FROM order_items oi
LEFT JOIN products pr ON pr.product_id = oi.product_id
WHERE oi.order_id = %s
ORDER BY oi.order_item_id
"""
CASE_BY_ID_SQL = """
SELECT case_id, review_id, order_id, customer_text, reason, urgency, desired_outcome,
       product, summary, queue, status, created_at
FROM cases WHERE case_id = %s
"""
CASES_LIST_SQL = """
SELECT case_id, review_id, order_id, customer_text, reason, urgency, desired_outcome,
       product, summary, queue, status, created_at
FROM cases
WHERE (%s::text IS NULL OR status = %s) AND (%s::text IS NULL OR queue = %s)
ORDER BY created_at DESC, case_id DESC
LIMIT %s
"""
REFUND_BY_KEY_SQL = """
SELECT refund_id, case_id, order_id, amount, reason, status, requested_by, created_at
FROM refunds WHERE idempotency_key = %s
"""
REFUND_INSERT_SQL = """
INSERT INTO refunds (case_id, order_id, amount, reason, status, requested_by, idempotency_key)
VALUES (%s, %s, %s, %s, 'pending_approval', %s, %s)
RETURNING refund_id, case_id, order_id, amount, reason, status, requested_by, created_at
"""


class PostgresOrderRepository:
    def __init__(self, database_url: str | None = None):
        self._database_url = database_url

    def get(self, order_id: str) -> OrderView | None:
        with db.connect(self._database_url) as connection:
            row = connection.execute(ORDER_SQL, (order_id,)).fetchone()
            if row is None:
                return None
            items = connection.execute(ITEMS_SQL, (order_id,)).fetchall()
        return OrderView(
            order_id=row["order_id"],
            status=row["order_status"],
            purchased_at=row["order_purchase_timestamp"],
            delivered_at=row["order_delivered_customer_date"],
            estimated_delivery_at=row["order_estimated_delivery_date"],
            items=[OrderItem(**item) for item in items],
            total_paid=row["total_paid"],
            customer_city=row["customer_city"],
            customer_state=row["customer_state"],
        )


class PostgresCaseRepository:
    def __init__(self, database_url: str | None = None):
        self._database_url = database_url

    def get(self, case_id: int) -> Case | None:
        with db.connect(self._database_url) as connection:
            row = connection.execute(CASE_BY_ID_SQL, (case_id,)).fetchone()
        return Case(**row) if row else None

    def list(self, status: CaseStatus | None, queue: Queue | None, limit: int) -> list[Case]:
        status_value = status.value if status else None
        queue_value = queue.value if queue else None
        with db.connect(self._database_url) as connection:
            rows = connection.execute(
                CASES_LIST_SQL, (status_value, status_value, queue_value, queue_value, limit)
            ).fetchall()
        return [Case(**row) for row in rows]


class PostgresRefundRepository:
    def __init__(self, database_url: str | None = None):
        self._database_url = database_url

    def total_refunded(self, order_id: str) -> Decimal:
        with db.connect(self._database_url) as connection:
            return self._sum(connection, order_id)

    @staticmethod
    def _sum(connection: Any, order_id: str) -> Decimal:
        row = connection.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM refunds "
            "WHERE order_id = %s AND status <> 'rejected'",
            (order_id,),
        ).fetchone()
        return row["total"]

    def find_by_idempotency_key(self, key: str) -> Refund | None:
        with db.connect(self._database_url) as connection:
            return self._find(connection, key)

    @staticmethod
    def _find(connection: Any, key: str) -> Refund | None:
        row = connection.execute(REFUND_BY_KEY_SQL, (key,)).fetchone()
        return Refund(**row) if row else None

    def create_within_limit(self, new: NewRefund, total_paid: Decimal) -> tuple[Refund, bool]:
        with db.connect(self._database_url) as connection:
            # Serialise concurrent refunds of the same order so the cumulative check holds.
            connection.execute(
                "SELECT 1 FROM orders WHERE order_id = %s FOR UPDATE", (new.order_id,)
            )
            existing = self._find(connection, new.idempotency_key)
            if existing is not None:
                # Compared while the order row lock is held (findings L1 and L2).
                ensure_same_request(existing, new)
                return existing, False
            already = self._sum(connection, new.order_id)
            if already + new.amount > total_paid:
                raise RefundLimitExceededError(already, total_paid)
            row = connection.execute(
                REFUND_INSERT_SQL,
                (
                    new.case_id,
                    new.order_id,
                    new.amount,
                    new.reason,
                    new.requested_by,
                    new.idempotency_key,
                ),
            ).fetchone()
        return Refund(**row), True
