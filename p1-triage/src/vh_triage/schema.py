"""Local schemas of the triage workflow.

``TriageExtraction`` is what the model is asked for. It deliberately has no ``queue``
field: routing is decided in code (see ``routing.py`` and ADR 0002).
``TriageOutcome`` is what every triage system returns, LLM-based or not.
"""

import re
from dataclasses import dataclass
from typing import Any

from pydantic import field_validator
from vh_core.contracts import (
    ComplaintReason,
    DesiredOutcome,
    Frozen,
    Queue,
    TriageResult,
    Urgency,
)

MAX_SUMMARY_CHARS = 200
MAX_PRODUCT_CHARS = 120
_WHITESPACE = re.compile(r"\s+")


class TriageExtraction(Frozen):
    reason: ComplaintReason
    urgency: Urgency
    desired_outcome: DesiredOutcome
    product: str | None = None
    summary: str

    @field_validator("summary")
    @classmethod
    def _one_line_summary(cls, value: str) -> str:
        collapsed = _WHITESPACE.sub(" ", value).strip()
        if not collapsed:
            raise ValueError("summary must not be blank")
        return collapsed[:MAX_SUMMARY_CHARS]

    @field_validator("product")
    @classmethod
    def _blank_product_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = _WHITESPACE.sub(" ", value).strip()
        return cleaned[:MAX_PRODUCT_CHARS] or None


@dataclass(frozen=True)
class TriageOutcome:
    """Result of triaging one complaint with one system.

    ``result`` is ``None`` only when the complaint was sent to ``human_review``;
    in that case ``failure`` says why and ``raw_output`` keeps what the model said.
    """

    system: str
    queue: Queue
    result: TriageResult | None
    cost_usd: float
    latency_ms: float
    attempts: int
    raw_output: str | None = None
    failure: str | None = None

    @property
    def needs_human_review(self) -> bool:
        return self.result is None

    def to_dict(self) -> dict[str, Any]:
        """Flat, JSON-friendly view used by the eval harness and the batch job."""
        result = self.result
        return {
            "system": self.system,
            "queue": self.queue.value,
            "reason": result.reason.value if result else None,
            "urgency": result.urgency.value if result else None,
            "desired_outcome": result.desired_outcome.value if result else None,
            "product": result.product if result else None,
            "summary": result.summary if result else None,
            "attempts": self.attempts,
            "failure": self.failure,
            "raw_output": self.raw_output,
        }
