import pytest
from fastapi.testclient import TestClient
from vh_core.config import Settings
from vh_core.llm.base import LLMError
from vh_core.llm.fake import FakeLLM

from vh_triage.api import create_app, create_default_app
from vh_triage.baseline import KeywordBaseline
from vh_triage.llm_systems import ZeroShotSmall
from vh_triage.memory import InMemoryCaseRepository
from vh_triage.repository import NewCase, RepositoryError


def seed(repository: InMemoryCaseRepository) -> None:
    for review_id, text in (("r1", "Chegou com defeito."), ("r2", "Fui cobrado duas vezes.")):
        outcome = KeywordBaseline().triage(text)
        repository.add(NewCase(review_id, f"o-{review_id}", text, outcome))


@pytest.fixture
def repository() -> InMemoryCaseRepository:
    repo = InMemoryCaseRepository()
    seed(repo)
    return repo


@pytest.fixture
def client(repository) -> TestClient:
    app = create_app(lambda: KeywordBaseline(), repository)
    return TestClient(app, raise_server_exceptions=False)


def test_healthz_reports_ok_in_the_envelope(client):
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "data": {"status": "ok"},
        "error": None,
        "meta": None,
    }


def test_triage_returns_result_cost_and_latency(client):
    response = client.post("/triage", json={"text": "O produto chegou com 10 dias de atraso."})

    body = response.json()
    assert response.status_code == 200
    assert body["success"] is True and body["error"] is None
    data = body["data"]
    assert data["result"]["reason"] == "late_delivery"
    assert data["result"]["queue"] == "logistics"
    assert data["cost_usd"] == 0.0
    assert data["latency_ms"] >= 0.0
    assert data["attempts"] == 1
    assert data["needs_human_review"] is False
    assert data["system"] == "keyword"


def test_triage_accepts_an_optional_order_id(client):
    response = client.post("/triage", json={"text": "Chegou quebrado.", "order_id": "abc-123"})

    assert response.status_code == 200


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"text": ""},
        {"text": "   "},
        {"text": "x" * 5000},
        {"text": "ok", "order_id": "'; DROP TABLE cases;--"},
        {"text": "ok", "extra": 1},
        {"text": 123},
    ],
)
def test_triage_rejects_invalid_bodies_with_a_422_envelope(client, payload):
    response = client.post("/triage", json=payload)

    body = response.json()
    assert response.status_code == 422
    assert body["success"] is False and body["data"] is None
    assert "Traceback" not in response.text


def test_validation_errors_do_not_echo_the_submitted_input(client):
    secret_text = "x" * 5000

    response = client.post("/triage", json={"text": secret_text})

    assert secret_text not in response.text


def test_triage_returns_human_review_when_the_model_keeps_failing():
    system = ZeroShotSmall(FakeLLM(["lixo", "lixo"]), Settings())
    client = TestClient(create_app(lambda: system, InMemoryCaseRepository()))

    response = client.post("/triage", json={"text": "Algo estranho aconteceu."})

    data = response.json()["data"]
    assert response.status_code == 200
    assert data["result"] is None
    assert data["queue"] == "human_review"
    assert data["needs_human_review"] is True


def test_triage_maps_llm_outages_to_502_without_internal_details():
    system = ZeroShotSmall(FakeLLM([LLMError("secret upstream detail")]), Settings())
    client = TestClient(create_app(lambda: system, InMemoryCaseRepository()))

    response = client.post("/triage", json={"text": "Chegou quebrado."})

    assert response.status_code == 502
    assert response.json()["success"] is False
    assert "secret" not in response.text


def test_unexpected_errors_become_a_generic_500_without_a_stack_trace(repository):
    def broken_provider():
        raise RuntimeError("api key sk-ant-xyz missing")

    client = TestClient(create_app(broken_provider, repository), raise_server_exceptions=False)

    response = client.post("/triage", json={"text": "Chegou quebrado."})

    assert response.status_code == 500
    assert response.json()["error"] == "Internal server error."
    assert "sk-ant" not in response.text and "Traceback" not in response.text


def test_cases_lists_cases_with_meta(client):
    response = client.get("/cases")

    body = response.json()
    assert response.status_code == 200
    assert len(body["data"]) == 2
    assert body["meta"] == {"count": 2, "limit": 50}


def test_cases_filters_by_queue_and_status(client):
    by_queue = client.get("/cases", params={"queue": "finance"}).json()["data"]
    none_resolved = client.get("/cases", params={"status": "resolved"}).json()["data"]

    assert [case["queue"] for case in by_queue] == ["finance"]
    assert none_resolved == []


@pytest.mark.parametrize(
    "params", [{"queue": "nope"}, {"status": "nope"}, {"limit": 0}, {"limit": 999}]
)
def test_cases_rejects_invalid_filters(client, params):
    assert client.get("/cases", params=params).status_code == 422


def test_cases_returns_503_when_storage_is_down():
    class BrokenRepository:
        def list_cases(self, **_):
            raise RepositoryError("The case database is unavailable. Try again shortly.")

    client = TestClient(create_app(lambda: KeywordBaseline(), BrokenRepository()))

    response = client.get("/cases")

    assert response.status_code == 503
    assert response.json()["error"] == "The case database is unavailable. Try again shortly."


def test_unknown_route_uses_the_envelope(client):
    response = client.get("/nope")

    assert response.status_code == 404
    assert response.json()["success"] is False


def test_default_app_starts_and_answers_healthz_without_database_or_credentials():
    client = TestClient(create_default_app())

    assert client.get("/healthz").status_code == 200
