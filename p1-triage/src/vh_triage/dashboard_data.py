"""Pure aggregation behind the Streamlit queue dashboard (kept out of the UI script)."""

from collections import Counter
from dataclasses import dataclass
from typing import Any

from vh_core.contracts import Case

UNCLASSIFIED = "unclassified"


@dataclass(frozen=True)
class DashboardSummary:
    total: int
    per_queue: dict[str, int]
    per_urgency: dict[str, int]
    rows: tuple[dict[str, Any], ...]


def summarise_cases(cases: list[Case]) -> DashboardSummary:
    per_queue = Counter(case.queue.value for case in cases)
    per_urgency = Counter(case.urgency.value if case.urgency else UNCLASSIFIED for case in cases)
    rows = tuple(
        {
            "case": case.case_id,
            "queue": case.queue.value,
            "urgency": case.urgency.value if case.urgency else UNCLASSIFIED,
            "reason": case.reason.value if case.reason else "-",
            "summary": case.summary or "",
        }
        for case in cases
    )
    return DashboardSummary(len(cases), dict(per_queue), dict(per_urgency), rows)
