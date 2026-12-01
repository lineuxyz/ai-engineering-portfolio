from __future__ import annotations

from pathlib import Path

import pytest

from vh_kb.ingestion.parsers import ParseError, UnsupportedFormatError, parse_file


def test_markdown_and_text_files_are_read_as_is(tmp_path: Path):
    # Arrange
    markdown = tmp_path / "a.md"
    markdown.write_text("# Título\n\n\n\n## 1. Seção\ncorpo\n", encoding="utf-8")

    # Act
    text = parse_file(markdown)

    # Assert
    assert text == "# Título\n\n## 1. Seção\ncorpo\n"


def test_html_headings_become_markdown_headings_and_scripts_are_dropped(tmp_path: Path):
    # Arrange
    page = tmp_path / "a.html"
    page.write_text(
        "<html><head><title>x</title></head><body><script>alert(1)</script>"
        "<h1>Título</h1><h2>1. Seção</h2><p>Primeiro   parágrafo.</p>"
        "<ul><li>item um</li></ul></body></html>",
        encoding="utf-8",
    )

    # Act
    text = parse_file(page)

    # Assert
    assert "# Título" in text
    assert "## 1. Seção" in text
    assert "Primeiro parágrafo." in text
    assert "- item um" in text
    assert "alert" not in text


def test_docx_heading_styles_become_markdown_headings(tmp_path: Path):
    # Arrange
    from docx import Document

    document = Document()
    document.add_heading("Política", level=0)
    document.add_heading("1. Prazo", level=2)
    document.add_paragraph("Texto do prazo.")
    document.add_paragraph("   ")
    path = tmp_path / "a.docx"
    document.save(str(path))

    # Act
    text = parse_file(path)

    # Assert
    assert text.splitlines()[0] == "# Política"
    assert "## 1. Prazo" in text
    assert "Texto do prazo." in text


def test_pdf_text_is_extracted_with_accents(tmp_path: Path):
    # Arrange
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(0, 10, "1. Devolução em até 7 dias")
    path = tmp_path / "a.pdf"
    pdf.output(str(path))

    # Act
    text = parse_file(path)

    # Assert
    assert "1. Devolução em até 7 dias" in text


def test_unsupported_extension_raises_a_specific_error(tmp_path: Path):
    path = tmp_path / "a.xyz"
    path.write_text("x")

    with pytest.raises(UnsupportedFormatError):
        parse_file(path)


def test_missing_file_raises_file_not_found(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        parse_file(tmp_path / "missing.md")


def test_empty_file_is_an_error_not_an_empty_document(tmp_path: Path):
    path = tmp_path / "empty.txt"
    path.write_text("  \n")

    with pytest.raises(ParseError, match="no text"):
        parse_file(path)


def test_corrupt_pdf_is_wrapped_in_parse_error(tmp_path: Path):
    path = tmp_path / "bad.pdf"
    path.write_bytes(b"this is not a pdf")

    with pytest.raises(ParseError, match="Could not parse"):
        parse_file(path)
