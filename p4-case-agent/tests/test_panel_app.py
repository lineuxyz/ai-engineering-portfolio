"""Smoke test of the Streamlit panel with Streamlit's headless AppTest (no server)."""

from pathlib import Path

import pytest

from tests.conftest import NOW
from vh_agent.panel.client import AgentApiClient

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parents[1] / "src" / "vh_agent" / "panel" / "app.py")
APPROVAL = {
    "approval_id": 7,
    "run_id": 3,
    "case_id": 12,
    "status": "pending",
    "decided_by": None,
    "decided_at": None,
    "created_at": NOW.isoformat(),
    "proposal": {
        "action": "refund",
        "amount": "480.00",
        "justification": "Produto defeituoso conforme a política.",
        "citations": [
            {
                "chunk_id": "pol-defeito",
                "source": "Política de Trocas (fictícia)",
                "section": "Item 2",
                "kind": "policy",
                "quote": "Produto errado ou com defeito: reembolso integral.",
            }
        ],
        "customer_reply": "Olá! Aprovamos o reembolso.",
    },
}


@pytest.fixture
def operator_env(monkeypatch):
    monkeypatch.setenv("VH_AGENT_OPERATOR_TOKEN", "tok")
    monkeypatch.setenv("VH_AGENT_OPERATOR_ID", "ana")


def test_panel_without_credentials_asks_for_them_and_calls_no_api(monkeypatch):
    monkeypatch.delenv("VH_AGENT_OPERATOR_TOKEN", raising=False)
    monkeypatch.delenv("VH_AGENT_OPERATOR_ID", raising=False)

    app = AppTest.from_file(APP).run()

    assert not app.exception
    assert any("VH_AGENT_OPERATOR_TOKEN" in w.value for w in app.sidebar.warning)


def test_panel_shows_the_pending_proposal_with_justification_and_citation(
    monkeypatch, operator_env
):
    monkeypatch.setattr(AgentApiClient, "_request", lambda self, *a, **k: [APPROVAL])

    app = AppTest.from_file(APP).run()

    text = " ".join([m.value for m in app.markdown] + [c.value for c in app.caption])
    assert not app.exception
    assert "Produto defeituoso conforme a política." in text
    assert "Item 2" in text
    assert [b.label for b in app.button] == ["Aprovar", "Rejeitar"]


def test_clicking_approve_calls_the_api_with_the_approval_id(monkeypatch, operator_env):
    calls = []

    def fake_request(self, method, path, **kwargs):
        calls.append((method, path))
        return [APPROVAL] if method == "GET" else {}

    monkeypatch.setattr(AgentApiClient, "_request", fake_request)
    app = AppTest.from_file(APP).run()

    app.button[0].click().run()

    assert ("POST", "/approvals/7/approve") in calls


def test_panel_reports_an_unreachable_api_without_a_stack_trace(monkeypatch, operator_env):
    monkeypatch.setenv("VH_AGENT_API_URL", "http://127.0.0.1:9")

    app = AppTest.from_file(APP).run()

    assert not app.exception
    assert any("API" in e.value for e in app.error)


def test_observability_page_renders_stats_from_runs(monkeypatch, operator_env):
    run = {
        "run_id": 1,
        "case_id": 1,
        "system": "agent",
        "steps": 3,
        "cost_usd": 0.02,
        "latency_ms": 10.0,
        "outcome": "failed",
        "failure_reason": "max_steps",
        "action": "escalate",
        "amount": None,
        "violations": ["not_late"],
        "created_at": NOW.isoformat(),
    }
    monkeypatch.setattr(AgentApiClient, "_request", lambda self, *a, **k: [run])
    app = AppTest.from_file(APP).run()

    app.sidebar.radio[0].set_value("Observabilidade").run()

    assert not app.exception
    assert [m.label for m in app.metric][:2] == ["Execuções", "Taxa de sucesso"]
