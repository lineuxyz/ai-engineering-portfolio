"""Two chunking strategies, compared in the eval.

* ``fixed``: sliding window of characters with overlap, blind to document structure.
* ``structure``: one chunk per article (law) or per heading (policy, FAQ); an oversized
  section is split on line boundaries and keeps its section label.

Every chunk, whatever the strategy, carries the label of the section it starts in, so
retrieval can be scored against reference sections for both.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from vh_core.contracts import SourceKind

from vh_kb.models import Chunk, ChunkStrategy, Document
from vh_kb.textutil import slugify

FIXED_SIZE_CHARS = 800
FIXED_OVERLAP_CHARS = 120
STRUCTURE_MAX_CHARS = 1800
INTRO_LABEL = "Introdução"

ARTICLE_LINE = re.compile(r"^Art\.\s*(\d+)[º°o]?(?:-([A-Z]))?(?=[\s.])")
MARKDOWN_HEADING = re.compile(r"^#{1,4}\s+(\S.*?)\s*$")
# The dot after the number is mandatory: a PDF line wrap can start a line with "30 dias ...".
NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*\.\s+\S.{0,90})$")
HEADING_FORBIDDEN_ENDINGS = (".", ";", ",", ":")


@dataclass(frozen=True)
class Section:
    label: str
    start: int  # offset of the heading line in the document text
    body_start: int  # offset where the section text begins
    end: int


def _heading_label(line: str, kind: SourceKind) -> str | None:
    stripped = line.strip()
    if kind is SourceKind.LAW:
        match = ARTICLE_LINE.match(stripped)
        if not match:
            return None
        suffix = f"-{match.group(2)}" if match.group(2) else ""
        return f"Art. {match.group(1)}{suffix}"
    markdown = MARKDOWN_HEADING.match(stripped)
    if markdown:
        return markdown.group(1)
    numbered = NUMBERED_HEADING.match(stripped)
    if numbered and not stripped.endswith(HEADING_FORBIDDEN_ENDINGS):
        return numbered.group(1).rstrip(".")
    return None


def scan_sections(document: Document) -> list[Section]:
    """Locate section boundaries in ``document.text`` (offsets, no copying)."""
    marks: list[tuple[int, int, str]] = []  # (line start, line end, label)
    offset = 0
    for line in document.text.splitlines(keepends=True):
        label = _heading_label(line, document.kind)
        if label is not None:
            marks.append((offset, offset + len(line), label))
        offset += len(line)
    sections = []
    if document.kind is not SourceKind.LAW and marks and marks[0][0] > 0:
        if document.text[: marks[0][0]].strip():
            sections.append(Section(INTRO_LABEL, 0, 0, marks[0][0]))
    for index, (start, line_end, label) in enumerate(marks):
        end = marks[index + 1][0] if index + 1 < len(marks) else len(document.text)
        body_start = start if document.kind is SourceKind.LAW else line_end
        sections.append(Section(label, start, body_start, end))
    if not marks and document.text.strip():
        sections.append(Section(INTRO_LABEL, 0, 0, len(document.text)))
    return sections


def _split_oversized(text: str, max_chars: int) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    size = 0
    for line in text.splitlines():
        if current and size + len(line) + 1 > max_chars:
            parts.append("\n".join(current))
            current, size = [], 0
        current.append(line)
        size += len(line) + 1
    if current:
        parts.append("\n".join(current))
    return parts


def _unique_id(doc_id: str, key: str, seen: set[str]) -> str:
    candidate = f"{doc_id}#{key}"
    suffix = 2
    while candidate in seen:
        candidate = f"{doc_id}#{key}-{suffix}"
        suffix += 1
    seen.add(candidate)
    return candidate


def structure_chunks(document: Document) -> list[Chunk]:
    chunks: list[Chunk] = []
    seen: set[str] = set()
    for section in scan_sections(document):
        body = document.text[section.body_start : section.end].strip()
        if not body:
            continue
        parts = _split_oversized(body, STRUCTURE_MAX_CHARS)
        for part_number, part in enumerate(parts, start=1):
            key = slugify(section.label) + (f"-p{part_number}" if part_number > 1 else "")
            chunks.append(
                Chunk(
                    chunk_id=_unique_id(document.doc_id, key, seen),
                    doc_id=document.doc_id,
                    source=document.source,
                    section=section.label,
                    kind=document.kind,
                    valid_from=document.valid_from,
                    text=part.strip(),
                    ordinal=len(chunks),
                )
            )
    return chunks


def _window_end(text: str, start: int, size: int) -> int:
    end = min(start + size, len(text))
    if end == len(text):
        return end
    snapped = text.rfind(" ", start + size // 2, end)
    newline = text.rfind("\n", start + size // 2, end)
    cut = max(snapped, newline)
    return cut if cut > start else end


def _label_at(sections: list[Section], position: int) -> str:
    label = INTRO_LABEL
    for section in sections:
        if section.start > position:
            break
        label = section.label
    return label


def fixed_chunks(
    document: Document, size: int = FIXED_SIZE_CHARS, overlap: int = FIXED_OVERLAP_CHARS
) -> list[Chunk]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than size.")
    sections = scan_sections(document)
    text = document.text
    start = sections[0].start if sections and document.kind is SourceKind.LAW else 0
    chunks: list[Chunk] = []
    while start < len(text):
        end = _window_end(text, start, size)
        piece = text[start:end].strip()
        if piece:
            chunks.append(
                Chunk(
                    chunk_id=f"{document.doc_id}#fixed-{len(chunks):03d}",
                    doc_id=document.doc_id,
                    source=document.source,
                    section=_label_at(sections, start),
                    kind=document.kind,
                    valid_from=document.valid_from,
                    text=piece,
                    ordinal=len(chunks),
                )
            )
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def chunk_documents(documents: Iterable[Document], strategy: ChunkStrategy) -> list[Chunk]:
    chunker = structure_chunks if strategy is ChunkStrategy.STRUCTURE else fixed_chunks
    return [chunk for document in documents for chunk in chunker(document)]
