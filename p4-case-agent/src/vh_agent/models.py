"""Frozen data objects shared by the resolvers, the service, the API and the evals."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field
from vh_core.contracts import Case, CaseStatus, ProposedAction


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RunOutcome(StrEnum):
    RESOLVED = "resolved"  # action executed, reply drafted
    AWAITING_APPROVAL = "awaiting_approval"  # stopped at the gate; nothing executed
    ESCALATED = "escalated"  # deliberate hand-off to a human (incl. guardrail rejections)
    REJECTED = "rejected"  # a human refused the proposal
    FAILED = "failed"  # system problem: limits, LLM/tool errors, failed execution


# A case with one of these outcomes must not be run again (no second refund for it).
SETTLED_OUTCOMES = frozenset({RunOutcome.RESOLVED, RunOutcome.AWAITING_APPROVAL})

OUTCOME_TO_CASE_STATUS: dict[RunOutcome, CaseStatus] = {
    RunOutcome.RESOLVED: CaseStatus.RESOLVED,
    RunOutcome.AWAITING_APPROVAL: CaseStatus.AWAITING_APPROVAL,
    RunOutcome.ESCALATED: CaseStatus.ESCALATED,
    RunOutcome.REJECTED: CaseStatus.ESCALATED,
    RunOutcome.FAILED: CaseStatus.ESCALATED,
}


class FailureReason(StrEnum):
    MAX_STEPS = "max_steps"
    MAX_COST = "max_cost"
    NO_PROPOSAL = "no_proposal"
    LLM_ERROR = "llm_error"
    LLM_REFUSAL = "llm_refusal"
    ORDER_UNAVAILABLE = "order_unavailable"
    POLICY_UNAVAILABLE = "policy_unavailable"
    EXECUTION_FAILED = "execution_failed"
    EXECUTION_BLOCKED = "execution_blocked"
    REJECTED_BY_OPERATOR = "rejected_by_operator"


class TraceEvent(Frozen):
    """One step of a run, kept in ``agent_runs.trace`` (never customer free text)."""

    kind: str  # "llm" | "tool" | "guardrail" | "reprompt"
    name: str
    detail: dict[str, Any] = Field(default_factory=dict)


class Resolution(Frozen):
    """What a resolver (agent or baseline) decided for one case, before any execution."""

    case_id: int
    system: str
    action: ProposedAction  # final, after guardrails
    raw_action: ProposedAction | None = None  # as proposed, before guardrails
    violations: tuple[str, ...] = ()
    requires_approval: bool = False
    steps: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    failure_reason: FailureReason | None = None
    trace: tuple[TraceEvent, ...] = ()


class Resolver(Protocol):
    """Same interface for the agent and the rule baseline, so the eval compares like for like."""

    system_name: str

    def resolve(self, case: Case) -> Resolution: ...


class RunRecord(Frozen):
    run_id: int
    case_id: int
    system: str
    steps: int
    cost_usd: float
    latency_ms: float
    outcome: RunOutcome
    failure_reason: str | None
    action: str
    amount: Decimal | None
    violations: tuple[str, ...]
    trace: tuple[TraceEvent, ...] = ()  # omitted by the API listing (it can be large)
    created_at: datetime


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Approval(Frozen):
    approval_id: int
    run_id: int
    case_id: int
    proposal: ProposedAction
    status: ApprovalStatus
    decided_by: str | None
    decided_at: datetime | None
    created_at: datetime
