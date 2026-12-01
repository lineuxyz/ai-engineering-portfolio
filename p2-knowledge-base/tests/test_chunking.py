from __future__ import annotations

import pytest
from vh_core.contracts import SourceKind

from tests.conftest import make_document
from vh_kb.chunking import (
    FIXED_OVERLAP_CHARS,
    FIXED_SIZE_CHARS,
    INTRO_LABEL,
    STRUCTURE_MAX_CHARS,
    chunk_documents,
    fixed_chunks,
    structure_chunks,
)
from vh_kb.models import ChunkStrategy

LAW_TEXT = (
    "Título da lei\nFonte: x\n\n"
    "Art. 1º Primeiro artigo.\nParágrafo único. Detalhe.\n\n"
    "Art. 2º Segundo artigo.\n\n"
    "Art. 54-A. Artigo com letra.\n"
    '"Art. 18. Citação dentro de outra lei, não é um artigo novo."\n'
)
POLICY_TEXT = (
    "# Política\n\nAVISO sintético.\n\n## 1. Prazo\nTexto do prazo.\n\n## 2. Frete\nTexto do frete.\n"
)


def test_law_is_split_by_article_and_preamble_is_dropped():
    document = make_document(LAW_TEXT, SourceKind.LAW)

    chunks = structure_chunks(document)

    assert [c.section for c in chunks] == ["Art. 1", "Art. 2", "Art. 54-A"]
    assert chunks[0].text.startswith("Art. 1º Primeiro artigo.")
    assert "Parágrafo único" in chunks[0].text
    assert "Citação dentro de outra lei" in chunks[2].text  # quoted article stays in its parent


def test_policy_is_split_by_heading_with_intro_section():
    document = make_document(POLICY_TEXT, SourceKind.POLICY)

    chunks = structure_chunks(document)

    sections = [c.section for c in chunks]
    assert sections == ["Política", "1. Prazo", "2. Frete"]
    assert chunks[1].text == "Texto do prazo."


def test_numbered_heading_lines_work_without_markdown_markers():
    text = "Perguntas\n\n1. Posso trocar?\nSim, em 30 dias.\n\n2. Como pagar?\nPor Pix.\n"
    document = make_document(text, SourceKind.FAQ)

    chunks = structure_chunks(document)

    assert [c.section for c in chunks] == [INTRO_LABEL, "1. Posso trocar?", "2. Como pagar?"]


def test_wrapped_pdf_line_starting_with_a_number_is_not_a_heading():
    text = "# T\nIntro.\n\n## 1. Prazo\nO prazo é de\n30 dias corridos após o recebimento\ne termina.\n"
    document = make_document(text, SourceKind.POLICY)

    chunks = structure_chunks(document)

    assert [c.section for c in chunks] == ["T", "1. Prazo"]
    assert "30 dias corridos" in chunks[1].text


def test_oversized_section_is_split_but_keeps_its_label_and_unique_ids():
    body = "\n".join(f"Linha {i} " + "x" * 200 for i in range(30))
    document = make_document(f"## 1. Longa\n{body}\n", SourceKind.POLICY)

    chunks = structure_chunks(document)

    assert len(chunks) > 1
    assert {c.section for c in chunks} == {"1. Longa"}
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert all(len(c.text) <= STRUCTURE_MAX_CHARS + 250 for c in chunks)


def test_duplicate_headings_get_distinct_ids():
    document = make_document("## 1. A\nx\n\n## 1. A\ny\n", SourceKind.POLICY)

    chunks = structure_chunks(document)

    assert [c.chunk_id for c in chunks] == ["doc#1-a", "doc#1-a-2"]


def test_document_without_headings_becomes_one_intro_chunk():
    document = make_document("Só texto corrido sem estrutura.\n", SourceKind.POLICY)

    chunks = structure_chunks(document)

    assert len(chunks) == 1
    assert chunks[0].section == INTRO_LABEL


def test_fixed_chunks_overlap_and_cover_the_text():
    words = " ".join(f"palavra{i}" for i in range(600))
    document = make_document(words, SourceKind.POLICY)

    chunks = fixed_chunks(document)

    assert len(chunks) > 3
    assert all(len(c.text) <= FIXED_SIZE_CHARS for c in chunks)
    for previous, current in zip(chunks, chunks[1:], strict=False):
        tail = previous.text[-FIXED_OVERLAP_CHARS // 2 :]
        assert tail in current.text  # the overlap carries context across the boundary
    assert chunks[0].text.startswith("palavra0")
    assert chunks[-1].text.endswith("palavra599")


def test_fixed_chunks_label_each_chunk_with_the_section_where_it_starts():
    document = make_document(POLICY_TEXT, SourceKind.POLICY)

    chunks = fixed_chunks(document, size=40, overlap=5)

    assert chunks[0].section == "Política"
    assert chunks[-1].section == "2. Frete"


def test_fixed_chunks_of_a_law_skip_the_preamble():
    document = make_document(LAW_TEXT, SourceKind.LAW)

    chunks = fixed_chunks(document)

    assert chunks[0].text.startswith("Art. 1º")
    assert chunks[0].section == "Art. 1"


def test_fixed_chunks_reject_overlap_not_smaller_than_size():
    document = make_document("abc", SourceKind.POLICY)

    with pytest.raises(ValueError, match="overlap"):
        fixed_chunks(document, size=10, overlap=10)


def test_chunk_documents_dispatches_on_strategy():
    documents = [make_document(POLICY_TEXT, SourceKind.POLICY)]

    structure = chunk_documents(documents, ChunkStrategy.STRUCTURE)
    fixed = chunk_documents(documents, ChunkStrategy.FIXED)

    assert structure[0].chunk_id.startswith("doc#política") or structure[0].chunk_id == "doc#politica"
    assert fixed[0].chunk_id == "doc#fixed-000"


def test_real_corpus_has_one_chunk_per_article_for_art_49(structure_chunks):
    art_49 = [c for c in structure_chunks if c.doc_id == "cdc" and c.section == "Art. 49"]

    assert len(art_49) == 1
    assert "7 dias" in art_49[0].text
    assert art_49[0].kind is SourceKind.LAW


def test_chunk_ids_are_unique_in_both_strategies(structure_chunks, fixed_chunks_all):
    assert len({c.chunk_id for c in structure_chunks}) == len(structure_chunks)
    assert len({c.chunk_id for c in fixed_chunks_all}) == len(fixed_chunks_all)
