"""Postgres repositories. Integration: skipped unless VH_TEST_DATABASE_URL points at a database.

The unit tests below the integration one run everywhere: they use a recording fake
connection to prove every statement is parameterised.
"""

import os
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import pytest
from vh_core.contracts import ActionType, ProposedAction
from vh_core.db import apply_migrations, connect
from vh_core.olist import fixtures_dir, load_olist

from tests.conftest import NOW
from vh_agent import postgres_repos
from vh_agent.models import ApprovalStatus, Resolution, RunOutcome
from vh_agent.postgres_repos import (
    MIGRATIONS_DIR,
    PostgresApprovalRepository,
    PostgresCaseSource,
    PostgresRunRepository,
)
from vh_agent.repositories import (
    ApprovalAlreadyDecidedError,
    ApprovalNotFoundError,
    CaseNotFoundError,
)

DATABASE_URL = os.environ.get("VH_TEST_DATABASE_URL")


def resolution(case_id: int) -> Resolution:
    return Resolution(
        case_id=case_id,
        system="agent",
        steps=2,
        cost_usd=0.012,
        latency_ms=12.5,
        violations=("not_late",),
        action=ProposedAction(action=ActionType.REFUND, amount=Decimal("10.00"), justification="j"),
    )


@pytest.mark.integration
@pytest.mark.skipif(not DATABASE_URL, reason="set VH_TEST_DATABASE_URL to run")
def test_runs_and_approvals_round_trip_against_postgres():
    with connect(DATABASE_URL) as connection:
        apply_migrations(connection, extra_dirs=[MIGRATIONS_DIR])
        load_olist(connection, fixtures_dir())
        order_id = connection.execute("SELECT order_id FROM orders LIMIT 1").fetchone()["order_id"]
        case_id = connection.execute(
            "INSERT INTO cases (review_id, order_id, customer_text, queue, triage_system) "
            "VALUES (%s, %s, %s, 'general', 'test') "
            "ON CONFLICT (review_id, order_id) DO UPDATE SET queue = 'general' RETURNING case_id",
            ("p4-it", order_id, "texto"),
        ).fetchone()["case_id"]
    runs, approvals = PostgresRunRepository(DATABASE_URL), PostgresApprovalRepository(DATABASE_URL)

    run = runs.add(resolution(case_id), RunOutcome.AWAITING_APPROVAL, None)
    approval = approvals.create(run.run_id, case_id, resolution(case_id).action)
    decided = approvals.decide(approval.approval_id, ApprovalStatus.APPROVED, "ana")
    updated = runs.update_outcome(run.run_id, RunOutcome.RESOLVED, None)

    assert PostgresCaseSource(DATABASE_URL).get_case(case_id).order_id == order_id
    assert decided.status is ApprovalStatus.APPROVED and decided.decided_by == "ana"
    assert updated.outcome is RunOutcome.RESOLVED and runs.get(run.run_id).violations == (
        "not_late",
    )
    assert approval.approval_id not in [a.approval_id for a in approvals.list_pending()]
    with pytest.raises(ApprovalAlreadyDecidedError):
        approvals.decide(approval.approval_id, ApprovalStatus.REJECTED, "bia")
    with pytest.raises(ApprovalNotFoundError):
        approvals.decide(-1, ApprovalStatus.APPROVED, "ana")


class FakeResult:
    def __init__(self, row=None, rows=()):
        self._row, self._rows = row, list(rows)

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows


class FakeConnection:
    """Records (sql, params); answers each statement from a queue of canned results."""

    def __init__(self, results):
        self.results, self.statements = list(results), []

    def execute(self, sql, params=()):
        self.statements.append((sql, params))
        return self.results.pop(0) if self.results else FakeResult()


@pytest.fixture
def fake_db(monkeypatch):
    holder = {}

    @contextmanager
    def fake_connect(_url):
        yield holder["connection"]

    monkeypatch.setattr(postgres_repos, "connect", fake_connect)

    def install(results):
        holder["connection"] = FakeConnection(results)
        return holder["connection"]

    return install


RUN_ROW = {
    "run_id": 1,
    "case_id": 1,
    "system": "agent",
    "steps": 2,
    "cost_usd": 0.01,
    "latency_ms": 1.0,
    "outcome": "resolved",
    "failure_reason": None,
    "action": "refund",
    "amount": Decimal("10.00"),
    "violations": None,
    "trace": [{"kind": "llm", "name": "m", "detail": {}}],
    "created_at": NOW,
}
APPROVAL_ROW = {
    "approval_id": 1,
    "run_id": 1,
    "case_id": 1,
    "status": "pending",
    "decided_by": None,
    "decided_at": None,
    "created_at": NOW,
    "proposal": {
        "action": "refund",
        "amount": "10.00",
        "justification": "j",
        "citations": [],
        "customer_reply": None,
    },
}


def assert_parameterised(connection, hostile: str) -> None:
    for sql, params in connection.statements:
        assert hostile not in sql
        assert "%s" in sql or not params


def test_run_repository_binds_every_value_and_maps_rows(fake_db):
    connection = fake_db(
        [
            FakeResult(RUN_ROW),
            FakeResult(RUN_ROW),
            FakeResult(RUN_ROW),
            FakeResult(rows=[RUN_ROW]),
            FakeResult(None),
        ]
    )
    repo = PostgresRunRepository("postgresql://unused")
    hostile = Resolution(
        case_id=1,
        system="x'; DROP TABLE agent_runs;--",
        action=ProposedAction(action=ActionType.ESCALATE, justification="j"),
    )

    added = repo.add(hostile, RunOutcome.ESCALATED, "x'; DROP TABLE agent_runs;--")
    repo.update_outcome(1, RunOutcome.FAILED, "max_steps")
    got, listed, missing = repo.get(1), repo.list_recent(5), repo.get(2)

    assert added.violations == () and added.trace[0].kind == "llm"
    assert got.run_id == 1 and listed[0].run_id == 1 and missing is None
    assert_parameterised(connection, "DROP TABLE")


def test_update_outcome_of_unknown_run_raises(fake_db):
    fake_db([FakeResult(None)])

    with pytest.raises(LookupError):
        PostgresRunRepository("postgresql://unused").update_outcome(9, RunOutcome.FAILED, None)


def test_approval_repository_create_get_list_and_decide(fake_db):
    connection = fake_db(
        [
            FakeResult(APPROVAL_ROW),
            FakeResult(APPROVAL_ROW),
            FakeResult(rows=[APPROVAL_ROW]),
            FakeResult(None),
            FakeResult(APPROVAL_ROW),
        ]
    )
    repo = PostgresApprovalRepository("postgresql://unused")
    proposal = ProposedAction(action=ActionType.REFUND, amount=Decimal("10.00"), justification="j")

    created = repo.create(1, 1, proposal)
    fetched, pending, absent = repo.get(1), repo.list_pending(), repo.get(2)
    decided = repo.decide(1, ApprovalStatus.APPROVED, "ana'; --")

    assert created.proposal.amount == Decimal("10.00") and fetched.approval_id == 1
    assert len(pending) == 1 and absent is None and decided.approval_id == 1
    assert_parameterised(connection, "ana'")


def test_decide_distinguishes_missing_from_already_decided(fake_db):
    fake_db([FakeResult(None), FakeResult(None)])  # update hit nothing, row does not exist
    repo = PostgresApprovalRepository("postgresql://unused")
    with pytest.raises(ApprovalNotFoundError):
        repo.decide(1, ApprovalStatus.APPROVED, "ana")

    fake_db([FakeResult(None), FakeResult({"?column?": 1})])  # update hit nothing, row exists
    with pytest.raises(ApprovalAlreadyDecidedError):
        repo.decide(1, ApprovalStatus.APPROVED, "ana")


def test_case_source_maps_a_row_and_raises_when_absent(fake_db):
    row = {
        "case_id": 1,
        "review_id": "r",
        "order_id": "a" * 32,
        "customer_text": "t",
        "reason": "late_delivery",
        "urgency": "low",
        "desired_outcome": "refund",
        "product": None,
        "summary": None,
        "queue": "general",
        "status": "open",
        "created_at": NOW,
    }
    fake_db([FakeResult(row)])
    assert PostgresCaseSource("postgresql://unused").get_case(1).order_id == "a" * 32

    fake_db([FakeResult(None)])
    with pytest.raises(CaseNotFoundError):
        PostgresCaseSource("postgresql://unused").get_case(2)


def test_migration_file_exists_and_declares_both_tables():
    sql = Path(MIGRATIONS_DIR / "p4_001_agent.sql").read_text(encoding="utf-8")

    assert "CREATE TABLE IF NOT EXISTS agent_runs" in sql
    assert "CREATE TABLE IF NOT EXISTS approvals" in sql
    assert "'pending', 'approved', 'rejected'" in sql
