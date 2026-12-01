"""Shared factories. Everything here is synthetic."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from vh_core.contracts import (
    AskResponse,
    Case,
    CaseStatus,
    Citation,
    ComplaintReason,
    DesiredOutcome,
    OrderItem,
    OrderView,
    Queue,
    SourceKind,
    Urgency,
)

from vh_agent.facts import OrderFacts, build_facts
from vh_agent.gateway import InMemoryToolGateway

NOW = datetime(2026, 3, 20, 12, 0, tzinfo=UTC)
ORDER_ID = "a" * 32
THRESHOLD = Decimal("200.00")
CHUNK_ID = "cdc-art49"


def make_citation(chunk_id: str = CHUNK_ID) -> Citation:
    return Citation(
        chunk_id=chunk_id,
        source="CDC (Lei 8.078/1990)",
        section="Art. 49",
        kind=SourceKind.LAW,
        quote="O consumidor pode desistir do contrato no prazo de 7 dias.",
    )


def make_order(
    *,
    price: str = "80.00",
    freight: str = "20.00",
    total_paid: str | None = None,
    status: str = "delivered",
    delivered_days_ago: int | None = 2,
    estimated_days_after_delivery: int = 3,
) -> OrderView:
    delivered = NOW - timedelta(days=delivered_days_ago) if delivered_days_ago is not None else None
    estimated = (delivered or NOW) + timedelta(days=estimated_days_after_delivery)
    paid = total_paid or str(Decimal(price) + Decimal(freight))
    return OrderView(
        order_id=ORDER_ID,
        status=status,
        purchased_at=NOW - timedelta(days=20),
        delivered_at=delivered,
        estimated_delivery_at=estimated,
        items=[
            OrderItem(
                product_id="p1",
                product_category="beleza_saude",
                price=Decimal(price),
                freight_value=Decimal(freight),
            )
        ],
        total_paid=Decimal(paid),
        customer_city="Campinas",
        customer_state="SP",
    )


def make_case(
    reason: ComplaintReason | None = ComplaintReason.LATE_DELIVERY,
    text: str = "Meu pedido chegou atrasado.",
    desired: DesiredOutcome | None = DesiredOutcome.REFUND,
) -> Case:
    return Case(
        case_id=1,
        review_id="r1",
        order_id=ORDER_ID,
        customer_text=text,
        reason=reason,
        urgency=Urgency.MEDIUM,
        desired_outcome=desired,
        product=None,
        summary="Resumo",
        queue=Queue.LOGISTICS,
        status=CaseStatus.OPEN,
        created_at=NOW,
    )


def make_policy(with_citation: bool = True) -> AskResponse:
    return AskResponse(
        answer="Conforme o CDC e a política, o reembolso é devido nas condições previstas.",
        citations=[make_citation()] if with_citation else [],
        abstained=not with_citation,
    )


def make_facts(order: OrderView | None = None, prior: str = "0", **case_kwargs) -> OrderFacts:
    return build_facts(make_case(**case_kwargs), order or make_order(), Decimal(prior))


@pytest.fixture
def gateway() -> InMemoryToolGateway:
    order = make_order(delivered_days_ago=1, estimated_days_after_delivery=-5)
    return InMemoryToolGateway(
        orders={ORDER_ID: order},
        prior_refunds={ORDER_ID: Decimal("0")},
        cases=[make_case()],
        policy_answer=make_policy(),
    )
