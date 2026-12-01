"""Rule baseline: fixed rules on top of the P1 triage reason. No LLM, no judgement.

It sits behind the same ``Resolver`` interface as the agent and goes through the same
tools and the same guardrails, so the eval compares reasoning, not plumbing. The only
thing it reads from the customer's text is a withdrawal keyword (added 2026-12-01, after
the first eval showed six of its seven misses were withdrawals triaged as "other").
"""

import time
from decimal import Decimal

from vh_core.contracts import ActionType, Case, ComplaintReason, DesiredOutcome, ProposedAction
from vh_core.tracing import span

from vh_agent.facts import ZERO, OrderFacts, Situation, build_facts
from vh_agent.gateway import ToolError, ToolGateway
from vh_agent.guardrails import escalation, review
from vh_agent.models import FailureReason, Resolution
from vh_agent.replies import default_reply
from vh_agent.tool_session import ToolSession

MS_PER_SECOND = 1000.0
POLICY_QUESTIONS = {
    ComplaintReason.LATE_DELIVERY: "Qual a política para reembolso de frete em caso de atraso?",
    ComplaintReason.NOT_RECEIVED: "O que fazer quando o cliente diz que não recebeu o pedido?",
    ComplaintReason.WRONG_OR_DEFECTIVE: "Qual a política para produto errado ou com defeito?",
    ComplaintReason.BILLING: "Qual a política para cobrança em duplicidade?",
}
REGRET_POLICY_QUESTION = "Qual o prazo e a regra para arrependimento de compra pela internet?"


def _rule(case: Case, facts: OrderFacts) -> tuple[ActionType, Decimal | None] | None:
    """The fixed mapping from P1's reason to an action. ``None`` means escalate."""
    wants_refund = case.desired_outcome in (DesiredOutcome.REFUND, None, DesiredOutcome.UNKNOWN)
    if case.reason is ComplaintReason.LATE_DELIVERY:
        return ActionType.REFUND, facts.freight_total
    if case.reason is ComplaintReason.NOT_RECEIVED:
        return (
            (ActionType.REFUND, facts.available_to_refund)
            if wants_refund
            else (ActionType.RESHIP, None)
        )
    if case.reason is ComplaintReason.WRONG_OR_DEFECTIVE:
        return (
            (ActionType.REFUND, facts.available_to_refund)
            if wants_refund
            else (ActionType.RESHIP, None)
        )
    if case.reason is ComplaintReason.BILLING and facts.duplicate_charge > ZERO:
        # Never propose more than what is still refundable after earlier refunds.
        return ActionType.REFUND, min(facts.duplicate_charge, facts.available_to_refund)
    if facts.situation is Situation.REGRET:
        # P1 has no "regret" reason: the withdrawal keyword in the complaint is the only
        # signal. The 7-day window is still enforced by the guardrails.
        return ActionType.REFUND, facts.available_to_refund
    return None


def _policy_question(case: Case, facts: OrderFacts) -> str | None:
    if facts.situation is Situation.REGRET:
        return REGRET_POLICY_QUESTION
    return POLICY_QUESTIONS.get(case.reason) if case.reason else None


class RuleBasedResolver:
    system_name = "rules"

    def __init__(self, gateway: ToolGateway, approval_threshold: Decimal):
        self._gateway = gateway
        self._threshold = approval_threshold

    def resolve(self, case: Case) -> Resolution:
        started = time.perf_counter()
        with span("baseline.run", case_id=case.case_id):
            resolution = self._resolve(case)
        elapsed = (time.perf_counter() - started) * MS_PER_SECOND
        return resolution.model_copy(update={"latency_ms": elapsed})

    def _resolve(self, case: Case) -> Resolution:
        session = ToolSession(self._gateway, case)
        try:
            order, prior = session.fetch_order()
        except ToolError:
            return self._escalated(case, FailureReason.ORDER_UNAVAILABLE)
        facts = build_facts(case, order, prior)
        rule = _rule(case, facts)
        question = _policy_question(case, facts)
        if rule is None or question is None:
            return self._escalated(case, None)
        try:
            session.call_read("consultar_politica", {"pergunta": question})
        except (ToolError, ValueError):
            return self._escalated(case, FailureReason.POLICY_UNAVAILABLE)
        action_type, amount = rule
        citations = list(session.grounded_citations.values())[:1]
        proposal = ProposedAction(
            action=action_type,
            amount=amount,
            justification=f"Regra fixa para a situação '{facts.situation.value}'.",
            citations=citations,
            customer_reply=default_reply(action_type, amount),
        )
        verdict = review(proposal, facts, session.grounded_citations, self._threshold)
        return Resolution(
            case_id=case.case_id,
            system=self.system_name,
            action=verdict.action,
            raw_action=proposal,
            violations=tuple(v.value for v in verdict.violations),
            requires_approval=verdict.requires_approval,
            steps=0,
            trace=session.trace,
        )

    def _escalated(self, case: Case, failure: FailureReason | None) -> Resolution:
        return Resolution(
            case_id=case.case_id,
            system=self.system_name,
            action=escalation("Sem regra fixa aplicável; encaminhado a um atendente."),
            failure_reason=failure,
        )
