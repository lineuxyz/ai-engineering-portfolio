import pytest
from pydantic import ValidationError
from vh_core.contracts import ComplaintReason, DesiredOutcome, Queue, Urgency

from vh_triage.routing import QUEUE_BY_REASON, build_result, route
from vh_triage.schema import TriageExtraction


def make_extraction(**overrides) -> TriageExtraction:
    fields = {
        "reason": ComplaintReason.LATE_DELIVERY,
        "urgency": Urgency.MEDIUM,
        "desired_outcome": DesiredOutcome.REFUND,
        "product": "capa de celular",
        "summary": "Pedido chegou com 10 dias de atraso; quer reembolso do frete.",
    }
    return TriageExtraction(**{**fields, **overrides})


@pytest.mark.parametrize(
    ("reason", "expected_queue"),
    [
        (ComplaintReason.LATE_DELIVERY, Queue.LOGISTICS),
        (ComplaintReason.NOT_RECEIVED, Queue.LOGISTICS),
        (ComplaintReason.WRONG_OR_DEFECTIVE, Queue.PRODUCT_QUALITY),
        (ComplaintReason.BILLING, Queue.FINANCE),
        (ComplaintReason.OTHER, Queue.GENERAL),
    ],
)
def test_route_maps_each_reason_to_its_queue(reason, expected_queue):
    assert route(reason) == expected_queue


def test_every_reason_has_a_queue_so_nothing_is_unroutable():
    assert set(QUEUE_BY_REASON) == set(ComplaintReason)


def test_build_result_copies_extraction_and_adds_the_routed_queue():
    extraction = make_extraction(reason=ComplaintReason.BILLING)

    result = build_result(extraction)

    assert result.queue == Queue.FINANCE
    assert result.reason == ComplaintReason.BILLING
    assert result.product == "capa de celular"
    assert result.summary == extraction.summary


def test_extraction_collapses_multiline_summary_into_one_line():
    extraction = make_extraction(summary="  Linha um\n\nlinha   dois  ")

    assert extraction.summary == "Linha um linha dois"


def test_extraction_truncates_overlong_summary_instead_of_failing():
    extraction = make_extraction(summary="a" * 1000)

    assert len(extraction.summary) <= 200


def test_extraction_rejects_blank_summary():
    with pytest.raises(ValidationError):
        make_extraction(summary="   ")


def test_extraction_turns_blank_product_into_none():
    assert make_extraction(product="  ").product is None


def test_extraction_rejects_unknown_reason():
    with pytest.raises(ValidationError):
        make_extraction(reason="shipping_delay")


def test_extraction_forbids_extra_fields_such_as_a_model_chosen_queue():
    with pytest.raises(ValidationError):
        make_extraction(queue="finance")
