"""Executes an approved proposal. Code, never the model, holds the write tool.

Before any write the order is fetched again and the guardrails re-run on fresh data:
an approval can be hours old, and prior refunds may have changed meanwhile.
"""

from dataclasses import dataclass
from typing import Any

from vh_core.contracts import ActionType, Case, ProposedAction, ToolName
from vh_core.tracing import span

from vh_agent.facts import build_facts
from vh_agent.gateway import ToolGateway
from vh_agent.guardrails import find_violations
from vh_agent.replies import safe_reply
from vh_agent.tool_session import ToolSession

MAX_REASON_CHARS = 300
KIND_REFUND_OPENED = "refund_opened"
# P3 exposes no write tool for these yet: they are recorded for a human to carry out.
KIND_RECORDED_ONLY = "recorded_only"


class ExecutionBlockedError(Exception):
    """Fresh data shows the approved proposal now breaks a rule. Nothing was written."""

    def __init__(self, violations: tuple[str, ...]):
        super().__init__(f"Execution blocked by guardrails: {', '.join(violations)}")
        self.violations = violations


@dataclass(frozen=True)
class ExecutionResult:
    kind: str
    customer_reply: str
    detail: dict[str, Any]


class ActionExecutor:
    def __init__(self, gateway: ToolGateway):
        self._gateway = gateway

    def execute(
        self, case: Case, action: ProposedAction, approved_by: str | None = None
    ) -> ExecutionResult:
        """Raises ``ExecutionBlockedError`` or ``ToolError``; never half-executes silently."""
        session = ToolSession(self._gateway, case)
        order, prior = session.fetch_order()
        facts = build_facts(case, order, prior)
        grounded = {c.chunk_id: c for c in action.citations}
        violations = find_violations(action, facts, grounded)
        if violations:
            raise ExecutionBlockedError(tuple(v.value for v in violations))
        reply = safe_reply(action.customer_reply, action.action, action.amount)
        if action.action is not ActionType.REFUND:
            return ExecutionResult(KIND_RECORDED_ONLY, reply, {"action": action.action.value})
        return ExecutionResult(
            KIND_REFUND_OPENED, reply, self._open_refund(case, action, approved_by)
        )

    def _open_refund(
        self, case: Case, action: ProposedAction, approved_by: str | None
    ) -> dict[str, Any]:
        note = f" [aprovado por {approved_by}]" if approved_by else ""
        arguments = {
            "order_id": case.order_id,
            "amount": str(action.amount),
            "reason": f"{action.justification}{note}"[:MAX_REASON_CHARS],
            "case_id": case.case_id,
            "idempotency_key": f"p4-case{case.case_id}-refund-{action.amount}",
        }
        with span("execute.refund", case_id=case.case_id):
            self._gateway.call(ToolName.OPEN_REFUND.value, {**arguments, "confirmar": False})
            return self._gateway.call(ToolName.OPEN_REFUND.value, {**arguments, "confirmar": True})
