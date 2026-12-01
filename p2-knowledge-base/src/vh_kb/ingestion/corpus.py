"""Loads the corpus described by ``manifest.json`` into ``Document`` objects."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError
from vh_core.contracts import SourceKind

from vh_kb.ingestion.parsers import parse_file
from vh_kb.models import Document

MANIFEST_NAME = "manifest.json"


class ManifestError(Exception):
    """The manifest is missing, malformed or points at a bad entry."""


class ManifestEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: str
    path: str
    source: str
    kind: SourceKind
    valid_from: date


def read_manifest(corpus_dir: Path) -> list[ManifestEntry]:
    manifest_path = corpus_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        raise ManifestError(f"Manifest not found: {manifest_path}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = [ManifestEntry.model_validate(item) for item in raw]
    except (json.JSONDecodeError, ValidationError, TypeError) as exc:
        raise ManifestError(f"Invalid manifest {manifest_path}: {exc}") from exc
    ids = [entry.doc_id for entry in entries]
    if len(set(ids)) != len(ids):
        raise ManifestError(f"Duplicate doc_id in {manifest_path}.")
    return entries


def load_corpus(corpus_dir: Path) -> list[Document]:
    """Parse every manifest entry. Fails loudly: a half-loaded corpus gives wrong answers."""
    documents = []
    for entry in read_manifest(corpus_dir):
        text = parse_file(corpus_dir / entry.path)
        documents.append(
            Document(
                doc_id=entry.doc_id,
                source=entry.source,
                kind=entry.kind,
                valid_from=entry.valid_from,
                text=text,
                path=entry.path,
            )
        )
    return documents
