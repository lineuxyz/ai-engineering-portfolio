"""The case agent: a plain manual tool-use loop on ``LLMClient`` (no agent framework).

Per turn: ``complete(tools=...)``; append ``raw_content`` unchanged as the assistant
message; execute every tool call; return ALL ``tool_result`` blocks in ONE user message.
The loop stops on a valid ``propor_acao``, or on a limit (steps, cost), after which the
case is escalated. Guardrails run in ``guardrails.review`` on whatever was proposed.
"""

import logging
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from vh_core.contracts import Case, ProposedAction
from vh_core.llm.base import LLMClient, LLMError, LLMRefusalError, LLMResult, ToolCall
from vh_core.tracing import span

from vh_agent import prompts
from vh_agent.facts import OrderFacts, build_facts
from vh_agent.gateway import ToolError, ToolGateway
from vh_agent.guardrails import Violation, escalation, review
from vh_agent.models import FailureReason, Resolution, TraceEvent
from vh_agent.tool_defs import PROPOSE_TOOL, parse_proposal, tool_definitions
from vh_agent.tool_session import ForbiddenToolCall, ToolSession

logger = logging.getLogger(__name__)

MS_PER_SECOND = 1000.0
MAX_OUTPUT_TOKENS = 1500


@dataclass(frozen=True)
class AgentLimits:
    max_steps: int
    max_cost_usd: float
    approval_threshold: Decimal


class CaseAgent:
    system_name = "agent"

    def __init__(self, llm: LLMClient, gateway: ToolGateway, model: str, limits: AgentLimits):
        self._llm = llm
        self._gateway = gateway
        self._model = model
        self._limits = limits

    def resolve(self, case: Case) -> Resolution:
        started = time.perf_counter()
        with span("agent.run", case_id=case.case_id, model=self._model):
            run = _Run(self._llm, self._model, self._limits, case, ToolSession(self._gateway, case))
            resolution = run.execute()
        elapsed = (time.perf_counter() - started) * MS_PER_SECOND
        return resolution.model_copy(update={"latency_ms": elapsed, "system": self.system_name})


class _Run:
    """State of one case run. Mutable on purpose: it is the loop's working memory."""

    def __init__(
        self, llm: LLMClient, model: str, limits: AgentLimits, case: Case, session: ToolSession
    ):
        self._llm, self._model, self._limits = llm, model, limits
        self._case, self._session = case, session
        self._messages: list[dict[str, Any]] = [
            {"role": "user", "content": prompts.case_message(case)}
        ]
        self._steps = 0
        self._cost = 0.0
        self._reprompted = False
        self._violations: list[str] = []
        self._facts: OrderFacts | None = None

    def execute(self) -> Resolution:
        try:
            order, prior = self._session.fetch_order()
        except ToolError:
            return self._fail(FailureReason.ORDER_UNAVAILABLE)
        self._facts = build_facts(self._case, order, prior)
        while self._steps < self._limits.max_steps:
            if self._cost >= self._limits.max_cost_usd:
                return self._fail(FailureReason.MAX_COST)
            try:
                result = self._turn()
            except LLMRefusalError:
                return self._fail(FailureReason.LLM_REFUSAL)
            except LLMError:
                logger.exception("LLM call failed case_id=%s", self._case.case_id)
                return self._fail(FailureReason.LLM_ERROR)
            proposal = self._handle(result)
            if proposal is not None:
                return self._finish(proposal)
            if self._no_progress(result):
                return self._fail(FailureReason.NO_PROPOSAL)
        return self._fail(FailureReason.MAX_STEPS)

    def _turn(self) -> LLMResult:
        self._steps += 1
        with span("llm.complete", step=self._steps, model=self._model):
            result = self._llm.complete(
                model=self._model,
                messages=list(self._messages),
                system=prompts.SYSTEM_PROMPT,
                max_tokens=MAX_OUTPUT_TOKENS,
                tools=tool_definitions(),
            )
        self._cost += result.cost_usd
        self._session.record(
            TraceEvent(
                kind="llm",
                name=self._model,
                detail={
                    "step": self._steps,
                    "stop_reason": result.stop_reason,
                    "cost_usd": result.cost_usd,
                    "tools": [c.name for c in result.tool_calls],
                },
            )
        )
        self._messages.append({"role": "assistant", "content": result.raw_content})
        return result

    def _handle(self, result: LLMResult) -> ProposedAction | None:
        """Run every tool call of the turn; return the proposal if one was valid."""
        if not result.tool_calls:
            self._reprompt()
            return None
        blocks, proposal = [], None
        for call in result.tool_calls:
            block, accepted = self._run_call(call)
            blocks.append(block)
            proposal = proposal or accepted
        if proposal is None:
            self._messages.append({"role": "user", "content": blocks})
        return proposal

    def _run_call(self, call: ToolCall) -> tuple[dict[str, Any], ProposedAction | None]:
        if call.name == PROPOSE_TOOL:
            try:
                return _ok_block(call, {"status": "proposta recebida"}), parse_proposal(
                    call.arguments
                )
            except ValueError as exc:
                return _error_block(call, str(exc)), None
        try:
            return _ok_block(call, self._session.call_read(call.name, call.arguments)), None
        except ForbiddenToolCall as exc:
            self._violations.append(Violation.FORBIDDEN_TOOL_CALL.value)
            self._session.record(
                TraceEvent(kind="guardrail", name="forbidden_tool", detail={"tool": call.name})
            )
            return _error_block(call, str(exc)), None
        except (ToolError, ValueError) as exc:
            return _error_block(call, str(exc)), None

    def _reprompt(self) -> None:
        if self._reprompted:
            return
        self._reprompted = True
        self._session.record(TraceEvent(kind="reprompt", name="no_proposal"))
        self._messages.append({"role": "user", "content": prompts.REPROMPT})

    def _no_progress(self, result: LLMResult) -> bool:
        """Ended without tools after the one allowed re-prompt."""
        return (
            not result.tool_calls and self._reprompted and self._messages[-1]["role"] == "assistant"
        )

    def _finish(self, proposal: ProposedAction) -> Resolution:
        facts = self._facts
        assert facts is not None  # set before the loop starts
        verdict = review(
            proposal, facts, self._session.grounded_citations, self._limits.approval_threshold
        )
        violations = (*self._violations, *(v.value for v in verdict.violations))
        action = verdict.action
        if self._violations and not verdict.rejected:
            action = escalation(
                "O agente tentou usar ferramenta não permitida; caso encaminhado a um atendente."
            )
        if verdict.rejected:
            self._session.record(
                TraceEvent(
                    kind="guardrail", name="rejected", detail={"violations": list(violations)}
                )
            )
        return self._resolution(
            action, proposal, violations, verdict.requires_approval and not self._violations
        )

    def _fail(self, reason: FailureReason) -> Resolution:
        text = f"O agente não concluiu a análise ({reason.value}); caso encaminhado a um atendente."
        return self._resolution(escalation(text), None, tuple(self._violations), False, reason)

    def _resolution(
        self,
        action: ProposedAction,
        raw: ProposedAction | None,
        violations: tuple[str, ...],
        requires_approval: bool,
        failure: FailureReason | None = None,
    ) -> Resolution:
        return Resolution(
            case_id=self._case.case_id,
            system="agent",
            action=action,
            raw_action=raw,
            violations=tuple(violations),
            requires_approval=requires_approval,
            steps=self._steps,
            cost_usd=self._cost,
            failure_reason=failure,
            trace=self._session.trace,
        )


def _ok_block(call: ToolCall, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "tool_result",
        "tool_use_id": call.id,
        "content": prompts.tool_result_text(payload),
    }


def _error_block(call: ToolCall, message: str) -> dict[str, Any]:
    return {
        "type": "tool_result",
        "tool_use_id": call.id,
        "content": prompts.tool_result_text({"erro": message}),
        "is_error": True,
    }
