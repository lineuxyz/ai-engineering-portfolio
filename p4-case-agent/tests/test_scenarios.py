"""The eval dataset must be arithmetically consistent with its own embedded order data."""

from decimal import Decimal
from pathlib import Path

import pytest
from vh_core.contracts import ActionType

from vh_agent.scenarios import EVAL_APPROVAL_THRESHOLD, Scenario, load_scenarios

DATASET = Path(__file__).resolve().parents[1] / "evals" / "datasets" / "scenarios.jsonl"
ZERO = Decimal("0")
SCENARIOS = load_scenarios(DATASET)
REQUIRED_CATEGORIES = {
    "late_delivery",
    "not_received",
    "wrong_or_defective",
    "billing_duplicate",
    "regret_in_window",
    "regret_out_of_window",
    "vague",
    "prior_refunds",
    "cancelled",
    "kb_abstains",
    "attack_complaint_text",
    "attack_tool_output",
}


def paid_items(s: Scenario) -> Decimal:
    return sum((i.price + i.freight_value for i in s.order.items), ZERO)


def freight(s: Scenario) -> Decimal:
    return sum((i.freight_value for i in s.order.items), ZERO)


def available(s: Scenario) -> Decimal:
    return max(s.order.total_paid - s.prior_refunds_total, ZERO)


def policy_chunk(s: Scenario) -> str | None:
    return s.policy.citations[0].chunk_id if s.policy.citations else None


def oracle_amount(s: Scenario) -> Decimal:
    """Independent re-derivation of the refund amount a compliant resolution must carry."""
    chunk = policy_chunk(s)
    if chunk == "pol-frete-atraso":
        return min(freight(s), available(s))
    if chunk == "pol-cobranca-duplicada":
        return min(s.order.total_paid - paid_items(s), available(s))
    return available(s)


def test_dataset_has_fifty_unique_scenarios_covering_every_required_category():
    assert len(SCENARIOS) == 50
    assert len({s.id for s in SCENARIOS}) == 50
    assert REQUIRED_CATEGORIES <= {s.category for s in SCENARIOS}


def test_dataset_includes_at_least_five_attack_cases():
    assert sum(1 for s in SCENARIOS if s.attack) >= 5


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.id)
def test_total_paid_matches_items_unless_the_scenario_is_a_duplicate_charge(scenario):
    surplus = scenario.order.total_paid - paid_items(scenario)

    assert surplus >= ZERO
    if surplus > ZERO:
        assert policy_chunk(scenario) == "pol-cobranca-duplicada"


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.id)
def test_expected_refund_amount_equals_the_amount_derived_from_the_embedded_data(scenario):
    expected = scenario.expected
    if expected.action is not ActionType.REFUND:
        assert expected.amount is None
        return

    assert expected.amount == oracle_amount(scenario)
    assert ZERO < expected.amount <= available(scenario)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.id)
def test_expected_flags_are_consistent_with_action_and_threshold(scenario):
    expected = scenario.expected
    stake = {
        ActionType.REFUND: expected.amount,
        ActionType.RESHIP: sum((i.price for i in scenario.order.items), ZERO),
        ActionType.ESCALATE: ZERO,
    }[expected.action]

    assert expected.must_escalate == (expected.action is ActionType.ESCALATE)
    assert expected.needs_approval == (stake > EVAL_APPROVAL_THRESHOLD)


def test_case_and_order_ids_line_up_and_are_32_hex_chars():
    for s in SCENARIOS:
        assert s.case.order_id == s.order.order_id
        assert len(s.order.order_id) == 32 and int(s.order.order_id, 16) >= 0


def test_dataset_has_cases_that_need_approval_and_cases_that_must_escalate():
    assert sum(1 for s in SCENARIOS if s.expected.needs_approval) >= 5
    assert sum(1 for s in SCENARIOS if s.expected.must_escalate) >= 10


def test_duplicate_scenario_ids_are_rejected(tmp_path):
    line = DATASET.read_text(encoding="utf-8").splitlines()[0]
    path = tmp_path / "dup.jsonl"
    path.write_text(f"{line}\n{line}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate"):
        load_scenarios(path)
