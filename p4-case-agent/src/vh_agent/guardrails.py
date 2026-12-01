"""Business rules enforced in code. The model proposes; this module disposes.

``review`` takes a proposal (from the agent or from the rule baseline) plus verified
facts and returns a verdict: either the proposal (with canonical citations) or an
escalation, plus every violated rule. Nothing here reads the prompt or model output
beyond the typed ``ProposedAction``.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from vh_core.contracts import ActionType, Citation, ProposedAction

from vh_agent.facts import ZERO, OrderFacts, Situation, to_money

CDC_ART49_WINDOW_DAYS = 7  # CDC art. 49: withdrawal within 7 days of receiving the product


class Violation(StrEnum):
    ORDER_CANCELLED = "order_cancelled"
    ACTION_NOT_ALLOWED = "action_not_allowed"
    MISSING_AMOUNT = "missing_amount"
    INVALID_AMOUNT = "invalid_amount"
    UNEXPECTED_AMOUNT = "unexpected_amount"
    REFUND_ABOVE_PAID = "refund_above_paid"
    AMOUNT_ABOVE_AVAILABLE = "amount_above_available"
    AMOUNT_ABOVE_SITUATION_CAP = "amount_above_situation_cap"
    NOT_LATE = "not_late"
    ALREADY_DELIVERED = "already_delivered"
    OUTSIDE_REGRET_WINDOW = "outside_regret_window"
    NO_DUPLICATE_CHARGE = "no_duplicate_charge"
    NO_CITATION = "no_citation"
    UNGROUNDED_CITATION = "ungrounded_citation"
    FORBIDDEN_TOOL_CALL = "forbidden_tool_call"


ESCALATE_ONLY = frozenset({ActionType.ESCALATE})
_ALLOWED_ACTIONS: dict[Situation, frozenset[ActionType]] = {
    Situation.LATE_DELIVERY: frozenset({ActionType.REFUND, ActionType.COUPON, ActionType.ESCALATE}),
    Situation.NOT_RECEIVED: frozenset({ActionType.REFUND, ActionType.RESHIP, ActionType.ESCALATE}),
    Situation.WRONG_OR_DEFECTIVE: frozenset(
        {ActionType.REFUND, ActionType.RESHIP, ActionType.ESCALATE}
    ),
    Situation.BILLING_DUPLICATE: frozenset({ActionType.REFUND, ActionType.ESCALATE}),
    Situation.REGRET: frozenset({ActionType.REFUND, ActionType.ESCALATE}),
    Situation.UNCLEAR: ESCALATE_ONLY,
}
_MONEY_ACTIONS = frozenset({ActionType.REFUND, ActionType.COUPON})


@dataclass(frozen=True)
class Verdict:
    action: ProposedAction
    violations: tuple[Violation, ...]
    requires_approval: bool

    @property
    def rejected(self) -> bool:
        return bool(self.violations)


def situation_cap(facts: OrderFacts) -> Decimal:
    """Largest money amount the situation justifies, already bounded by what is refundable."""
    available = facts.available_to_refund
    if facts.situation is Situation.LATE_DELIVERY:
        return min(facts.freight_total, available)
    if facts.situation is Situation.BILLING_DUPLICATE:
        return min(facts.duplicate_charge, available)
    if facts.situation is Situation.UNCLEAR:
        return ZERO
    return available


def value_at_stake(action: ProposedAction, facts: OrderFacts) -> Decimal:
    if action.action in _MONEY_ACTIONS:
        return action.amount or ZERO
    if action.action is ActionType.RESHIP:
        return facts.items_price_total
    return ZERO


def approval_exposure(action: ProposedAction, facts: OrderFacts) -> Decimal:
    """Value compared with the approval threshold.

    For money actions, refunds already paid on the order count too, so two runs of
    R$ 150 each cannot slip under a R$ 200 gate one after the other.
    """
    stake = value_at_stake(action, facts)
    if action.action in _MONEY_ACTIONS:
        return stake + facts.prior_refunds_total
    return stake


def _check_order_and_action(p: ProposedAction, facts: OrderFacts) -> list[Violation]:
    found = []
    if facts.is_cancelled:
        found.append(Violation.ORDER_CANCELLED)
    if p.action not in _ALLOWED_ACTIONS[facts.situation]:
        found.append(Violation.ACTION_NOT_ALLOWED)
    return found


def _check_amount_shape(p: ProposedAction, _facts: OrderFacts) -> list[Violation]:
    if p.action is ActionType.RESHIP and p.amount is not None:
        return [Violation.UNEXPECTED_AMOUNT]
    if p.action not in _MONEY_ACTIONS:
        return []
    if p.amount is None or p.amount <= ZERO:
        return [Violation.MISSING_AMOUNT]
    if to_money(p.amount) != p.amount:
        return [Violation.INVALID_AMOUNT]
    return []


def _check_amount_limits(p: ProposedAction, facts: OrderFacts) -> list[Violation]:
    if p.action not in _MONEY_ACTIONS or p.amount is None or p.amount <= ZERO:
        return []
    found = []
    if p.action is ActionType.REFUND and p.amount > facts.total_paid:
        found.append(Violation.REFUND_ABOVE_PAID)
    if p.amount > facts.available_to_refund:
        found.append(Violation.AMOUNT_ABOVE_AVAILABLE)
    if p.amount > situation_cap(facts):
        found.append(Violation.AMOUNT_ABOVE_SITUATION_CAP)
    return found


def _check_preconditions(p: ProposedAction, facts: OrderFacts) -> list[Violation]:
    if p.action is ActionType.ESCALATE:
        return []
    if facts.situation is Situation.LATE_DELIVERY and not facts.is_late:
        return [Violation.NOT_LATE]
    if facts.situation is Situation.NOT_RECEIVED and facts.delivered_at is not None:
        # The complaint text says it never arrived; the order record says it did.
        return [Violation.ALREADY_DELIVERED]
    if facts.situation is Situation.BILLING_DUPLICATE and facts.duplicate_charge <= ZERO:
        return [Violation.NO_DUPLICATE_CHARGE]
    if facts.situation is Situation.REGRET:
        days = facts.days_since_delivery()
        if days is None or days < 0 or days > CDC_ART49_WINDOW_DAYS:
            return [Violation.OUTSIDE_REGRET_WINDOW]
    return []


def _check_citations(
    p: ProposedAction, _facts: OrderFacts, grounded: Mapping[str, Citation]
) -> list[Violation]:
    if p.action is ActionType.ESCALATE:
        return []
    if not p.citations:
        return [Violation.NO_CITATION]
    if any(c.chunk_id not in grounded for c in p.citations):
        return [Violation.UNGROUNDED_CITATION]
    return []


def find_violations(
    p: ProposedAction, facts: OrderFacts, grounded: Mapping[str, Citation]
) -> tuple[Violation, ...]:
    """Every rule the proposal breaks (empty tuple = compliant). Also used before execution."""
    if p.action is ActionType.ESCALATE:
        return ()
    checks: tuple[Callable[[], list[Violation]], ...] = (
        lambda: _check_order_and_action(p, facts),
        lambda: _check_amount_shape(p, facts),
        lambda: _check_amount_limits(p, facts),
        lambda: _check_preconditions(p, facts),
        lambda: _check_citations(p, facts, grounded),
    )
    ordered = dict.fromkeys(v for check in checks for v in check())
    return tuple(ordered)


def escalation(reason: str) -> ProposedAction:
    return ProposedAction(action=ActionType.ESCALATE, justification=reason)


def _rejection_text(violations: tuple[Violation, ...]) -> str:
    codes = ", ".join(v.value for v in violations)
    return (
        "A proposta automática violou regras de negócio e foi rejeitada "
        f"({codes}). Caso encaminhado a um atendente humano."
    )


def review(
    proposal: ProposedAction,
    facts: OrderFacts,
    grounded: Mapping[str, Citation],
    approval_threshold: Decimal,
) -> Verdict:
    """Check one proposal against every rule. Violations replace it with an escalation."""
    violations = find_violations(proposal, facts, grounded)
    if violations:
        return Verdict(escalation(_rejection_text(violations)), violations, requires_approval=False)
    if proposal.action is ActionType.ESCALATE:
        return Verdict(proposal.model_copy(update={"amount": None}), (), requires_approval=False)
    canonical = [grounded[c.chunk_id] for c in proposal.citations]
    final = proposal.model_copy(update={"citations": canonical})
    needs_approval = approval_exposure(final, facts) > approval_threshold
    return Verdict(final, (), requires_approval=needs_approval)
