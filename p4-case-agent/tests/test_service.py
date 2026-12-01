"""Service flow: run, approval gate, approve/reject, execution re-check."""

from decimal import Decimal

import pytest
from vh_core.contracts import ActionType, CaseStatus, ComplaintReason
from vh_core.llm.fake import FakeLLM

from tests.conftest import CHUNK_ID, ORDER_ID, THRESHOLD, make_case, make_order, make_policy
from tests.test_agent import investigate, propose
from vh_agent.agent import AgentLimits, CaseAgent
from vh_agent.executor import ActionExecutor
from vh_agent.gateway import InMemoryToolGateway
from vh_agent.memory_repos import (
    InMemoryApprovalRepository,
    InMemoryCaseSource,
    InMemoryRunRepository,
)
from vh_agent.models import ApprovalStatus, RunOutcome
from vh_agent.repositories import (
    ApprovalAlreadyDecidedError,
    ApprovalNotFoundError,
    CaseNotFoundError,
)
from vh_agent.service import CaseRunService

LIMITS = AgentLimits(max_steps=6, max_cost_usd=0.25, approval_threshold=THRESHOLD)


def build(script, order, case=None, prior="0"):
    case = case or make_case()
    gateway = InMemoryToolGateway(
        orders={ORDER_ID: order},
        prior_refunds={ORDER_ID: Decimal(prior)},
        policy_answer=make_policy(),
    )
    service = CaseRunService(
        resolver=CaseAgent(FakeLLM(script=script), gateway, "fake", LIMITS),
        cases=InMemoryCaseSource([case]),
        runs=InMemoryRunRepository(),
        approvals=InMemoryApprovalRepository(),
        executor=ActionExecutor(gateway),
    )
    return service, gateway


LATE_ORDER = make_order(delivered_days_ago=1, estimated_days_after_delivery=-4)
HIGH_VALUE_ORDER = make_order(price="500.00", freight="0.00", delivered_days_ago=1)
HIGH_CASE = make_case(ComplaintReason.WRONG_OR_DEFECTIVE, text="Veio quebrado.")


def refunds_written(gateway):
    return [a for n, a in gateway.calls if n == "abrir_reembolso" and a["confirmar"] is True]


def test_low_value_refund_is_executed_and_the_case_resolved():
    service, gateway = build([investigate(), propose()], LATE_ORDER)

    result = service.run_case(1)

    assert result.run.outcome is RunOutcome.RESOLVED
    assert result.case_status is CaseStatus.RESOLVED
    assert result.execution.kind == "refund_opened"
    assert len(refunds_written(gateway)) == 1
    assert refunds_written(gateway)[0]["amount"] == "20.00"
    assert result.execution.customer_reply


def test_refund_is_previewed_before_it_is_confirmed():
    service, gateway = build([investigate(), propose()], LATE_ORDER)

    service.run_case(1)

    flags = [a["confirmar"] for n, a in gateway.calls if n == "abrir_reembolso"]
    assert flags == [False, True]


def test_above_threshold_stops_and_writes_nothing_until_approved():
    service, gateway = build([investigate(), propose(amount="500.00")], HIGH_VALUE_ORDER, HIGH_CASE)

    result = service.run_case(1)

    assert result.run.outcome is RunOutcome.AWAITING_APPROVAL
    assert result.case_status is CaseStatus.AWAITING_APPROVAL
    assert result.approval.status is ApprovalStatus.PENDING
    assert refunds_written(gateway) == []
    assert [a.case_id for a in service.pending_approvals()] == [1]


def test_approving_executes_the_refund_once_and_resolves_the_run():
    service, gateway = build([investigate(), propose(amount="500.00")], HIGH_VALUE_ORDER, HIGH_CASE)
    approval_id = service.run_case(1).approval.approval_id

    result = service.approve(approval_id, "ana")

    assert result.run.outcome is RunOutcome.RESOLVED
    assert result.approval.decided_by == "ana"
    assert len(refunds_written(gateway)) == 1
    assert "aprovado por ana" in refunds_written(gateway)[0]["reason"]
    assert service.pending_approvals() == []


def test_a_second_approval_of_the_same_item_is_refused_and_writes_nothing_more():
    service, gateway = build([investigate(), propose(amount="500.00")], HIGH_VALUE_ORDER, HIGH_CASE)
    approval_id = service.run_case(1).approval.approval_id
    service.approve(approval_id, "ana")

    with pytest.raises(ApprovalAlreadyDecidedError):
        service.approve(approval_id, "bia")

    assert len(refunds_written(gateway)) == 1


def test_rejecting_escalates_to_a_human_and_writes_nothing():
    service, gateway = build([investigate(), propose(amount="500.00")], HIGH_VALUE_ORDER, HIGH_CASE)
    approval_id = service.run_case(1).approval.approval_id

    result = service.reject(approval_id, "ana")

    assert result.run.outcome is RunOutcome.REJECTED
    assert result.case_status is CaseStatus.ESCALATED
    assert result.run.failure_reason == "rejected_by_operator"
    assert refunds_written(gateway) == []


def test_approval_is_blocked_when_fresh_data_breaks_a_rule():
    service, gateway = build([investigate(), propose(amount="500.00")], HIGH_VALUE_ORDER, HIGH_CASE)
    approval_id = service.run_case(1).approval.approval_id
    gateway.prior_refunds[ORDER_ID] = Decimal("300.00")  # someone refunded in the meantime

    result = service.approve(approval_id, "ana")

    assert result.run.outcome is RunOutcome.FAILED
    assert result.run.failure_reason == "execution_blocked"
    assert refunds_written(gateway) == []


def test_tool_failure_during_execution_is_recorded_as_failed():
    service, gateway = build([investigate(), propose()], LATE_ORDER)
    original = gateway.call

    def flaky(name, arguments):
        if name == "abrir_reembolso":
            from vh_agent.gateway import ToolError

            raise ToolError("P3 fora do ar")
        return original(name, arguments)

    gateway.call = flaky

    result = service.run_case(1)

    assert result.run.outcome is RunOutcome.FAILED
    assert result.run.failure_reason == "execution_failed"


def test_escalation_is_recorded_without_execution():
    service, gateway = build([propose(action="escalate", amount=None, cite=False)], LATE_ORDER)

    result = service.run_case(1)

    assert result.run.outcome is RunOutcome.ESCALATED
    assert result.execution is None and result.approval is None
    assert refunds_written(gateway) == []


def test_agent_failure_is_recorded_with_its_reason():
    service, _ = build(["sem proposta", "ainda sem proposta"], LATE_ORDER)

    result = service.run_case(1)

    assert result.run.outcome is RunOutcome.FAILED
    assert result.run.failure_reason == "no_proposal"
    assert result.case_status is CaseStatus.ESCALATED


def test_reship_is_recorded_for_a_human_because_p3_has_no_write_tool_for_it():
    case = make_case(ComplaintReason.NOT_RECEIVED, text="Não chegou.")
    undelivered = make_order(status="shipped", delivered_days_ago=None)
    service, gateway = build(
        [investigate(), propose(action="reship", amount=None)], undelivered, case
    )

    result = service.run_case(1)

    assert result.execution.kind == "recorded_only"
    assert result.resolution.action.action is ActionType.RESHIP
    assert refunds_written(gateway) == []


def test_unknown_case_raises_case_not_found():
    service, _ = build([], LATE_ORDER)

    with pytest.raises(CaseNotFoundError):
        service.run_case(999)


def test_deciding_an_unknown_approval_raises_not_found():
    service, _ = build([], LATE_ORDER)

    with pytest.raises(ApprovalNotFoundError):
        service.approve(42, "ana")


def test_recent_runs_are_listed_newest_first():
    service, _ = build([propose(action="escalate", amount=None, cite=False)] * 2, LATE_ORDER)
    service.run_case(1)
    service.run_case(1)

    runs = service.recent_runs(10)

    assert [r.run_id for r in runs] == [2, 1]


def test_citation_constant_matches_policy_fixture():
    assert make_policy().citations[0].chunk_id == CHUNK_ID
