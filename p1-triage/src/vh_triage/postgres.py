"""Postgres implementations. Every value goes through query parameters; the only SQL
fragments assembled in Python are constants defined in this file."""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import psycopg
from vh_core.contracts import Case, CaseStatus, Queue
from vh_core.db import apply_migrations, connect

from vh_triage.repository import (
    DEFAULT_CASE_LIMIT,
    Complaint,
    NewCase,
    RepositoryError,
    case_values,
)

logger = logging.getLogger(__name__)

Connect = Callable[[], AbstractContextManager[Any]]

STORAGE_ERROR_MESSAGE = "The case database is unavailable. Try again shortly."
MAX_REVIEW_SCORE = 2

INSERT_CASE = """
INSERT INTO cases (review_id, order_id, customer_text, reason, urgency, desired_outcome,
                   product, summary, queue, triage_system, raw_output)
VALUES (%(review_id)s, %(order_id)s, %(customer_text)s, %(reason)s, %(urgency)s,
        %(desired_outcome)s, %(product)s, %(summary)s, %(queue)s, %(triage_system)s,
        %(raw_output)s)
ON CONFLICT (review_id, order_id) DO NOTHING
RETURNING case_id
"""

SELECT_CASES = """
SELECT case_id, review_id, order_id, customer_text, reason, urgency, desired_outcome,
       product, summary, queue, status, created_at
FROM cases
"""
CASES_ORDER_LIMIT = " ORDER BY created_at DESC, case_id DESC LIMIT %(limit)s"

_COMPLAINTS_BASE = f"""
SELECT r.review_id, r.order_id, r.review_comment_message AS text, r.review_score AS score
FROM order_reviews r
WHERE r.review_score <= {MAX_REVIEW_SCORE}
  AND btrim(coalesce(r.review_comment_message, '')) <> ''
"""
NOT_YET_TRIAGED = """
  AND NOT EXISTS (
      SELECT 1 FROM cases c WHERE c.review_id = r.review_id AND c.order_id = r.order_id)
"""
COMPLAINTS_ORDER = " ORDER BY r.review_creation_date, r.review_id, r.order_id"


def migrations_dir() -> Path:
    """``p1-triage/migrations``. Needs an editable/source install (the Docker image has one)."""
    return Path(__file__).resolve().parents[2] / "migrations"


def apply_project_migrations() -> list[str]:
    """Apply core migrations, then this project's. Idempotent."""
    with connect() as connection:
        return apply_migrations(connection, extra_dirs=[migrations_dir()])


def _failure(action: str, exc: psycopg.Error) -> RepositoryError:
    logger.error("postgres failure action=%s error=%s", action, exc)
    return RepositoryError(STORAGE_ERROR_MESSAGE)


class PostgresCaseRepository:
    def __init__(self, connect: Connect):
        self._connect = connect

    def add(self, new_case: NewCase) -> bool:
        try:
            with self._connect() as connection:
                row = connection.execute(INSERT_CASE, case_values(new_case)).fetchone()
        except psycopg.Error as exc:
            raise _failure("add_case", exc) from exc
        return row is not None

    def list_cases(
        self,
        queue: Queue | None = None,
        status: CaseStatus | None = None,
        limit: int = DEFAULT_CASE_LIMIT,
    ) -> list[Case]:
        conditions, params = [], {"limit": limit}
        if queue is not None:
            conditions.append("queue = %(queue)s")
            params["queue"] = queue.value
        if status is not None:
            conditions.append("status = %(status)s")
            params["status"] = status.value
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    SELECT_CASES + where + CASES_ORDER_LIMIT, params
                ).fetchall()
        except psycopg.Error as exc:
            raise _failure("list_cases", exc) from exc
        return [Case.model_validate(row) for row in rows]


class PostgresComplaintSource:
    def __init__(self, connect: Connect):
        self._connect = connect

    def fetch_untriaged(self, limit: int) -> list[Complaint]:
        sql = _COMPLAINTS_BASE + NOT_YET_TRIAGED + COMPLAINTS_ORDER + " LIMIT %(limit)s"
        return self._fetch("fetch_untriaged", sql, {"limit": limit})

    def fetch_pool(self) -> list[Complaint]:
        return self._fetch("fetch_pool", _COMPLAINTS_BASE + COMPLAINTS_ORDER, None)

    def _fetch(self, action: str, sql: str, params: dict | None) -> list[Complaint]:
        try:
            with self._connect() as connection:
                rows = connection.execute(sql, params).fetchall()
        except psycopg.Error as exc:
            raise _failure(action, exc) from exc
        return [Complaint(r["review_id"], r["order_id"], r["text"], r["score"]) for r in rows]
