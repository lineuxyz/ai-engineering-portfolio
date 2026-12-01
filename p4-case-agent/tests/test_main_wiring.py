"""Production wiring builds from environment without touching the network or the database."""

from pydantic import SecretStr
from vh_core.config import Settings

from vh_agent import main
from vh_agent.agent import CaseAgent
from vh_agent.mcp_gateway import McpToolGateway
from vh_agent.settings import AgentSettings


def test_build_service_wires_agent_mcp_gateway_and_postgres_without_connecting(monkeypatch):
    monkeypatch.setattr(main, "build_llm", lambda core: object())
    core = Settings(
        _env_file=None, mcp_url="http://p3:8003/mcp", llm_model_small="claude-haiku-5-5"
    )
    settings = AgentSettings(_env_file=None, mcp_token=SecretStr("t"), max_steps=3)

    service = main.build_service(core, settings)

    assert isinstance(service._resolver, CaseAgent)
    assert service._resolver._limits.max_steps == 3
    assert service._resolver._model == "claude-haiku-5-5"
    assert isinstance(service._executor._gateway, McpToolGateway)


def test_create_app_returns_a_fastapi_app_with_the_expected_routes(monkeypatch):
    monkeypatch.setattr(main, "build_llm", lambda core: object())
    main.get_settings.cache_clear()
    main.get_agent_settings.cache_clear()

    app = main.create_app()

    paths = {route.path for route in app.routes}
    assert {"/healthz", "/cases/{case_id}/run", "/approvals", "/runs"} <= paths
