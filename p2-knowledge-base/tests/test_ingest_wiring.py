from __future__ import annotations

import pytest

from tests.conftest import CORPUS_DIR, make_chunk
from vh_kb import ingest, wiring
from vh_kb.embeddings.hash import HashEmbedder
from vh_kb.retrieval.rerank import NoOpReranker
from vh_kb.settings import KBSettings


def test_dry_run_parses_and_chunks_without_touching_a_database(capsys):
    code = ingest.main(["--strategy", "structure", "--corpus", str(CORPUS_DIR), "--dry-run"])

    out = capsys.readouterr().out
    assert code == 0
    assert "strategy=structure" in out
    assert "cdc:" in out and "politica-troca:" in out


def test_fixed_strategy_is_selectable_from_the_command_line(capsys):
    code = ingest.main(["--strategy", "fixed", "--corpus", str(CORPUS_DIR), "--dry-run"])

    assert code == 0
    assert "strategy=fixed" in capsys.readouterr().out


def test_unknown_strategy_is_rejected_by_argparse():
    with pytest.raises(SystemExit):
        ingest.main(["--strategy", "magic", "--dry-run"])


def test_missing_corpus_is_reported_with_exit_code_1(tmp_path, capsys):
    code = ingest.main(["--corpus", str(tmp_path), "--dry-run"])

    assert code == 1
    assert "ingestion failed" in capsys.readouterr().err


def test_embed_chunks_embeds_the_label_together_with_the_text():
    chunk = make_chunk(text="prazo", section="Art. 49", source="CDC")

    vectors = ingest.embed_chunks([chunk], HashEmbedder(dimension=16))

    assert vectors == HashEmbedder(dimension=16).embed_documents([chunk.search_text])


def test_full_ingest_stores_chunks_in_the_chosen_strategy_table(monkeypatch, tmp_path, capsys):
    stored = {}

    class FakeConnection:
        pass

    class FakeContext:
        def __enter__(self):
            return FakeConnection()

        def __exit__(self, *_):
            return False

    class FakeStore:
        def __init__(self, connection, strategy):
            stored["strategy"] = strategy

        def replace_all(self, chunks, embeddings):
            stored["count"] = (len(chunks), len(embeddings))

    monkeypatch.setattr(ingest, "connect", lambda: FakeContext())
    monkeypatch.setattr(ingest, "apply_migrations", lambda conn, extra_dirs: stored.setdefault("migrations", list(extra_dirs)))
    monkeypatch.setattr(ingest, "PgChunkStore", FakeStore)

    code = ingest.main(["--strategy", "fixed", "--corpus", str(CORPUS_DIR), "--embedder", "hash"])

    assert code == 0
    assert stored["strategy"].value == "fixed"
    assert stored["count"][0] == stored["count"][1] > 0
    assert "stored" in capsys.readouterr().out


def test_build_embedder_returns_the_hash_embedder_for_smoke_runs():
    assert isinstance(wiring.build_embedder(KBSettings(embedder="hash")), HashEmbedder)


def test_non_rerank_configs_get_a_noop_reranker():
    assert isinstance(wiring.build_reranker(KBSettings(retrieval="hybrid")), NoOpReranker)


def test_build_service_rejects_unknown_retrieval_config_before_connecting():
    with pytest.raises(ValueError, match="VH_KB_RETRIEVAL"):
        wiring.build_service(KBSettings(retrieval="magic"))


def test_build_service_wires_store_embedder_and_llm(monkeypatch):
    from vh_core.config import Settings
    from vh_core.llm.fake import FakeLLM

    monkeypatch.setattr(wiring.psycopg, "connect", lambda *a, **k: object())
    llm = FakeLLM([])

    service = wiring.build_service(
        KBSettings(embedder="hash", retrieval="hybrid"), Settings(), llm=llm
    )

    assert service._llm is llm
    assert service._config.model == Settings().llm_model_small
    assert service._config.retrieval.rerank is False


def test_settings_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("VH_KB_STRATEGY", "fixed")
    monkeypatch.setenv("VH_KB_EMBEDDER", "hash")

    settings = KBSettings()

    assert settings.strategy.value == "fixed" and settings.embedder == "hash"
