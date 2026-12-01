"""Use cases: run a case, list the queue of approvals, approve or reject.

Flow after a resolver decides: escalation or failure is recorded; a value above the
threshold creates a pending approval and stops (nothing executed); anything else is
executed by code. Approving re-checks the guardrails on fresh data, then executes.
"""

import logging
from dataclasses import dataclass

from vh_core.contracts import ActionType, Case, CaseStatus

from vh_agent.executor import ActionExecutor, ExecutionBlockedError, ExecutionResult
from vh_agent.gateway import ToolError
from vh_agent.memory_repos import InMemoryCaseLock
from vh_agent.models import (
    OUTCOME_TO_CASE_STATUS,
    Approval,
    ApprovalStatus,
    FailureReason,
    Resolution,
    Resolver,
    RunOutcome,
    RunRecord,
)
from vh_agent.repositories import (
    ApprovalRepository,
    CaseAlreadyHandledError,
    CaseLock,
    CaseSource,
    RunRepository,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunResult:
    run: RunRecord
    resolution: Resolution
    approval: Approval | None
    execution: ExecutionResult | None

    @property
    def case_status(self) -> CaseStatus:
        return OUTCOME_TO_CASE_STATUS[self.run.outcome]


class CaseRunService:
    def __init__(
        self,
        resolver: Resolver,
        cases: CaseSource,
        runs: RunRepository,
        approvals: ApprovalRepository,
        executor: ActionExecutor,
        locks: CaseLock | None = None,
    ):
        # Single-process default; production passes a lock every API instance shares.
        self._locks = locks or InMemoryCaseLock()
        self._resolver = resolver
        self._cases = cases
        self._runs = runs
        self._approvals = approvals
        self._executor = executor

    def run_case(self, case_id: int) -> RunResult:
        case = self._cases.get_case(case_id)
        # The lock makes "check, resolve, execute, record" one unit per case, so two
        # simultaneous runs cannot both pass the settled check and both open a refund.
        with self._locks.hold(case_id):
            if self._runs.has_settled_run(case_id):
                raise CaseAlreadyHandledError(
                    f"Case {case_id} is already resolved or waiting for approval."
                )
            return self._run_locked(case)

    def _run_locked(self, case: Case) -> RunResult:
        resolution = self._resolver.resolve(case)
        if resolution.failure_reason is not None:
            return self._record(resolution, RunOutcome.FAILED, resolution.failure_reason.value)
        if resolution.action.action is ActionType.ESCALATE:
            return self._record(resolution, RunOutcome.ESCALATED, None)
        if resolution.requires_approval:
            return self._await_approval(resolution)
        try:
            execution = self._executor.execute(case, resolution.action)
        except (ExecutionBlockedError, ToolError) as exc:
            reason = _execution_failure(exc)
            return self._record(resolution, RunOutcome.FAILED, reason.value)
        return self._record(resolution, RunOutcome.RESOLVED, None, execution=execution)

    def approve(self, approval_id: int, operator: str) -> RunResult:
        approval = self._approvals.decide(approval_id, ApprovalStatus.APPROVED, operator)
        case = self._cases.get_case(approval.case_id)
        try:
            execution = self._executor.execute(case, approval.proposal, approved_by=operator)
        except (ExecutionBlockedError, ToolError) as exc:
            reason = _execution_failure(exc)
            run = self._runs.update_outcome(approval.run_id, RunOutcome.FAILED, reason.value)
            return RunResult(run, self._stub_resolution(run, approval), approval, None)
        run = self._runs.update_outcome(approval.run_id, RunOutcome.RESOLVED, None)
        return RunResult(run, self._stub_resolution(run, approval), approval, execution)

    def reject(self, approval_id: int, operator: str) -> RunResult:
        approval = self._approvals.decide(approval_id, ApprovalStatus.REJECTED, operator)
        reason = FailureReason.REJECTED_BY_OPERATOR.value
        run = self._runs.update_outcome(approval.run_id, RunOutcome.REJECTED, reason)
        return RunResult(run, self._stub_resolution(run, approval), approval, None)

    def pending_approvals(self) -> list[Approval]:
        return self._approvals.list_pending()

    def recent_runs(self, limit: int) -> list[RunRecord]:
        return self._runs.list_recent(limit)

    def _await_approval(self, resolution: Resolution) -> RunResult:
        run = self._runs.add(resolution, RunOutcome.AWAITING_APPROVAL, None)
        approval = self._approvals.create(run.run_id, resolution.case_id, resolution.action)
        return RunResult(run, resolution, approval, None)

    def _record(
        self,
        resolution: Resolution,
        outcome: RunOutcome,
        failure_reason: str | None,
        execution: ExecutionResult | None = None,
    ) -> RunResult:
        run = self._runs.add(resolution, outcome, failure_reason)
        return RunResult(run, resolution, None, execution)

    @staticmethod
    def _stub_resolution(run: RunRecord, approval: Approval) -> Resolution:
        """Resolution view for decisions made after the run (no new model call happened)."""
        return Resolution(
            case_id=run.case_id,
            system=run.system,
            action=approval.proposal,
            violations=run.violations,
            steps=run.steps,
            cost_usd=run.cost_usd,
            latency_ms=run.latency_ms,
            trace=run.trace,
        )


def _execution_failure(exc: Exception) -> FailureReason:
    if isinstance(exc, ExecutionBlockedError):
        logger.warning("execution blocked: %s", exc)
        return FailureReason.EXECUTION_BLOCKED
    logger.error("execution failed: %s", exc)
    return FailureReason.EXECUTION_FAILED
