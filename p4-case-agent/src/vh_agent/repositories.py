"""Repository protocols. Business code depends on these, never on a storage engine."""

from contextlib import AbstractContextManager
from typing import Protocol

from vh_core.contracts import Case, ProposedAction

from vh_agent.models import Approval, ApprovalStatus, Resolution, RunOutcome, RunRecord


class CaseNotFoundError(LookupError):
    pass


class ApprovalNotFoundError(LookupError):
    pass


class ApprovalAlreadyDecidedError(Exception):
    pass


class CaseAlreadyHandledError(Exception):
    """The case already has a resolved run or a proposal waiting for approval."""


class CaseBusyError(CaseAlreadyHandledError):
    """Another run of the same case is in progress right now."""


class CaseLock(Protocol):
    def hold(self, case_id: int) -> AbstractContextManager[None]:
        """Exclusive hold on one case for the duration of a run. Raises ``CaseBusyError``."""
        ...


class CaseSource(Protocol):
    def get_case(self, case_id: int) -> Case:
        """Raises ``CaseNotFoundError``."""
        ...


class RunRepository(Protocol):
    def add(
        self, resolution: Resolution, outcome: RunOutcome, failure_reason: str | None
    ) -> RunRecord: ...

    def update_outcome(
        self, run_id: int, outcome: RunOutcome, failure_reason: str | None
    ) -> RunRecord: ...

    def get(self, run_id: int) -> RunRecord | None: ...

    def list_recent(self, limit: int) -> list[RunRecord]: ...

    def has_settled_run(self, case_id: int) -> bool:
        """True when a run for the case is RESOLVED or AWAITING_APPROVAL."""
        ...


class ApprovalRepository(Protocol):
    def create(self, run_id: int, case_id: int, proposal: ProposedAction) -> Approval: ...

    def get(self, approval_id: int) -> Approval | None: ...

    def list_pending(self) -> list[Approval]: ...

    def decide(self, approval_id: int, status: ApprovalStatus, decided_by: str) -> Approval:
        """Atomically move a PENDING approval to APPROVED/REJECTED.

        Raises ``ApprovalNotFoundError`` or ``ApprovalAlreadyDecidedError``.
        """
        ...
