"""Postgres repositories. All SQL is parameterised; every call is one short transaction."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb
from vh_core.contracts import Case, ProposedAction
from vh_core.db import apply_migrations, connect

from vh_agent.models import (
    SETTLED_OUTCOMES,
    Approval,
    ApprovalStatus,
    Resolution,
    RunOutcome,
    RunRecord,
    TraceEvent,
)
from vh_agent.repositories import (
    ApprovalAlreadyDecidedError,
    ApprovalNotFoundError,
    CaseBusyError,
    CaseNotFoundError,
)

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
# Arbitrary constant that keeps these advisory locks apart from any other user of them.
ADVISORY_LOCK_NAMESPACE = 40_417
ADVISORY_KEY_MODULO = 2**31

_RUN_COLUMNS = (
    "run_id, case_id, system, steps, cost_usd::float8 AS cost_usd, latency_ms, outcome, "
    "failure_reason, action, amount, violations, trace, created_at"
)
_APPROVAL_COLUMNS = (
    "approval_id, run_id, case_id, proposal, status, decided_by, decided_at, created_at"
)
_CASE_COLUMNS = (
    "case_id, review_id, order_id, customer_text, reason, urgency, desired_outcome, product, "
    "summary, queue, status, created_at"
)


def apply_p4_migrations(database_url: str) -> list[str]:
    with connect(database_url) as connection:
        return apply_migrations(connection, extra_dirs=[MIGRATIONS_DIR])


def _run_from_row(row: dict[str, Any]) -> RunRecord:
    return RunRecord.model_validate(
        {
            **row,
            "violations": tuple(row["violations"] or ()),
            "trace": tuple(TraceEvent.model_validate(e) for e in row["trace"]),
        }
    )


def _approval_from_row(row: dict[str, Any]) -> Approval:
    return Approval.model_validate(row)


class PostgresCaseSource:
    def __init__(self, database_url: str):
        self._url = database_url

    def get_case(self, case_id: int) -> Case:
        with connect(self._url) as connection:
            row = connection.execute(
                f"SELECT {_CASE_COLUMNS} FROM cases WHERE case_id = %s", (case_id,)
            ).fetchone()
        if row is None:
            raise CaseNotFoundError(f"Case {case_id} not found.")
        return Case.model_validate(row)


class PostgresCaseLock:
    """Session-level advisory lock on (namespace, case). Shared by every API instance.

    The connection stays open for the whole run; the lock goes away with it even if the
    process dies, so a crash cannot leave a case locked forever.
    """

    def __init__(self, database_url: str):
        self._url = database_url

    @contextmanager
    def hold(self, case_id: int) -> Iterator[None]:
        key = (ADVISORY_LOCK_NAMESPACE, case_id % ADVISORY_KEY_MODULO)
        with connect(self._url) as connection:
            row = connection.execute("SELECT pg_try_advisory_lock(%s, %s) AS locked", key)
            if not row.fetchone()["locked"]:
                raise CaseBusyError(f"Case {case_id} is being processed by another run.")
            try:
                yield
            finally:
                connection.execute("SELECT pg_advisory_unlock(%s, %s)", key)


class PostgresRunRepository:
    def __init__(self, database_url: str):
        self._url = database_url

    def add(
        self, resolution: Resolution, outcome: RunOutcome, failure_reason: str | None
    ) -> RunRecord:
        trace = [event.model_dump(mode="json") for event in resolution.trace]
        with connect(self._url) as connection:
            row = connection.execute(
                "INSERT INTO agent_runs (case_id, system, steps, cost_usd, latency_ms, outcome, "
                "failure_reason, action, amount, violations, trace) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                f"RETURNING {_RUN_COLUMNS}",
                (
                    resolution.case_id,
                    resolution.system,
                    resolution.steps,
                    resolution.cost_usd,
                    resolution.latency_ms,
                    outcome.value,
                    failure_reason,
                    resolution.action.action.value,
                    resolution.action.amount,
                    list(resolution.violations),
                    Jsonb(trace),
                ),
            ).fetchone()
        return _run_from_row(row)

    def update_outcome(
        self, run_id: int, outcome: RunOutcome, failure_reason: str | None
    ) -> RunRecord:
        with connect(self._url) as connection:
            row = connection.execute(
                "UPDATE agent_runs SET outcome = %s, failure_reason = %s WHERE run_id = %s "
                f"RETURNING {_RUN_COLUMNS}",
                (outcome.value, failure_reason, run_id),
            ).fetchone()
        if row is None:
            raise LookupError(f"Run {run_id} not found.")
        return _run_from_row(row)

    def get(self, run_id: int) -> RunRecord | None:
        with connect(self._url) as connection:
            row = connection.execute(
                f"SELECT {_RUN_COLUMNS} FROM agent_runs WHERE run_id = %s", (run_id,)
            ).fetchone()
        return _run_from_row(row) if row else None

    def list_recent(self, limit: int) -> list[RunRecord]:
        with connect(self._url) as connection:
            rows = connection.execute(
                f"SELECT {_RUN_COLUMNS} FROM agent_runs ORDER BY run_id DESC LIMIT %s", (limit,)
            ).fetchall()
        return [_run_from_row(row) for row in rows]

    def has_settled_run(self, case_id: int) -> bool:
        with connect(self._url) as connection:
            row = connection.execute(
                "SELECT 1 AS found FROM agent_runs "
                "WHERE case_id = %s AND outcome = ANY(%s) LIMIT 1",
                (case_id, sorted(outcome.value for outcome in SETTLED_OUTCOMES)),
            ).fetchone()
        return row is not None


class PostgresApprovalRepository:
    def __init__(self, database_url: str):
        self._url = database_url

    def create(self, run_id: int, case_id: int, proposal: ProposedAction) -> Approval:
        payload = json.loads(proposal.model_dump_json())
        with connect(self._url) as connection:
            row = connection.execute(
                "INSERT INTO approvals (run_id, case_id, proposal) VALUES (%s, %s, %s) "
                f"RETURNING {_APPROVAL_COLUMNS}",
                (run_id, case_id, Jsonb(payload)),
            ).fetchone()
        return _approval_from_row(row)

    def get(self, approval_id: int) -> Approval | None:
        with connect(self._url) as connection:
            row = connection.execute(
                f"SELECT {_APPROVAL_COLUMNS} FROM approvals WHERE approval_id = %s", (approval_id,)
            ).fetchone()
        return _approval_from_row(row) if row else None

    def list_pending(self) -> list[Approval]:
        with connect(self._url) as connection:
            rows = connection.execute(
                f"SELECT {_APPROVAL_COLUMNS} FROM approvals WHERE status = 'pending' "
                "ORDER BY approval_id"
            ).fetchall()
        return [_approval_from_row(row) for row in rows]

    def decide(self, approval_id: int, status: ApprovalStatus, decided_by: str) -> Approval:
        """Single conditional UPDATE: two operators cannot both decide the same approval."""
        with connect(self._url) as connection:
            row = connection.execute(
                "UPDATE approvals SET status = %s, decided_by = %s, decided_at = now() "
                f"WHERE approval_id = %s AND status = 'pending' RETURNING {_APPROVAL_COLUMNS}",
                (status.value, decided_by, approval_id),
            ).fetchone()
            if row is not None:
                return _approval_from_row(row)
            exists = connection.execute(
                "SELECT 1 FROM approvals WHERE approval_id = %s", (approval_id,)
            ).fetchone()
        if exists is None:
            raise ApprovalNotFoundError(f"Approval {approval_id} not found.")
        raise ApprovalAlreadyDecidedError(f"Approval {approval_id} was already decided.")
