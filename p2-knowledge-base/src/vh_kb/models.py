"""Frozen data objects shared by ingestion, storage, retrieval and answering."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from vh_core.contracts import SourceKind


class ChunkStrategy(StrEnum):
    STRUCTURE = "structure"
    FIXED = "fixed"


@dataclass(frozen=True)
class Document:
    """One source file after parsing, with the metadata every chunk inherits."""

    doc_id: str
    source: str
    kind: SourceKind
    valid_from: date
    text: str
    path: str = ""


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    source: str
    section: str
    kind: SourceKind
    valid_from: date
    text: str
    ordinal: int

    @property
    def search_text(self) -> str:
        """What gets embedded and full-text indexed: the label helps queries such as 'art. 49'."""
        return f"{self.source} {self.section}\n{self.text}"


@dataclass(frozen=True)
class Hit:
    """A retrieved chunk with the signals that produced it."""

    chunk: Chunk
    score: float
    vector_score: float | None = None
    keyword_score: float | None = None
