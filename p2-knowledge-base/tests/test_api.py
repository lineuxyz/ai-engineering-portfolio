from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from vh_core.contracts import AskRequest, AskResponse, Citation, SourceKind
from vh_core.llm.base import LLMError, LLMRefusalError

from vh_kb.api import create_app

CITATION = Citation(
    chunk_id="cdc#art-49", source="CDC (Lei 8.078/1990)", section="Art. 49",
    kind=SourceKind.LAW, quote="no prazo de 7 dias",
)


class StubService:
    def __init__(self, response: AskResponse | Exception):
        self._response = response
        self.requests: list[AskRequest] = []

    def ask(self, request: AskRequest) -> AskResponse:
        self.requests.append(request)
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


def _client(service: StubService) -> TestClient:
    return TestClient(create_app(service), raise_server_exceptions=False)


def test_ask_returns_the_ask_response_contract():
    response = AskResponse(answer="São 7 dias.", citations=[CITATION], abstained=False)
    service = StubService(response)

    with _client(service) as client:
        reply = client.post("/ask", json={"question": "Qual o prazo de arrependimento?", "kinds": ["law"]})

    assert reply.status_code == 200
    assert AskResponse.model_validate(reply.json()) == response
    assert service.requests[0].kinds == [SourceKind.LAW]


def test_healthz_reports_ok():
    with _client(StubService(AskResponse(answer="x", citations=[], abstained=True))) as client:
        assert client.get("/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"question": "oi"},  # shorter than the contract minimum
        {"question": "x" * 2001},
        {"question": "pergunta válida", "kinds": ["blog"]},
        {"question": "pergunta válida", "extra": 1},
    ],
)
def test_invalid_payloads_get_a_422_error_envelope(payload):
    with _client(StubService(AskResponse(answer="x", citations=[], abstained=True))) as client:
        reply = client.post("/ask", json=payload)

    body = reply.json()
    assert reply.status_code == 422
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]
    assert "Traceback" not in reply.text


def test_blank_question_with_enough_characters_is_rejected():
    with _client(StubService(AskResponse(answer="x", citations=[], abstained=True))) as client:
        reply = client.post("/ask", json={"question": "     "})

    assert reply.status_code == 422
    assert reply.json()["error"]["code"] == "validation_error"


def test_malformed_json_is_a_validation_error_not_a_crash():
    with _client(StubService(AskResponse(answer="x", citations=[], abstained=True))) as client:
        reply = client.post("/ask", content="{nope", headers={"content-type": "application/json"})

    assert reply.status_code == 422


@pytest.mark.parametrize("error", [LLMError("provider detail"), LLMRefusalError("refused")])
def test_llm_failures_become_502_without_leaking_details(error):
    with _client(StubService(error)) as client:
        reply = client.post("/ask", json={"question": "Qual o prazo de arrependimento?"})

    assert reply.status_code == 502
    assert reply.json()["error"]["code"] == "llm_unavailable"
    assert "provider detail" not in reply.text


def test_unexpected_errors_become_500_without_stack_trace():
    with _client(StubService(RuntimeError("secret connection string"))) as client:
        reply = client.post("/ask", json={"question": "Qual o prazo de arrependimento?"})

    assert reply.status_code == 500
    assert reply.json() == {"error": {"code": "internal_error", "message": "Unexpected server error."}}


def test_unknown_route_and_wrong_method_use_the_same_envelope():
    with _client(StubService(AskResponse(answer="x", citations=[], abstained=True))) as client:
        missing = client.get("/nope")
        wrong_method = client.get("/ask")

    assert missing.status_code == 404 and missing.json()["error"]["code"] == "http_error"
    assert wrong_method.status_code == 405 and "error" in wrong_method.json()


def test_service_factory_is_called_at_startup_when_no_service_is_given():
    calls = []

    def factory():
        calls.append(1)
        return StubService(AskResponse(answer="x", citations=[], abstained=True))

    with TestClient(create_app(service_factory=factory)) as client:
        assert client.get("/healthz").status_code == 200

    assert calls == [1]
