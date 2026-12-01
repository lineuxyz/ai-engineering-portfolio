"""Parsers that turn PDF, DOCX, HTML, markdown and plain text into one text format.

Headings come out as markdown-style ``## Title`` lines when the format exposes them
(HTML, DOCX, markdown). PDF and plain text keep their own lines; the structure-aware
chunker also recognises numbered heading lines such as ``1. Prazo para troca``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from bs4 import BeautifulSoup

HEADING_TAGS = ("h1", "h2", "h3", "h4")
BLOCK_TAGS = ("p", "li", "td", "th", *HEADING_TAGS)
BLANK_RUN = re.compile(r"\n{3,}")


class ParseError(Exception):
    """A file exists but its content could not be read."""


class UnsupportedFormatError(ParseError):
    """No parser is registered for this file extension."""


def _tidy(text: str) -> str:
    return BLANK_RUN.sub("\n\n", text.replace("\r\n", "\n")).strip() + "\n"


def parse_text(path: Path) -> str:
    return _tidy(path.read_text(encoding="utf-8"))


def parse_html(path: Path) -> str:
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    lines: list[str] = []
    for element in soup.find_all(BLOCK_TAGS):
        text = " ".join(element.get_text(" ").split())
        if not text:
            continue
        if element.name in HEADING_TAGS:
            lines.append(f"\n{'#' * int(element.name[1])} {text}")
        elif element.name == "li":
            lines.append(f"- {text}")
        else:
            lines.append(text)
    return _tidy("\n".join(lines))


def _docx_heading_level(style_name: str) -> int:
    """0 for body text, 1 for Title, N for 'Heading N'."""
    lowered = style_name.lower()
    if lowered == "title":
        return 1
    match = re.fullmatch(r"heading (\d)", lowered)
    return int(match.group(1)) if match else 0


def parse_docx(path: Path) -> str:
    from docx import Document as DocxDocument

    document = DocxDocument(str(path))
    lines: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name or "") if paragraph.style is not None else ""
        level = _docx_heading_level(style)
        if level:
            lines.append(f"\n{'#' * level} {text}")
        else:
            lines.append(text)
    return _tidy("\n".join(lines))


def parse_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    return _tidy("\n".join(page for page in pages if page))


PARSERS: dict[str, Callable[[Path], str]] = {
    ".md": parse_text,
    ".txt": parse_text,
    ".html": parse_html,
    ".htm": parse_html,
    ".docx": parse_docx,
    ".pdf": parse_pdf,
}


def parse_file(path: Path) -> str:
    """Read ``path`` with the parser for its extension; raises instead of returning empty text."""
    parser = PARSERS.get(path.suffix.lower())
    if parser is None:
        raise UnsupportedFormatError(f"No parser for '{path.suffix}' ({path}).")
    if not path.is_file():
        raise FileNotFoundError(f"Corpus file not found: {path}")
    try:
        text = parser(path)
    except ParseError:
        raise
    except Exception as exc:  # noqa: BLE001 - parser libraries raise many unrelated types
        raise ParseError(f"Could not parse {path}: {type(exc).__name__}: {exc}") from exc
    if not text.strip():
        raise ParseError(f"{path} produced no text.")
    return text
