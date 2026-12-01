from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from vh_core.contracts import SourceKind

from vh_kb.chunking import chunk_documents
from vh_kb.embeddings.hash import HashEmbedder
from vh_kb.ingestion.corpus import load_corpus
from vh_kb.models import Chunk, ChunkStrategy, Document
from vh_kb.retrieval.retriever import Retriever
from vh_kb.store.memory import InMemoryChunkStore

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = PROJECT_ROOT / "corpus"
DATASET_PATH = PROJECT_ROOT / "evals" / "datasets" / "questions.jsonl"
VALID_FROM = date(2025, 1, 1)


def make_chunk(
    chunk_id: str = "doc#a",
    text: str = "texto de exemplo",
    kind: SourceKind = SourceKind.POLICY,
    section: str = "1. Seção",
    source: str = "Fonte",
) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        doc_id=chunk_id.split("#")[0],
        source=source,
        section=section,
        kind=kind,
        valid_from=VALID_FROM,
        text=text,
        ordinal=0,
    )


def make_document(text: str, kind: SourceKind, doc_id: str = "doc") -> Document:
    return Document(
        doc_id=doc_id, source="Fonte", kind=kind, valid_from=VALID_FROM, text=text, path="x"
    )


@pytest.fixture(scope="session")
def documents() -> list[Document]:
    return load_corpus(CORPUS_DIR)


@pytest.fixture(scope="session")
def structure_chunks(documents) -> list[Chunk]:
    return chunk_documents(documents, ChunkStrategy.STRUCTURE)


@pytest.fixture(scope="session")
def fixed_chunks_all(documents) -> list[Chunk]:
    return chunk_documents(documents, ChunkStrategy.FIXED)


@pytest.fixture
def hash_retriever(structure_chunks) -> Retriever:
    embedder = HashEmbedder()
    store = InMemoryChunkStore()
    store.replace_all(
        structure_chunks, embedder.embed_documents([c.search_text for c in structure_chunks])
    )
    return Retriever(store, embedder)
