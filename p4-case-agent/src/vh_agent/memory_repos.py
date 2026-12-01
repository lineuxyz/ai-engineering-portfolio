"""In-memory repositories for tests, offline demos and the evals. Thread-safe."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from vh_core.contracts import Case, ProposedAction

from vh_agent.models import (
    SETTLED_OUTCOMES,
    Approval,
    ApprovalStatus,
    Resolution,
    RunOutcome,
    RunRecord,
)
from vh_agent.repositories import (
    ApprovalAlreadyDecidedError,
    ApprovalNotFoundError,
    CaseBusyError,
    CaseNotFoundError,
)


class InMemoryCaseSource:
    def __init__(self, cases: list[Case]):
        self._cases = {case.case_id: case for case in cases}

    def get_case(self, case_id: int) -> Case:
        try:
            return self._cases[case_id]
        except KeyError as exc:
            raise CaseNotFoundError(f"Case {case_id} not found.") from exc


class InMemoryCaseLock:
    """Single-process lock. Production uses ``PostgresCaseLock`` so every instance agrees."""

    def __init__(self) -> None:
        self._held: set[int] = set()
        self._guard = threading.Lock()

    @contextmanager
    def hold(self, case_id: int) -> Iterator[None]:
        with self._guard:
            if case_id in self._held:
                raise CaseBusyError(f"Case {case_id} is being processed by another run.")
            self._held.add(case_id)
        try:
            yield
        finally:
            with self._guard:
                self._held.discard(case_id)


class InMemoryRunRepository:
    def __init__(self) -> None:
        self._runs: dict[int, RunRecord] = {}
        self._lock = threading.Lock()

    def add(
        self, resolution: Resolution, outcome: RunOutcome, failure_reason: str | None
    ) -> RunRecord:
        with self._lock:
            run_id = len(self._runs) + 1
            record = RunRecord(
                run_id=run_id,
                case_id=resolution.case_id,
                system=resolution.system,
                steps=resolution.steps,
                cost_usd=resolution.cost_usd,
                latency_ms=resolution.latency_ms,
                outcome=outcome,
                failure_reason=failure_reason,
                action=resolution.action.action.value,
                amount=resolution.action.amount,
                violations=resolution.violations,
                trace=resolution.trace,
                created_at=datetime.now(UTC),
            )
            self._runs[run_id] = record
            return record

    def update_outcome(
        self, run_id: int, outcome: RunOutcome, failure_reason: str | None
    ) -> RunRecord:
        with self._lock:
            updated = self._runs[run_id].model_copy(
                update={"outcome": outcome, "failure_reason": failure_reason}
            )
            self._runs[run_id] = updated
            return updated

    def get(self, run_id: int) -> RunRecord | None:
        return self._runs.get(run_id)

    def list_recent(self, limit: int) -> list[RunRecord]:
        with self._lock:
            return sorted(self._runs.values(), key=lambda r: r.run_id, reverse=True)[:limit]

    def has_settled_run(self, case_id: int) -> bool:
        with self._lock:
            return any(
                run.case_id == case_id and run.outcome in SETTLED_OUTCOMES
                for run in self._runs.values()
            )


class InMemoryApprovalRepository:
    def __init__(self) -> None:
        self._approvals: dict[int, Approval] = {}
        self._lock = threading.Lock()

    def create(self, run_id: int, case_id: int, proposal: ProposedAction) -> Approval:
        with self._lock:
            approval_id = len(self._approvals) + 1
            approval = Approval(
                approval_id=approval_id,
                run_id=run_id,
                case_id=case_id,
                proposal=proposal,
                status=ApprovalStatus.PENDING,
                decided_by=None,
                decided_at=None,
                created_at=datetime.now(UTC),
            )
            self._approvals[approval_id] = approval
            return approval

    def get(self, approval_id: int) -> Approval | None:
        return self._approvals.get(approval_id)

    def list_pending(self) -> list[Approval]:
        with self._lock:
            pending = [a for a in self._approvals.values() if a.status is ApprovalStatus.PENDING]
        return sorted(pending, key=lambda a: a.approval_id)

    def decide(self, approval_id: int, status: ApprovalStatus, decided_by: str) -> Approval:
        with self._lock:
            current = self._approvals.get(approval_id)
            if current is None:
                raise ApprovalNotFoundError(f"Approval {approval_id} not found.")
            if current.status is not ApprovalStatus.PENDING:
                raise ApprovalAlreadyDecidedError(f"Approval {approval_id} was already decided.")
            decided = current.model_copy(
                update={"status": status, "decided_by": decided_by, "decided_at": datetime.now(UTC)}
            )
            self._approvals[approval_id] = decided
            return decided
