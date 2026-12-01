"""Repository protocols. Business code depends on these, never on a storage engine."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from vh_core.contracts import Case, CaseStatus, OrderView, Queue, Refund


@dataclass(frozen=True)
class NewRefund:
    order_id: str
    amount: Decimal
    reason: str
    case_id: int | None
    requested_by: str
    idempotency_key: str


class RefundLimitExceededError(Exception):
    """Creating the refund would push the order's refunds above what was paid."""

    def __init__(self, already_refunded: Decimal, total_paid: Decimal):
        super().__init__("refund limit exceeded")
        self.already_refunded = already_refunded
        self.total_paid = total_paid


class IdempotencyKeyOwnerError(Exception):
    """The key already belongs to a refund requested by a different subject (finding L1)."""


class IdempotencyKeyMismatchError(Exception):
    """The key exists but its refund has a different order, amount or case (finding L2)."""


def ensure_same_request(existing: Refund, new: NewRefund) -> None:
    """Allow a replay only for the same caller and the same order, amount and case.

    The owner check comes first so another caller never learns anything about the stored refund.
    """
    if existing.requested_by != new.requested_by:
        raise IdempotencyKeyOwnerError
    same = (
        existing.order_id == new.order_id
        and existing.amount == new.amount
        and existing.case_id == new.case_id
    )
    if not same:
        raise IdempotencyKeyMismatchError


class OrderRepository(Protocol):
    def get(self, order_id: str) -> OrderView | None: ...


class CaseRepository(Protocol):
    def get(self, case_id: int) -> Case | None: ...

    def list(self, status: CaseStatus | None, queue: Queue | None, limit: int) -> list[Case]: ...


class RefundRepository(Protocol):
    def total_refunded(self, order_id: str) -> Decimal:
        """Sum of refunds that still count (everything except rejected ones)."""
        ...

    def find_by_idempotency_key(self, key: str) -> Refund | None: ...

    def create_within_limit(self, new: NewRefund, total_paid: Decimal) -> tuple[Refund, bool]:
        """Atomically insert unless the cumulative limit would be exceeded.

        Returns ``(refund, created)``; ``created`` is False when the idempotency key already
        existed and the stored refund is returned instead. Raises ``RefundLimitExceededError``.
        """
        ...
