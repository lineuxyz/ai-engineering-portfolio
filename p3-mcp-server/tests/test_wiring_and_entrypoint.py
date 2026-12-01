"""Production wiring and the process entry point; one test binds a real localhost socket
(ephemeral port, stopped before the test ends). No database is opened."""

import socket
import threading
import time

import httpx
import pytest
import uvicorn

from tests.conftest import make_settings
from vh_mcp import __main__ as entrypoint
from vh_mcp.app import build_app
from vh_mcp.audit import InMemoryAuditSink, PostgresAuditSink
from vh_mcp.settings import ConfigError
from vh_mcp.wiring import build_dependencies

SERVER_START_TIMEOUT_SECONDS = 10
ENV = {
    "VH_MCP_ISSUER": "https://issuer.test",
    "VH_MCP_AUDIENCE": "http://localhost:8003/mcp",
    "VH_MCP_JWKS_URL": "https://issuer.test/jwks.json",
    "VH_MCP_STORAGE": "memory",
}


def test_memory_storage_wires_in_memory_audit_and_discovers_the_policies():
    # Act
    deps = build_dependencies(make_settings(storage="memory"))

    # Assert
    assert isinstance(deps.audit, InMemoryAuditSink)
    assert {p.name for p in deps.policies} == {
        "prazos-de-entrega",
        "reembolso",
        "trocas-e-devolucoes",
    }


def test_postgres_storage_wires_postgres_audit_without_connecting():
    # Act
    deps = build_dependencies(make_settings(storage="postgres", database_url="postgresql://x/y"))

    # Assert
    assert isinstance(deps.audit, PostgresAuditSink)


def test_postgres_storage_without_database_url_is_a_configuration_error():
    with pytest.raises(ConfigError, match="VH_MCP_DATABASE_URL"):
        build_dependencies(make_settings(storage="postgres", database_url=""))


def test_real_uvicorn_serves_health_and_challenges_unauthenticated_mcp_calls():
    # Arrange: a real socket on an ephemeral localhost port, alive only inside this test.
    deps = build_dependencies(make_settings(storage="memory"))
    app = build_app(make_settings(storage="memory"), deps)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + SERVER_START_TIMEOUT_SECONDS
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)

    try:
        # Act
        health = httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=5)
        denied = httpx.post(
            f"http://127.0.0.1:{port}/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
            timeout=5,
        )
    finally:
        server.should_exit = True
        thread.join(timeout=SERVER_START_TIMEOUT_SECONDS)
        sock.close()

    # Assert
    assert health.status_code == 200
    assert denied.status_code == 401 and "resource_metadata" in denied.headers["www-authenticate"]


def test_main_exits_with_status_2_when_required_settings_are_missing(monkeypatch):
    # Arrange
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir("/")  # no .env file to pick up

    # Act / Assert
    with pytest.raises(SystemExit) as caught:
        entrypoint.main()
    assert caught.value.code == 2


def test_main_builds_the_app_and_hands_it_to_uvicorn(monkeypatch):
    # Arrange
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("VH_MCP_POLICY_DIR", "policies")
    started = {}
    monkeypatch.setattr(
        entrypoint.uvicorn, "run", lambda app, **kwargs: started.update(app=app, **kwargs)
    )

    # Act
    entrypoint.main()

    # Assert
    assert started["port"] == 8003 and started["app"] is not None
