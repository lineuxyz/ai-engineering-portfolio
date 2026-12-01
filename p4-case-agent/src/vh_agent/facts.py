"""Verified facts about a case, derived by code from tool data (never from model output)."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from vh_core.contracts import Case, ComplaintReason, OrderView

CENT = Decimal("0.01")
ZERO = Decimal("0.00")

# Matches the withdrawal-right vocabulary (CDC art. 49). Used only to *classify*;
# the legal window is then verified against order dates by the guardrails.
REGRET_PATTERN = re.compile(
    r"arrependi|desist|n[aã]o quero mais|mudei de ideia|direito de arrependimento",
    re.IGNORECASE,
)
CANCELLED_STATUSES = frozenset({"canceled", "cancelled", "unavailable"})


class Situation(StrEnum):
    LATE_DELIVERY = "late_delivery"
    NOT_RECEIVED = "not_received"
    WRONG_OR_DEFECTIVE = "wrong_or_defective"
    BILLING_DUPLICATE = "billing_duplicate"
    REGRET = "regret"
    UNCLEAR = "unclear"


_REASON_TO_SITUATION = {
    ComplaintReason.LATE_DELIVERY: Situation.LATE_DELIVERY,
    ComplaintReason.NOT_RECEIVED: Situation.NOT_RECEIVED,
    ComplaintReason.WRONG_OR_DEFECTIVE: Situation.WRONG_OR_DEFECTIVE,
    ComplaintReason.BILLING: Situation.BILLING_DUPLICATE,
}


def to_money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def classify_situation(case: Case) -> Situation:
    """P1's reason decides; for 'other' (or no reason) a withdrawal keyword refines it."""
    mapped = _REASON_TO_SITUATION.get(case.reason) if case.reason else None
    if mapped is not None:
        return mapped
    if REGRET_PATTERN.search(case.customer_text):
        return Situation.REGRET
    return Situation.UNCLEAR


@dataclass(frozen=True)
class OrderFacts:
    order_id: str
    status: str
    total_paid: Decimal
    items_price_total: Decimal
    freight_total: Decimal
    prior_refunds_total: Decimal
    delivered_at: datetime | None
    estimated_delivery_at: datetime | None
    reference_time: datetime
    situation: Situation

    @property
    def available_to_refund(self) -> Decimal:
        """What was paid minus what was already refunded; never negative."""
        return max(to_money(self.total_paid - self.prior_refunds_total), ZERO)

    @property
    def duplicate_charge(self) -> Decimal:
        """Amount charged beyond the goods and freight of the order."""
        return max(to_money(self.total_paid - self.items_price_total - self.freight_total), ZERO)

    @property
    def is_cancelled(self) -> bool:
        return self.status.lower() in CANCELLED_STATUSES

    @property
    def is_late(self) -> bool:
        """Delivered after the estimate, or still undelivered past it (judged at case time)."""
        if self.estimated_delivery_at is None:
            return False
        arrival = self.delivered_at or self.reference_time
        return arrival > self.estimated_delivery_at

    def days_since_delivery(self) -> int | None:
        if self.delivered_at is None:
            return None
        return (self.reference_time - self.delivered_at).days


def _aware(moment: datetime | None) -> datetime | None:
    """Naive timestamps (as Olist stores them) are read as UTC so they can be compared."""
    if moment is None or moment.tzinfo is not None:
        return moment
    return moment.replace(tzinfo=UTC)


def build_facts(case: Case, order: OrderView, prior_refunds_total: Decimal) -> OrderFacts:
    return OrderFacts(
        order_id=order.order_id,
        status=order.status,
        total_paid=to_money(order.total_paid),
        items_price_total=to_money(sum((i.price for i in order.items), ZERO)),
        freight_total=to_money(sum((i.freight_value for i in order.items), ZERO)),
        prior_refunds_total=to_money(prior_refunds_total),
        delivered_at=_aware(order.delivered_at),
        estimated_delivery_at=_aware(order.estimated_delivery_at),
        reference_time=_aware(case.created_at),
        situation=classify_situation(case),
    )
