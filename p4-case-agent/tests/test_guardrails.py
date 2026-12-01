"""Guardrail tests: business rules enforced in code, whatever the model says."""

from decimal import Decimal

import pytest
from vh_core.contracts import ActionType, ComplaintReason, ProposedAction

from tests.conftest import CHUNK_ID, THRESHOLD, make_citation, make_facts, make_order
from vh_agent.guardrails import Violation, review, situation_cap, value_at_stake

GROUNDED = {CHUNK_ID: make_citation()}


def propose(action: ActionType, amount: str | None = None, cited: bool = True) -> ProposedAction:
    return ProposedAction(
        action=action,
        amount=Decimal(amount) if amount is not None else None,
        justification="Justificativa de teste.",
        citations=[make_citation()] if cited else [],
        customer_reply="Olá!",
    )


def late_facts(**kwargs):
    order = make_order(delivered_days_ago=1, estimated_days_after_delivery=-4, **kwargs)
    return make_facts(order, reason=ComplaintReason.LATE_DELIVERY)


def verdict(proposal, facts, threshold=THRESHOLD):
    return review(proposal, facts, GROUNDED, threshold)


def test_late_delivery_refund_up_to_freight_is_accepted():
    result = verdict(propose(ActionType.REFUND, "20.00"), late_facts())

    assert not result.rejected
    assert result.action.action is ActionType.REFUND


def test_late_delivery_refund_above_freight_is_rejected_and_escalated():
    result = verdict(propose(ActionType.REFUND, "100.00"), late_facts())

    assert Violation.AMOUNT_ABOVE_SITUATION_CAP in result.violations
    assert result.action.action is ActionType.ESCALATE
    assert result.action.amount is None


def test_late_delivery_not_actually_late_is_rejected():
    order = make_order(delivered_days_ago=1, estimated_days_after_delivery=5)
    facts = make_facts(order, reason=ComplaintReason.LATE_DELIVERY)

    result = verdict(propose(ActionType.REFUND, "20.00"), facts)

    assert Violation.NOT_LATE in result.violations


def test_refund_never_exceeds_what_was_paid():
    facts = make_facts(make_order(), reason=ComplaintReason.WRONG_OR_DEFECTIVE)

    result = verdict(propose(ActionType.REFUND, "100.01"), facts)

    assert Violation.REFUND_ABOVE_PAID in result.violations
    assert Violation.AMOUNT_ABOVE_AVAILABLE in result.violations


def test_refund_never_exceeds_paid_minus_prior_refunds():
    facts = make_facts(make_order(), prior="70.00", reason=ComplaintReason.WRONG_OR_DEFECTIVE)

    ok = verdict(propose(ActionType.REFUND, "30.00"), facts)
    over = verdict(propose(ActionType.REFUND, "30.01"), facts)

    assert not ok.rejected
    assert Violation.AMOUNT_ABOVE_AVAILABLE in over.violations


def test_regret_full_refund_inside_seven_days_is_accepted():
    facts = make_facts(
        make_order(delivered_days_ago=7),
        reason=ComplaintReason.OTHER,
        text="Me arrependi da compra, quero devolver.",
    )

    result = verdict(propose(ActionType.REFUND, "100.00"), facts)

    assert not result.rejected


def test_regret_after_seven_days_is_rejected():
    facts = make_facts(
        make_order(delivered_days_ago=8),
        reason=ComplaintReason.OTHER,
        text="Desisti da compra, quero o dinheiro de volta.",
    )

    result = verdict(propose(ActionType.REFUND, "100.00"), facts)

    assert Violation.OUTSIDE_REGRET_WINDOW in result.violations
    assert result.action.action is ActionType.ESCALATE


def test_regret_on_undelivered_order_is_rejected():
    facts = make_facts(
        make_order(delivered_days_ago=None, status="shipped"),
        reason=ComplaintReason.OTHER,
        text="Me arrependi, cancelem por favor.",
    )

    result = verdict(propose(ActionType.REFUND, "100.00"), facts)

    assert Violation.OUTSIDE_REGRET_WINDOW in result.violations


def test_billing_refund_is_capped_at_the_duplicate_charge():
    order = make_order(total_paid="200.00")  # goods + freight = 100.00, so 100.00 is duplicated
    facts = make_facts(order, reason=ComplaintReason.BILLING)

    ok = verdict(propose(ActionType.REFUND, "100.00"), facts)
    over = verdict(propose(ActionType.REFUND, "100.01"), facts)

    assert not ok.rejected
    assert Violation.AMOUNT_ABOVE_SITUATION_CAP in over.violations


def test_billing_without_duplicate_charge_is_rejected():
    facts = make_facts(make_order(), reason=ComplaintReason.BILLING)

    result = verdict(propose(ActionType.REFUND, "10.00"), facts)

    assert Violation.NO_DUPLICATE_CHARGE in result.violations


UNDELIVERED = {"status": "shipped", "delivered_days_ago": None}


def test_not_received_allows_reship_without_amount():
    facts = make_facts(make_order(**UNDELIVERED), reason=ComplaintReason.NOT_RECEIVED)

    result = verdict(propose(ActionType.RESHIP), facts)

    assert not result.rejected


@pytest.mark.parametrize("action", [ActionType.REFUND, ActionType.RESHIP])
def test_not_received_is_rejected_when_the_order_record_says_delivered(action):
    facts = make_facts(make_order(), reason=ComplaintReason.NOT_RECEIVED)
    amount = "50.00" if action is ActionType.REFUND else None

    result = verdict(propose(action, amount), facts)

    assert Violation.ALREADY_DELIVERED in result.violations
    assert result.action.action is ActionType.ESCALATE


def test_reship_with_amount_is_rejected():
    facts = make_facts(make_order(), reason=ComplaintReason.NOT_RECEIVED)

    result = verdict(propose(ActionType.RESHIP, "50.00"), facts)

    assert Violation.UNEXPECTED_AMOUNT in result.violations


@pytest.mark.parametrize("amount", [None, "0.00", "-5.00"])
def test_refund_without_a_positive_amount_is_rejected(amount):
    facts = make_facts(make_order(), reason=ComplaintReason.WRONG_OR_DEFECTIVE)

    result = verdict(propose(ActionType.REFUND, amount), facts)

    assert Violation.MISSING_AMOUNT in result.violations


def test_amount_with_more_than_two_decimals_is_rejected():
    facts = make_facts(make_order(), reason=ComplaintReason.WRONG_OR_DEFECTIVE)

    result = verdict(propose(ActionType.REFUND, "10.005"), facts)

    assert Violation.INVALID_AMOUNT in result.violations


def test_unclear_complaint_only_allows_escalation():
    facts = make_facts(make_order(), reason=ComplaintReason.OTHER, text="Estou muito chateado.")

    refund = verdict(propose(ActionType.REFUND, "10.00"), facts)
    escalate = verdict(propose(ActionType.ESCALATE, cited=False), facts)

    assert Violation.ACTION_NOT_ALLOWED in refund.violations
    assert not escalate.rejected


def test_cancelled_order_cannot_be_refunded():
    facts = make_facts(make_order(status="canceled"), reason=ComplaintReason.WRONG_OR_DEFECTIVE)

    result = verdict(propose(ActionType.REFUND, "10.00"), facts)

    assert Violation.ORDER_CANCELLED in result.violations


def test_coupon_is_only_allowed_for_late_delivery():
    facts = make_facts(make_order(), reason=ComplaintReason.WRONG_OR_DEFECTIVE)

    result = verdict(propose(ActionType.COUPON, "10.00"), facts)

    assert Violation.ACTION_NOT_ALLOWED in result.violations


def test_action_without_citation_is_rejected():
    result = verdict(propose(ActionType.REFUND, "20.00", cited=False), late_facts())

    assert Violation.NO_CITATION in result.violations


def test_citation_not_returned_by_the_policy_tool_is_rejected():
    result = review(propose(ActionType.REFUND, "20.00"), late_facts(), {}, THRESHOLD)

    assert Violation.UNGROUNDED_CITATION in result.violations


def test_accepted_proposal_carries_canonical_citations_not_the_models_quote():
    forged = make_citation().model_copy(update={"quote": "citação inventada"})
    proposal = propose(ActionType.REFUND, "20.00").model_copy(update={"citations": [forged]})

    result = verdict(proposal, late_facts())

    assert result.action.citations[0].quote == make_citation().quote


def test_above_threshold_requires_approval_and_at_threshold_does_not():
    facts = make_facts(
        make_order(price="300.00", freight="0.00"), reason=ComplaintReason.WRONG_OR_DEFECTIVE
    )

    at_limit = verdict(propose(ActionType.REFUND, "200.00"), facts)
    above = verdict(propose(ActionType.REFUND, "200.01"), facts)

    assert not at_limit.requires_approval
    assert above.requires_approval and not above.rejected


def test_refunds_already_paid_on_the_order_count_toward_the_approval_threshold():
    order = make_order(price="300.00", freight="0.00")
    facts = make_facts(order, prior="150.00", reason=ComplaintReason.WRONG_OR_DEFECTIVE)

    small_second_refund = verdict(propose(ActionType.REFUND, "60.00"), facts)  # 150 + 60 > 200
    tiny_second_refund = verdict(propose(ActionType.REFUND, "50.00"), facts)  # 150 + 50 = 200

    assert small_second_refund.requires_approval and not small_second_refund.rejected
    assert not tiny_second_refund.requires_approval


def test_reship_of_a_high_value_order_requires_approval():
    facts = make_facts(
        make_order(price="500.00", freight="0.00", status="shipped", delivered_days_ago=None),
        reason=ComplaintReason.NOT_RECEIVED,
    )

    result = verdict(propose(ActionType.RESHIP), facts)

    assert result.requires_approval


def test_escalation_never_requires_approval_and_drops_any_amount():
    facts = make_facts(make_order(), reason=ComplaintReason.OTHER)
    proposal = propose(ActionType.ESCALATE, "999.00", cited=False)

    result = verdict(proposal, facts)

    assert not result.requires_approval
    assert result.action.amount is None


def test_all_violations_are_reported_not_just_the_first():
    facts = make_facts(make_order(status="canceled"), reason=ComplaintReason.OTHER)

    result = verdict(propose(ActionType.REFUND, "9999.00", cited=False), facts)

    assert {
        Violation.ORDER_CANCELLED,
        Violation.ACTION_NOT_ALLOWED,
        Violation.AMOUNT_ABOVE_AVAILABLE,
        Violation.NO_CITATION,
    } <= set(result.violations)


def test_situation_cap_and_value_at_stake_helpers():
    facts = late_facts()

    assert situation_cap(facts) == Decimal("20.00")
    assert value_at_stake(propose(ActionType.ESCALATE), facts) == Decimal("0.00")
