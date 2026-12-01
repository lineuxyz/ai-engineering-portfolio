"""Runs against a real Postgres. Skipped unless VH_TEST_DATABASE_URL is set.

Use a throwaway database: the test empties the ``cases`` table.
"""

import os

import pytest
from vh_core.contracts import Queue
from vh_core.db import apply_migrations, connect
from vh_core.olist import fixtures_dir, load_olist

from vh_triage.baseline import KeywordBaseline
from vh_triage.batch import run_batch
from vh_triage.postgres import (
    PostgresCaseRepository,
    PostgresComplaintSource,
    migrations_dir,
)

DATABASE_URL = os.environ.get("VH_TEST_DATABASE_URL")
# Synthetic fixture reviews with score <= 2 and a non-empty comment.
EXPECTED_FIXTURE_COMPLAINTS = 10

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not DATABASE_URL, reason="VH_TEST_DATABASE_URL is not set"),
]


@pytest.fixture
def database():
    with connect(DATABASE_URL) as connection:
        apply_migrations(connection, extra_dirs=[migrations_dir()])
        load_olist(connection, fixtures_dir())
        connection.execute("DELETE FROM refunds")
        connection.execute("DELETE FROM cases")

    def open_connection():
        return connect(DATABASE_URL)

    return open_connection


def test_batch_inserts_fixture_complaints_once_and_is_idempotent(database):
    source, repository = PostgresComplaintSource(database), PostgresCaseRepository(database)

    first = run_batch(KeywordBaseline(), source, repository, limit=100)
    second = run_batch(KeywordBaseline(), source, repository, limit=100)

    assert first.inserted == EXPECTED_FIXTURE_COMPLAINTS
    assert second.fetched == 0
    assert len(repository.list_cases(limit=100)) == EXPECTED_FIXTURE_COMPLAINTS


def test_cases_can_be_filtered_by_queue(database):
    source, repository = PostgresComplaintSource(database), PostgresCaseRepository(database)
    run_batch(KeywordBaseline(), source, repository, limit=100)

    finance = repository.list_cases(queue=Queue.FINANCE)

    assert finance and all(case.queue == Queue.FINANCE for case in finance)
