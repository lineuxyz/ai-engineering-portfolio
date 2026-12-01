import os

import pytest
from pydantic import ValidationError

from vh_core.contracts import (
    AskRequest,
    ComplaintReason,
    DesiredOutcome,
    Queue,
    TriageResult,
    Urgency,
)
from vh_core.olist import TABLES, _batches, _read_rows, fixtures_dir, load_olist

DATABASE_URL = os.environ.get("VH_TEST_DATABASE_URL")


def test_fixtures_contain_every_file_with_the_expected_columns():
    for file_name, _, columns in TABLES:
        rows = list(_read_rows(fixtures_dir() / file_name, columns))

        assert rows, f"{file_name} is empty"
        assert all(len(row) == len(columns) for row in rows)


def test_read_rows_turns_empty_strings_into_none():
    _, _, columns = next(t for t in TABLES if t[1] == "orders")
    rows = list(_read_rows(fixtures_dir() / "olist_orders_dataset.csv", columns))
    undelivered = next(row for row in rows if row[2] == "shipped")

    assert undelivered[columns.index("order_delivered_customer_date")] is None


def test_read_rows_reports_missing_columns(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("order_id\nx\n", encoding="utf-8")

    with pytest.raises(ValueError, match="missing columns: customer_id"):
        list(_read_rows(path, ("order_id", "customer_id")))


def test_batches_splits_without_losing_the_tail():
    assert list(_batches(iter([(1,), (2,), (3,)]), size=2)) == [[(1,), (2,)], [(3,)]]


def test_load_olist_names_the_missing_files(tmp_path):
    with pytest.raises(FileNotFoundError, match="olist_customers_dataset.csv"):
        load_olist(connection=None, data_dir=tmp_path)


def test_triage_result_is_immutable_and_rejects_unknown_fields():
    result = TriageResult(
        reason=ComplaintReason.LATE_DELIVERY,
        urgency=Urgency.MEDIUM,
        desired_outcome=DesiredOutcome.REFUND,
        summary="Entrega atrasou 14 dias; pede o frete de volta.",
        queue=Queue.LOGISTICS,
    )

    with pytest.raises(ValidationError):
        result.urgency = Urgency.HIGH
    with pytest.raises(ValidationError):
        TriageResult(**result.model_dump(), unexpected="x")


def test_ask_request_rejects_too_short_questions():
    with pytest.raises(ValidationError):
        AskRequest(question="a")


@pytest.mark.integration
@pytest.mark.skipif(not DATABASE_URL, reason="set VH_TEST_DATABASE_URL to run")
def test_migrations_and_fixture_load_are_idempotent():
    from vh_core.db import apply_migrations, connect

    with connect(DATABASE_URL) as connection:
        apply_migrations(connection)
        second_pass = apply_migrations(connection)
        first = load_olist(connection, fixtures_dir())
        load_olist(connection, fixtures_dir())
        orders = connection.execute("SELECT count(*) AS n FROM orders").fetchone()["n"]

    assert second_pass == []
    assert orders >= first["orders"] == 12
