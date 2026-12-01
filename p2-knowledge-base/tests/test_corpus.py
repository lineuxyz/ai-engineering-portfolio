from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from vh_core.contracts import SourceKind

from scripts import build_corpus, fetch_laws
from tests.conftest import CORPUS_DIR
from vh_kb.answering.verify import locate_quote
from vh_kb.ingestion.corpus import ManifestError, load_corpus, read_manifest

CONFLICT_LINE = re.compile(r'^- \*\*(?:Policy|Law)\*\* `([a-z0-9-]+)`[^:]*: "(.+)"$', re.MULTILINE)


def test_corpus_contains_the_three_required_policy_formats(documents):
    suffixes = {Path(doc.path).suffix for doc in documents}

    assert {".pdf", ".docx", ".html"} <= suffixes


def test_corpus_has_law_policy_and_faq_documents(documents):
    kinds = {doc.kind for doc in documents}

    assert kinds == {SourceKind.LAW, SourceKind.POLICY, SourceKind.FAQ}


def test_cdc_text_comes_from_the_fetched_statute(documents):
    cdc = next(doc for doc in documents if doc.doc_id == "cdc")

    assert "Art. 49. O consumidor pode desistir do contrato, no prazo de 7 dias" in cdc.text
    assert "planalto.gov.br" in cdc.text


def test_every_policy_is_labelled_synthetic(documents):
    policies = [doc for doc in documents if doc.kind is not SourceKind.LAW]

    assert policies
    assert all("sintético" in doc.text for doc in policies)


def test_conflict_quotes_are_verbatim_in_corpus(documents):
    # Arrange
    by_id = {doc.doc_id: doc for doc in documents}
    quotes = CONFLICT_LINE.findall((CORPUS_DIR / "CONFLICTS.md").read_text(encoding="utf-8"))

    # Act
    missing = [(doc_id, q) for doc_id, q in quotes if locate_quote(q, by_id[doc_id].text) is None]

    # Assert
    assert len(quotes) >= 10  # at least two conflicts, each with a policy and a law side
    assert missing == []


def test_conflicts_file_lists_at_least_two_conflicts():
    text = (CORPUS_DIR / "CONFLICTS.md").read_text(encoding="utf-8")

    assert len(re.findall(r"^## C\d+\.", text, re.MULTILINE)) >= 2


def test_manifest_with_duplicate_ids_is_rejected(tmp_path: Path):
    entry = {
        "doc_id": "a", "path": "a.md", "source": "A", "kind": "faq", "valid_from": "2025-01-01"
    }
    (tmp_path / "manifest.json").write_text(json.dumps([entry, entry]))

    with pytest.raises(ManifestError, match="Duplicate"):
        read_manifest(tmp_path)


def test_missing_manifest_is_reported(tmp_path: Path):
    with pytest.raises(ManifestError, match="not found"):
        load_corpus(tmp_path)


def test_manifest_with_unknown_kind_is_rejected(tmp_path: Path):
    entry = {"doc_id": "a", "path": "a.md", "source": "A", "kind": "blog", "valid_from": "2025-01-01"}
    (tmp_path / "manifest.json").write_text(json.dumps([entry]))

    with pytest.raises(ManifestError, match="Invalid manifest"):
        read_manifest(tmp_path)


def test_build_corpus_is_idempotent_and_matches_committed_manifest(tmp_path: Path):
    # Arrange
    work = tmp_path / "corpus"
    (work / "law").mkdir(parents=True)
    for name in ("cdc.txt", "decreto-7962.txt"):
        (work / "law" / name).write_text("Art. 1. x\n", encoding="utf-8")
    (work / "sources").mkdir()
    for source in (CORPUS_DIR / "sources").glob("*.md"):
        (work / "sources" / source.name).write_text(source.read_text(encoding="utf-8"))

    # Act
    entries = build_corpus.build_all(work)

    # Assert
    committed = json.loads((CORPUS_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert entries == committed
    assert len(list((work / "documents").iterdir())) == len(build_corpus.POLICIES)


def test_build_corpus_manifest_omits_law_files_that_were_not_fetched(tmp_path: Path):
    entries = build_corpus.manifest_entries(tmp_path)

    assert all(entry["kind"] != "law" for entry in entries)


def test_markdown_blocks_render_to_html_with_escaping():
    blocks = build_corpus.parse_blocks("# T\n## 1. S\n- a < b\ntexto & mais")

    html_text = build_corpus.render_html(blocks)

    assert "<h1>T</h1>" in html_text
    assert "<li>a &lt; b</li>" in html_text
    assert "texto &amp; mais" in html_text


def test_decode_page_falls_back_to_windows_1252():
    assert fetch_laws.decode_page("ç".encode("cp1252")) == "ç"
    assert fetch_laws.decode_page("ç".encode()) == "ç"


def test_extract_articles_keeps_paragraphs_and_drops_headings_and_signature():
    html_page = (
        "<p>Preâmbulo</p><p>CAPÍTULO I</p><p>Art. 1º Texto <b>um</b>.</p><p>§ 1º Parágrafo.</p>"
        "<p>TÍTULO II</p><p>Art. 2º Texto dois.</p><p>Brasília, 1 de janeiro</p><p>Assinatura</p>"
    )

    articles = fetch_laws.extract_articles(html_page)

    assert articles == ["Art. 1º Texto um.\n§ 1º Parágrafo.", "Art. 2º Texto dois."]


def test_fetch_all_writes_nothing_when_download_fails(tmp_path: Path, monkeypatch):
    def failing_download(url: str) -> bytes:
        raise RuntimeError("network down")

    monkeypatch.setattr(fetch_laws, "download", failing_download)

    with pytest.raises(RuntimeError):
        fetch_laws.fetch_all(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_fetch_main_returns_error_code_on_failure(monkeypatch, capsys):
    def failing_fetch_all():
        raise RuntimeError("boom")

    monkeypatch.setattr(fetch_laws, "fetch_all", failing_fetch_all)

    assert fetch_laws.main() == 1
    assert "NOT written" in capsys.readouterr().err
