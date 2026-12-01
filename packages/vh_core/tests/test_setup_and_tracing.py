from contextlib import contextmanager

import pytest

from vh_core import setup_db, tracing
from vh_core.config import Settings
from vh_core.olist import fixtures_dir


@pytest.fixture
def recorded(monkeypatch):
    calls = {}

    @contextmanager
    def fake_connect(url=None):
        calls["url"] = url
        yield "connection"

    def fake_apply(connection, extra_dirs=()):
        calls["extra_dirs"] = list(extra_dirs)
        return ["001_olist.sql"]

    def fake_load(connection, data_dir):
        calls["data_dir"] = data_dir
        return {"orders": 12}

    monkeypatch.setattr(setup_db, "connect", fake_connect)
    monkeypatch.setattr(setup_db, "apply_migrations", fake_apply)
    monkeypatch.setattr(setup_db, "load_olist", fake_load)
    return calls


def test_setup_db_with_fixtures_applies_migrations_and_loads_the_sample(recorded, tmp_path):
    exit_code = setup_db.main(["--fixtures", "--migrations", str(tmp_path)])

    assert exit_code == 0
    assert recorded["data_dir"] == fixtures_dir()
    assert recorded["extra_dirs"] == [tmp_path]


def test_setup_db_without_a_source_only_migrates(recorded):
    exit_code = setup_db.main(["--database-url", "postgresql://x/y"])

    assert exit_code == 0
    assert recorded["url"] == "postgresql://x/y"
    assert "data_dir" not in recorded


def test_setup_db_returns_1_when_the_data_folder_is_incomplete(recorded, monkeypatch, tmp_path):
    def missing(connection, data_dir):
        raise FileNotFoundError("Olist files not found")

    monkeypatch.setattr(setup_db, "load_olist", missing)

    assert setup_db.main(["--data-dir", str(tmp_path)]) == 1


def test_setup_db_rejects_fixtures_and_data_dir_together(recorded, tmp_path):
    with pytest.raises(SystemExit):
        setup_db.main(["--fixtures", "--data-dir", str(tmp_path)])


def test_tracing_is_disabled_without_langfuse_settings():
    assert tracing.tracing_enabled(Settings(langfuse_host="")) is False


def test_tracing_is_enabled_only_when_all_three_settings_are_present():
    full = Settings(langfuse_host="http://lf", langfuse_public_key="pk", langfuse_secret_key="sk")
    partial = Settings(langfuse_host="http://lf", langfuse_public_key="pk")

    assert tracing.tracing_enabled(full) is True
    assert tracing.tracing_enabled(partial) is False


def test_span_yields_none_and_runs_the_body_when_tracing_is_off(monkeypatch):
    monkeypatch.setattr(tracing, "get_settings", lambda: Settings(langfuse_host=""))

    with tracing.span("unit", case_id=1) as active:
        ran = True

    assert active is None
    assert ran


def test_span_degrades_to_a_no_op_when_the_client_cannot_start_a_span(monkeypatch):
    class BrokenClient:
        def start_as_current_span(self, **kwargs):
            raise RuntimeError("langfuse down")

    full = Settings(langfuse_host="http://lf", langfuse_public_key="pk", langfuse_secret_key="sk")
    monkeypatch.setattr(tracing, "get_settings", lambda: full)
    monkeypatch.setattr(tracing, "_build_client", lambda settings: BrokenClient())

    with tracing.span("unit") as active:
        pass

    assert active is None


def test_span_flushes_after_a_successful_span(monkeypatch):
    events = []

    class Client:
        @contextmanager
        def _manager(self):
            events.append("enter")
            yield "live-span"

        def start_as_current_span(self, **kwargs):
            return self._manager()

        def flush(self):
            events.append("flush")

    full = Settings(langfuse_host="http://lf", langfuse_public_key="pk", langfuse_secret_key="sk")
    monkeypatch.setattr(tracing, "get_settings", lambda: full)
    monkeypatch.setattr(tracing, "_build_client", lambda settings: Client())

    with tracing.span("unit") as active:
        assert active == "live-span"

    assert events == ["enter", "flush"]
