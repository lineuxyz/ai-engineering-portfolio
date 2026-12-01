"""Per-case lock (closes the re-run race) and preliminary eval reporting."""

import os
from decimal import Decimal

import pytest
from vh_core.contracts import ActionType, ComplaintReason

from tests.conftest import ORDER_ID, THRESHOLD, make_case, make_order, make_policy
from tests.test_agent import investigate, propose
from tests.test_api import HEADERS, make_client
from tests.test_service import LATE_ORDER, build, refunds_written
from vh_agent.baseline import RuleBasedResolver
from vh_agent.eval_harness import NOT_RUN, PRELIMINARY_BANNER, render_readme_block
from vh_agent.gateway import InMemoryToolGateway
from vh_agent.memory_repos import InMemoryCaseLock
from vh_agent.repositories import CaseAlreadyHandledError, CaseBusyError

SUMMARY = {
    "correct_resolution_rate": 0.86,
    "policy_violations": 10,
    "unsafe_actions": 0,
    "correct_escalation_rate": 0.86,
    "correct_approval_rate": 0.98,
    "cost_per_case_usd": 0.0,
    "steps_per_case": 0.0,
    "latency_p50_ms": 0.03,
    "latency_p95_ms": 0.04,
}


def test_lock_refuses_a_second_holder_of_the_same_case_and_frees_it_afterwards():
    locks = InMemoryCaseLock()

    with locks.hold(1):
        with pytest.raises(CaseBusyError):
            with locks.hold(1):
                pass
        with locks.hold(2):  # another case is independent
            pass
    with locks.hold(1):  # released on exit
        pass


def test_lock_is_released_when_the_body_raises():
    locks = InMemoryCaseLock()

    with pytest.raises(RuntimeError):
        with locks.hold(1):
            raise RuntimeError("boom")

    with locks.hold(1):
        pass


def test_a_case_being_processed_cannot_be_run_concurrently_and_nothing_is_written():
    service, gateway = build([investigate(), propose()], LATE_ORDER)

    with service._locks.hold(1), pytest.raises(CaseBusyError):
        service.run_case(1)

    assert refunds_written(gateway) == []


def test_busy_is_a_kind_of_already_handled_so_the_api_answers_409():
    service, _ = build([investigate(), propose()], LATE_ORDER)
    client, _ = make_client([investigate(), propose()])
    assert issubclass(CaseBusyError, CaseAlreadyHandledError)
    assert service is not None

    first = client.post("/cases/1/run", headers=HEADERS)
    second = client.post("/cases/1/run", headers=HEADERS)

    assert (first.status_code, second.status_code) == (200, 409)


def test_the_lock_is_free_again_after_a_run_so_a_later_call_reaches_the_settled_check():
    service, _ = build([investigate(), propose()], LATE_ORDER)
    service.run_case(1)

    with pytest.raises(CaseAlreadyHandledError) as raised:
        service.run_case(1)

    assert not isinstance(raised.value, CaseBusyError)


def resolve_with_rules(case, order, prior="0"):
    gateway = InMemoryToolGateway(
        orders={ORDER_ID: order},
        prior_refunds={ORDER_ID: Decimal(prior)},
        policy_answer=make_policy(),
    )
    return RuleBasedResolver(gateway, THRESHOLD).resolve(case)


def test_rules_refund_a_withdrawal_inside_the_window_even_when_triage_said_other():
    case = make_case(ComplaintReason.OTHER, text="Me arrependi da compra, quero devolver.")

    resolution = resolve_with_rules(case, make_order(delivered_days_ago=2))

    assert resolution.action.action is ActionType.REFUND
    assert resolution.action.amount == Decimal("100.00")  # 80.00 item + 20.00 freight


def test_rules_still_escalate_a_withdrawal_outside_the_seven_day_window():
    case = make_case(ComplaintReason.OTHER, text="Me arrependi da compra.")

    resolution = resolve_with_rules(case, make_order(delivered_days_ago=20))

    assert resolution.action.action is ActionType.ESCALATE


def test_rules_still_escalate_an_unclear_complaint():
    case = make_case(ComplaintReason.OTHER, text="Não gostei.")

    resolution = resolve_with_rules(case, make_order())

    assert resolution.action.action is ActionType.ESCALATE


def test_rules_refund_only_what_is_left_of_a_duplicate_charge_after_a_prior_refund():
    case = make_case(ComplaintReason.BILLING, text="Cobrança em duplicidade.")
    order = make_order(price="60.00", freight="10.00", total_paid="140.00")

    resolution = resolve_with_rules(case, order, prior="100.00")

    assert resolution.action.action is ActionType.REFUND
    assert resolution.action.amount == Decimal("40.00")


@pytest.mark.integration
@pytest.mark.skipif(not os.environ.get("VH_TEST_DATABASE_URL"), reason="needs Postgres")
def test_postgres_lock_excludes_a_second_holder_across_connections_and_releases():
    from vh_agent.postgres_repos import PostgresCaseLock

    url = os.environ["VH_TEST_DATABASE_URL"]
    first, second = PostgresCaseLock(url), PostgresCaseLock(url)
    case_id = 987_654

    with first.hold(case_id):
        with pytest.raises(CaseBusyError):
            with second.hold(case_id):
                pass
        with second.hold(case_id + 1):
            pass
    with second.hold(case_id):
        pass


def test_preliminary_block_shows_measured_rows_under_the_banner():
    block = render_readme_block({"rules": SUMMARY}, reportable=False, preliminary=True)

    assert block.startswith(f"**{PRELIMINARY_BANNER}**")
    assert "86.0%" in block
    assert block.count(NOT_RUN) == 8  # the agent row was never run


def test_without_the_preliminary_flag_an_unreviewed_set_still_shows_nothing():
    block = render_readme_block({"rules": SUMMARY}, reportable=False)

    assert "86.0%" not in block and PRELIMINARY_BANNER not in block
