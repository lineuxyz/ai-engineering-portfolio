"""In-memory repositories for tests and offline demos."""

from collections.abc import Callable
from datetime import UTC, datetime

from vh_core.contracts import Case, CaseStatus, Queue

from vh_triage.repository import (
    DEFAULT_CASE_LIMIT,
    Complaint,
    NewCase,
    case_values,
)


class InMemoryCaseRepository:
    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self._clock = clock
        self._cases: dict[tuple[str, str], Case] = {}
        self.raw_outputs: dict[tuple[str, str], str | None] = {}

    def add(self, new_case: NewCase) -> bool:
        key = (new_case.review_id, new_case.order_id)
        if key in self._cases:
            return False
        values = case_values(new_case)
        self.raw_outputs[key] = values.pop("raw_output")
        values.pop("triage_system")
        self._cases[key] = Case(
            case_id=len(self._cases) + 1,
            status=CaseStatus.OPEN,
            created_at=self._clock(),
            **values,
        )
        return True

    def has_case(self, review_id: str, order_id: str) -> bool:
        return (review_id, order_id) in self._cases

    def list_cases(
        self,
        queue: Queue | None = None,
        status: CaseStatus | None = None,
        limit: int = DEFAULT_CASE_LIMIT,
    ) -> list[Case]:
        matching = [
            case
            for case in self._cases.values()
            if (queue is None or case.queue == queue) and (status is None or case.status == status)
        ]
        return matching[:limit]


class InMemoryComplaintSource:
    def __init__(
        self, complaints: list[Complaint], repository: InMemoryCaseRepository | None = None
    ):
        self._complaints = list(complaints)
        self._repository = repository

    def fetch_untriaged(self, limit: int) -> list[Complaint]:
        pending = [c for c in self._complaints if not self._is_triaged(c)]
        return pending[:limit]

    def fetch_pool(self) -> list[Complaint]:
        return list(self._complaints)

    def _is_triaged(self, complaint: Complaint) -> bool:
        if self._repository is None:
            return False
        return self._repository.has_case(complaint.review_id, complaint.order_id)
