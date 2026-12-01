from contextlib import contextmanager

import psycopg
import pytest
from vh_core.contracts import CaseStatus, ComplaintReason, Queue

from vh_triage.baseline import KeywordBaseline
from vh_triage.memory import InMemoryCaseRepository, InMemoryComplaintSource
from vh_triage.postgres import PostgresCaseRepository, PostgresComplaintSource
from vh_triage.repository import Complaint, NewCase, RepositoryError, human_review_summary
from vh_triage.schema import TriageOutcome


def complaint(review_id="r1", order_id="o1", text="Chegou com defeito.", score=1) -> Complaint:
    return Complaint(review_id=review_id, order_id=order_id, text=text, score=score)


def triaged_case(c: Complaint, outcome=None) -> NewCase:
    return NewCase(
        review_id=c.review_id,
        order_id=c.order_id,
        customer_text=c.text,
        outcome=outcome or KeywordBaseline().triage(c.text),
    )


def human_review_outcome() -> TriageOutcome:
    return TriageOutcome(
        system="zero-shot-small",
        queue=Queue.HUMAN_REVIEW,
        result=None,
        cost_usd=0.0,
        latency_ms=1.0,
        attempts=2,
        raw_output="lixo",
        failure="invalid output after 2 attempts",
    )


# --- in-memory implementation -------------------------------------------------------


def test_add_stores_the_case_with_routed_queue_and_open_status():
    repository = InMemoryCaseRepository()

    inserted = repository.add(triaged_case(complaint()))

    case = repository.list_cases()[0]
    assert inserted is True
    assert case.queue == Queue.PRODUCT_QUALITY
    assert case.status == CaseStatus.OPEN
    assert case.reason == ComplaintReason.WRONG_OR_DEFECTIVE
    assert case.customer_text == "Chegou com defeito."


def test_add_is_idempotent_on_review_and_order():
    repository = InMemoryCaseRepository()
    new_case = triaged_case(complaint())

    first = repository.add(new_case)
    second = repository.add(new_case)

    assert (first, second) == (True, False)
    assert len(repository.list_cases()) == 1


def test_same_review_on_a_different_order_is_a_different_case():
    repository = InMemoryCaseRepository()

    repository.add(triaged_case(complaint(order_id="o1")))
    repository.add(triaged_case(complaint(order_id="o2")))

    assert len(repository.list_cases()) == 2


def test_human_review_case_keeps_text_and_raw_output_and_has_no_classification():
    repository = InMemoryCaseRepository()
    c = complaint(text="texto original do cliente")

    repository.add(triaged_case(c, human_review_outcome()))

    case = repository.list_cases()[0]
    assert case.queue == Queue.HUMAN_REVIEW
    assert case.reason is None and case.urgency is None
    assert case.customer_text == "texto original do cliente"
    assert "invalid output" in case.summary
    assert repository.raw_outputs[(c.review_id, c.order_id)] == "lixo"


def test_list_cases_filters_by_queue_and_status_and_respects_limit():
    repository = InMemoryCaseRepository()
    repository.add(triaged_case(complaint("a", "1", "Chegou com defeito.")))
    repository.add(triaged_case(complaint("b", "2", "Fui cobrado duas vezes.")))
    repository.add(triaged_case(complaint("c", "3", "Veio quebrado.")))

    quality = repository.list_cases(queue=Queue.PRODUCT_QUALITY)
    finance_resolved = repository.list_cases(queue=Queue.FINANCE, status=CaseStatus.RESOLVED)
    limited = repository.list_cases(limit=1)

    assert len(quality) == 2
    assert finance_resolved == []
    assert len(limited) == 1


def test_untriaged_source_skips_complaints_that_already_have_a_case():
    repository = InMemoryCaseRepository()
    done, pending = complaint("r1", "o1"), complaint("r2", "o2")
    repository.add(triaged_case(done))
    source = InMemoryComplaintSource([done, pending], repository)

    assert source.fetch_untriaged(limit=10) == [pending]


def test_untriaged_source_respects_limit_and_pool_returns_everything():
    source = InMemoryComplaintSource([complaint(f"r{i}", f"o{i}") for i in range(5)])

    assert len(source.fetch_untriaged(limit=2)) == 2
    assert len(source.fetch_pool()) == 5


def test_human_review_summary_names_the_failure():
    assert human_review_summary(human_review_outcome()).startswith("Revisão humana")


# --- postgres implementation, against a recording fake connection -------------------


class FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class FakeConnection:
    def __init__(self, rows=(), error=None):
        self.rows = list(rows)
        self.error = error
        self.executed: list[tuple[str, object]] = []

    def execute(self, sql, params=None):
        if self.error:
            raise self.error
        self.executed.append((sql, params))
        return FakeCursor(self.rows)


def connect_to(connection):
    @contextmanager
    def connect():
        yield connection

    return connect


def test_postgres_add_uses_named_parameters_and_on_conflict_do_nothing():
    connection = FakeConnection(rows=[{"case_id": 7}])
    repository = PostgresCaseRepository(connect_to(connection))
    new_case = triaged_case(complaint(text="'; DROP TABLE cases; --"))

    inserted = repository.add(new_case)

    sql, params = connection.executed[0]
    assert inserted is True
    assert "ON CONFLICT (review_id, order_id) DO NOTHING" in sql
    assert "DROP TABLE" not in sql
    assert params["customer_text"] == "'; DROP TABLE cases; --"
    assert params["triage_system"] == "keyword"


def test_postgres_add_returns_false_when_the_row_already_exists():
    repository = PostgresCaseRepository(connect_to(FakeConnection(rows=[])))

    assert repository.add(triaged_case(complaint())) is False


def test_postgres_add_stores_raw_output_for_human_review_cases():
    connection = FakeConnection(rows=[{"case_id": 1}])
    repository = PostgresCaseRepository(connect_to(connection))

    repository.add(triaged_case(complaint(), human_review_outcome()))

    params = connection.executed[0][1]
    assert params["raw_output"] == "lixo"
    assert params["queue"] == "human_review"
    assert params["reason"] is None


def test_postgres_list_builds_filters_with_parameters_only():
    row = {
        "case_id": 1,
        "review_id": "r",
        "order_id": "o",
        "customer_text": "t",
        "reason": "billing",
        "urgency": "high",
        "desired_outcome": "refund",
        "product": None,
        "summary": "s",
        "queue": "finance",
        "status": "open",
        "created_at": "2018-01-01T00:00:00+00:00",
    }
    connection = FakeConnection(rows=[row])
    repository = PostgresCaseRepository(connect_to(connection))

    cases = repository.list_cases(queue=Queue.FINANCE, status=CaseStatus.OPEN, limit=5)

    sql, params = connection.executed[0]
    assert "queue = %(queue)s" in sql and "status = %(status)s" in sql
    assert "finance" not in sql
    assert params == {"queue": "finance", "status": "open", "limit": 5}
    assert cases[0].reason == ComplaintReason.BILLING


def test_postgres_list_without_filters_has_no_where_clause():
    connection = FakeConnection(rows=[])
    repository = PostgresCaseRepository(connect_to(connection))

    repository.list_cases()

    assert "WHERE" not in connection.executed[0][0]


def test_postgres_errors_become_repository_errors_without_leaking_details():
    connection = FakeConnection(error=psycopg.OperationalError("password=secret host=db"))
    repository = PostgresCaseRepository(connect_to(connection))

    with pytest.raises(RepositoryError) as excinfo:
        repository.list_cases()

    assert "secret" not in str(excinfo.value)


def test_postgres_complaint_source_maps_rows_and_filters_low_scores_in_sql():
    rows = [{"review_id": "r1", "order_id": "o1", "text": "Péssimo", "score": 1}]
    connection = FakeConnection(rows=rows)
    source = PostgresComplaintSource(connect_to(connection))

    complaints = source.fetch_untriaged(limit=3)

    sql, params = connection.executed[0]
    assert complaints == [Complaint("r1", "o1", "Péssimo", 1)]
    assert "review_score <= 2" in sql and "NOT EXISTS" in sql
    assert params == {"limit": 3}


def test_postgres_complaint_pool_does_not_exclude_triaged_reviews():
    connection = FakeConnection(rows=[])
    source = PostgresComplaintSource(connect_to(connection))

    source.fetch_pool()

    assert "NOT EXISTS" not in connection.executed[0][0]
