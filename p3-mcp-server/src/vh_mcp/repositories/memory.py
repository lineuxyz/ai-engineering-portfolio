"""In-memory repositories, seeded from the synthetic Olist CSVs (tests and offline evals)."""

import csv
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from vh_core.contracts import (
    Case,
    CaseStatus,
    ComplaintReason,
    OrderItem,
    OrderView,
    Queue,
    Refund,
    RefundStatus,
    Urgency,
)

from vh_mcp.repositories.base import NewRefund, RefundLimitExceededError, ensure_same_request

TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
CASE_KEYWORDS: tuple[tuple[tuple[str, ...], Queue, ComplaintReason], ...] = (
    (("atras", "não recebi", "nao recebi"), Queue.LOGISTICS, ComplaintReason.LATE_DELIVERY),
    (
        ("defeito", "errado", "quebrado", "amassada"),
        Queue.PRODUCT_QUALITY,
        ComplaintReason.WRONG_OR_DEFECTIVE,
    ),
    (("cobran", "estorno", "dinheiro", "valor que paguei"), Queue.FINANCE, ComplaintReason.BILLING),
)
IN_PROGRESS_EVERY = 3


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _timestamp(value: str) -> datetime | None:
    return datetime.strptime(value, TIMESTAMP_FORMAT) if value else None


def _classify(text: str) -> tuple[Queue, ComplaintReason]:
    lowered = text.lower()
    for words, queue, reason in CASE_KEYWORDS:
        if any(word in lowered for word in words):
            return queue, reason
    return Queue.GENERAL, ComplaintReason.OTHER


@dataclass(frozen=True)
class SeedData:
    orders: dict[str, OrderView] = field(default_factory=dict)
    cases: tuple[Case, ...] = ()


def _build_orders(data_dir: Path) -> dict[str, OrderView]:
    customers = {r["customer_id"]: r for r in _read(data_dir / "olist_customers_dataset.csv")}
    categories = {
        r["product_id"]: r["product_category_name"]
        for r in _read(data_dir / "olist_products_dataset.csv")
    }
    items: dict[str, list[OrderItem]] = {}
    for row in _read(data_dir / "olist_order_items_dataset.csv"):
        items.setdefault(row["order_id"], []).append(
            OrderItem(
                product_id=row["product_id"] or None,
                product_category=categories.get(row["product_id"]),
                price=Decimal(row["price"]),
                freight_value=Decimal(row["freight_value"]),
            )
        )
    paid: dict[str, Decimal] = {}
    for row in _read(data_dir / "olist_order_payments_dataset.csv"):
        paid[row["order_id"]] = paid.get(row["order_id"], Decimal(0)) + Decimal(
            row["payment_value"]
        )
    orders = {}
    for row in _read(data_dir / "olist_orders_dataset.csv"):
        customer = customers.get(row["customer_id"], {})
        orders[row["order_id"]] = OrderView(
            order_id=row["order_id"],
            status=row["order_status"],
            purchased_at=_timestamp(row["order_purchase_timestamp"]),
            delivered_at=_timestamp(row["order_delivered_customer_date"]),
            estimated_delivery_at=_timestamp(row["order_estimated_delivery_date"]),
            items=items.get(row["order_id"], []),
            total_paid=paid.get(row["order_id"], Decimal(0)),
            customer_city=customer.get("customer_city"),
            customer_state=customer.get("customer_state"),
        )
    return orders


def _build_cases(data_dir: Path) -> tuple[Case, ...]:
    """TEST SEED ONLY: one case per review that has text. The real queue comes from P1."""
    cases = []
    for row in _read(data_dir / "olist_order_reviews_dataset.csv"):
        text = row["review_comment_message"]
        if not text:
            continue
        number = len(cases) + 1
        queue, reason = _classify(f"{row['review_comment_title']} {text}")
        status = CaseStatus.IN_PROGRESS if number % IN_PROGRESS_EVERY == 0 else CaseStatus.OPEN
        cases.append(
            Case(
                case_id=number,
                review_id=row["review_id"],
                order_id=row["order_id"],
                customer_text=text,
                reason=reason,
                urgency=Urgency.MEDIUM,
                desired_outcome=None,
                product=None,
                summary=None,
                queue=queue,
                status=status,
                created_at=_timestamp(row["review_creation_date"]) or datetime.now(UTC),
            )
        )
    return tuple(cases)


def load_seed(data_dir: Path) -> SeedData:
    return SeedData(orders=_build_orders(data_dir), cases=_build_cases(data_dir))


class InMemoryOrderRepository:
    def __init__(self, orders: dict[str, OrderView]):
        self._orders = dict(orders)

    def get(self, order_id: str) -> OrderView | None:
        return self._orders.get(order_id)


class InMemoryCaseRepository:
    def __init__(self, cases: tuple[Case, ...]):
        self._cases = tuple(cases)

    def get(self, case_id: int) -> Case | None:
        return next((c for c in self._cases if c.case_id == case_id), None)

    def list(self, status: CaseStatus | None, queue: Queue | None, limit: int) -> list[Case]:
        matching = [
            c
            for c in self._cases
            if (status is None or c.status == status) and (queue is None or c.queue == queue)
        ]
        newest_first = sorted(matching, key=lambda c: (c.created_at, c.case_id), reverse=True)
        return newest_first[:limit]


class InMemoryRefundRepository:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._refunds: list[Refund] = []
        self._keys: dict[str, int] = {}

    @property
    def refunds(self) -> tuple[Refund, ...]:
        with self._lock:
            return tuple(self._refunds)

    def total_refunded(self, order_id: str) -> Decimal:
        with self._lock:
            return self._total(order_id)

    def _total(self, order_id: str) -> Decimal:
        return sum(
            (
                r.amount
                for r in self._refunds
                if r.order_id == order_id and r.status != RefundStatus.REJECTED
            ),
            Decimal(0),
        )

    def find_by_idempotency_key(self, key: str) -> Refund | None:
        with self._lock:
            index = self._keys.get(key)
            return self._refunds[index] if index is not None else None

    def create_within_limit(self, new: NewRefund, total_paid: Decimal) -> tuple[Refund, bool]:
        with self._lock:
            existing = self._keys.get(new.idempotency_key)
            if existing is not None:
                stored = self._refunds[existing]
                ensure_same_request(stored, new)
                return stored, False
            already = self._total(new.order_id)
            if already + new.amount > total_paid:
                raise RefundLimitExceededError(already, total_paid)
            refund = Refund(
                refund_id=len(self._refunds) + 1,
                case_id=new.case_id,
                order_id=new.order_id,
                amount=new.amount,
                reason=new.reason,
                status=RefundStatus.PENDING_APPROVAL,
                requested_by=new.requested_by,
                created_at=datetime.now(UTC),
            )
            self._keys[new.idempotency_key] = len(self._refunds)
            self._refunds.append(refund)
            return refund, True
