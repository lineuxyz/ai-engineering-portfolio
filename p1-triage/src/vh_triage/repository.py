"""Data-access contracts (repository pattern). Business code depends on these protocols;
Postgres and in-memory implementations live in ``postgres.py`` and ``memory.py``."""

from dataclasses import dataclass
from typing import Any, Protocol

from vh_core.contracts import Case, CaseStatus, Queue

from vh_triage.schema import TriageOutcome

DEFAULT_CASE_LIMIT = 50
MAX_CASE_LIMIT = 200
HUMAN_REVIEW_PREFIX = "Revisão humana"


class RepositoryError(Exception):
    """Storage failed. The message is safe to show; details are logged server-side."""


@dataclass(frozen=True)
class Complaint:
    """A score-1/2 review with a comment, treated as a complaint."""

    review_id: str
    order_id: str
    text: str
    score: int


@dataclass(frozen=True)
class NewCase:
    review_id: str
    order_id: str
    customer_text: str
    outcome: TriageOutcome


class CaseRepository(Protocol):
    def add(self, new_case: NewCase) -> bool:
        """Insert a case. Returns False (and changes nothing) if it already exists."""
        ...

    def list_cases(
        self,
        queue: Queue | None = None,
        status: CaseStatus | None = None,
        limit: int = DEFAULT_CASE_LIMIT,
    ) -> list[Case]: ...


class ComplaintSource(Protocol):
    def fetch_untriaged(self, limit: int) -> list[Complaint]: ...

    def fetch_pool(self) -> list[Complaint]:
        """Every complaint, triaged or not (used to draw the labelling sample)."""
        ...


def human_review_summary(outcome: TriageOutcome) -> str:
    return f"{HUMAN_REVIEW_PREFIX}: {outcome.failure or 'falha na triagem automática'}"


def case_values(new_case: NewCase) -> dict[str, Any]:
    """Column values for the ``cases`` row. A human-review case has no classification."""
    outcome = new_case.outcome
    result = outcome.result
    return {
        "review_id": new_case.review_id,
        "order_id": new_case.order_id,
        "customer_text": new_case.customer_text,
        "reason": result.reason.value if result else None,
        "urgency": result.urgency.value if result else None,
        "desired_outcome": result.desired_outcome.value if result else None,
        "product": result.product if result else None,
        "summary": result.summary if result else human_review_summary(outcome),
        "queue": outcome.queue.value,
        "triage_system": outcome.system,
        "raw_output": outcome.raw_output,
    }
