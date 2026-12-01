"""HTTP layer: envelope, validation, operator credential, no stack traces."""

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from vh_core.contracts import ComplaintReason

from tests.conftest import make_case
from tests.test_agent import investigate, propose
from tests.test_service import HIGH_CASE, HIGH_VALUE_ORDER, LATE_ORDER, build
from vh_agent.api import create_app
from vh_agent.settings import AgentSettings

TOKEN = "segredo-de-teste-123"
HEADERS = {"X-Operator-Token": TOKEN, "X-Operator-Id": "ana"}


def make_client(script, order=LATE_ORDER, case=None, token: str | None = TOKEN):
    service, gateway = build(script, order, case)
    settings = AgentSettings(operator_token=SecretStr(token) if token else None)
    return TestClient(create_app(service, settings), raise_server_exceptions=False), gateway


def test_healthz_is_open_and_uses_the_envelope():
    client, _ = make_client([], token=None)

    body = client.get("/healthz").json()

    assert body == {"ok": True, "data": {"status": "ok"}, "error": None}


def test_run_returns_the_executed_refund_with_a_customer_reply():
    client, _ = make_client([investigate(), propose()])

    response = client.post("/cases/1/run", headers=HEADERS)

    data = response.json()["data"]
    assert response.status_code == 200
    assert data["run"]["outcome"] == "resolved"
    assert data["case_status"] == "resolved"
    assert data["execution"]["kind"] == "refund_opened"
    assert data["customer_reply"]


def test_run_above_threshold_returns_pending_approval_and_lists_it():
    client, _ = make_client([investigate(), propose(amount="500.00")], HIGH_VALUE_ORDER, HIGH_CASE)

    run = client.post("/cases/1/run", headers=HEADERS).json()["data"]
    pending = client.get("/approvals", headers=HEADERS).json()["data"]

    assert run["requires_approval"] is True
    assert pending[0]["proposal"]["amount"] == "500.00"
    assert pending[0]["proposal"]["citations"][0]["chunk_id"]


def test_approve_then_reapprove_gives_200_then_409():
    client, gateway = make_client(
        [investigate(), propose(amount="500.00")], HIGH_VALUE_ORDER, HIGH_CASE
    )
    approval_id = client.post("/cases/1/run", headers=HEADERS).json()["data"]["approval"][
        "approval_id"
    ]

    first = client.post(f"/approvals/{approval_id}/approve", headers=HEADERS)
    second = client.post(f"/approvals/{approval_id}/approve", headers=HEADERS)

    assert first.status_code == 200 and first.json()["data"]["run"]["outcome"] == "resolved"
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "approval_already_decided"
    assert sum(1 for n, a in gateway.calls if n == "abrir_reembolso" and a["confirmar"]) == 1


def test_reject_marks_the_run_rejected():
    client, _ = make_client([investigate(), propose(amount="500.00")], HIGH_VALUE_ORDER, HIGH_CASE)
    approval_id = client.post("/cases/1/run", headers=HEADERS).json()["data"]["approval"][
        "approval_id"
    ]

    response = client.post(f"/approvals/{approval_id}/reject", headers=HEADERS)

    assert response.json()["data"]["run"]["outcome"] == "rejected"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/cases/1/run"),
        ("get", "/approvals"),
        ("post", "/approvals/1/approve"),
        ("post", "/approvals/1/reject"),
        ("get", "/runs"),
    ],
)
def test_every_protected_endpoint_refuses_without_the_credential(method, path):
    client, _ = make_client([])

    response = getattr(client, method)(path)

    assert response.status_code == 401
    assert response.json()["ok"] is False


def test_wrong_credential_is_refused_and_nothing_executes():
    client, gateway = make_client([investigate(), propose()])

    response = client.post(
        "/cases/1/run", headers={"X-Operator-Token": TOKEN + "x", "X-Operator-Id": "ana"}
    )

    assert response.status_code == 401
    assert gateway.calls == []


@pytest.mark.parametrize("configured", [None, ""])
def test_api_is_never_open_when_the_operator_token_is_not_configured(configured):
    client, _ = make_client([], token=configured)

    response = client.post("/approvals/1/approve", headers={"X-Operator-Id": "ana"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "operator_credential_not_configured"


@pytest.mark.parametrize("operator_id", [None, "", "a b", "x" * 65, "<script>"])
def test_operator_identity_is_required_and_validated(operator_id):
    client, _ = make_client([])
    headers = {"X-Operator-Token": TOKEN}
    if operator_id is not None:
        headers["X-Operator-Id"] = operator_id

    response = client.get("/approvals", headers=headers)

    assert response.status_code == 400


def test_unknown_case_is_404_with_envelope():
    client, _ = make_client([])

    response = client.post("/cases/999/run", headers=HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "case_not_found"


def test_unknown_approval_is_404():
    client, _ = make_client([])

    assert client.post("/approvals/77/approve", headers=HEADERS).status_code == 404


@pytest.mark.parametrize("path", ["/cases/abc/run", "/cases/0/run", "/approvals/-1/approve"])
def test_invalid_path_parameters_are_422_with_the_envelope(path):
    client, _ = make_client([])

    response = client.post(path, headers=HEADERS)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_runs_limit_is_validated():
    client, _ = make_client([])

    assert client.get("/runs?limit=0", headers=HEADERS).status_code == 422
    assert client.get("/runs?limit=201", headers=HEADERS).status_code == 422


def test_runs_listing_omits_the_trace():
    client, _ = make_client([investigate(), propose()])
    client.post("/cases/1/run", headers=HEADERS)

    runs = client.get("/runs", headers=HEADERS).json()["data"]

    assert runs[0]["outcome"] == "resolved" and "trace" not in runs[0]


def test_unexpected_error_returns_generic_500_without_stack_trace():
    service, _ = build([], LATE_ORDER)
    service.run_case = lambda case_id: (_ for _ in ()).throw(
        RuntimeError("segredo interno /etc/passwd")
    )
    client = TestClient(
        create_app(service, AgentSettings(operator_token=SecretStr(TOKEN))),
        raise_server_exceptions=False,
    )

    response = client.post("/cases/1/run", headers=HEADERS)

    assert response.status_code == 500
    assert "segredo interno" not in response.text and "Traceback" not in response.text
    assert response.json()["error"]["code"] == "internal_error"


def test_unknown_route_uses_the_envelope():
    client, _ = make_client([])

    response = client.get("/nope", headers=HEADERS)

    assert response.status_code == 404
    assert response.json()["ok"] is False


def test_case_fixture_matches_helpers():
    assert make_case(ComplaintReason.OTHER).reason is ComplaintReason.OTHER
