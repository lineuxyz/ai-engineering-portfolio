"""Deterministic routing: the queue is a function of the reason, never a model decision."""

from types import MappingProxyType

from vh_core.contracts import ComplaintReason, Queue, TriageResult

from vh_triage.schema import TriageExtraction

QUEUE_BY_REASON = MappingProxyType(
    {
        ComplaintReason.LATE_DELIVERY: Queue.LOGISTICS,
        ComplaintReason.NOT_RECEIVED: Queue.LOGISTICS,
        ComplaintReason.WRONG_OR_DEFECTIVE: Queue.PRODUCT_QUALITY,
        ComplaintReason.BILLING: Queue.FINANCE,
        ComplaintReason.OTHER: Queue.GENERAL,
    }
)


def route(reason: ComplaintReason) -> Queue:
    return QUEUE_BY_REASON[reason]


def build_result(extraction: TriageExtraction) -> TriageResult:
    return TriageResult(
        reason=extraction.reason,
        urgency=extraction.urgency,
        desired_outcome=extraction.desired_outcome,
        product=extraction.product,
        summary=extraction.summary,
        queue=route(extraction.reason),
    )
