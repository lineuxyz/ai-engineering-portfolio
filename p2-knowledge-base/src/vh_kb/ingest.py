"""Command line ingestion: ``python -m vh_kb.ingest --strategy structure|fixed``.

Parses the corpus, chunks it with the chosen strategy, embeds the chunks and stores them
in Postgres (applying the P2 migration first). ``--dry-run`` only parses and chunks,
needing neither a database nor an embedding model.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import psycopg
from vh_core.db import apply_migrations, connect

from vh_kb.chunking import chunk_documents
from vh_kb.embeddings.base import Embedder
from vh_kb.ingestion.corpus import ManifestError, load_corpus
from vh_kb.ingestion.parsers import ParseError
from vh_kb.models import Chunk, ChunkStrategy
from vh_kb.settings import KBSettings, get_kb_settings
from vh_kb.store.pg import PgChunkStore


def embed_chunks(chunks: Sequence[Chunk], embedder: Embedder) -> list[list[float]]:
    return embedder.embed_documents([chunk.search_text for chunk in chunks])


def summarize(chunks: Sequence[Chunk]) -> str:
    per_doc = Counter(chunk.doc_id for chunk in chunks)
    lines = [f"  {doc_id}: {count} chunks" for doc_id, count in sorted(per_doc.items())]
    return "\n".join([f"{len(chunks)} chunks in {len(per_doc)} documents", *lines])


def parse_args(argv: Sequence[str] | None, defaults: KBSettings) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m vh_kb.ingest", description=__doc__)
    parser.add_argument(
        "--strategy",
        type=ChunkStrategy,
        choices=list(ChunkStrategy),
        default=defaults.strategy,
        help="chunking strategy (default: %(default)s)",
    )
    parser.add_argument("--corpus", type=Path, default=defaults.corpus_dir)
    parser.add_argument("--migrations", type=Path, default=defaults.migrations_dir)
    parser.add_argument("--embedder", choices=["local", "hash"], default=defaults.embedder)
    parser.add_argument("--dry-run", action="store_true", help="parse and chunk only")
    return parser.parse_args(argv)


def run(args: argparse.Namespace, settings: KBSettings) -> None:
    chunks = chunk_documents(load_corpus(args.corpus), args.strategy)
    print(f"strategy={args.strategy.value}: {summarize(chunks)}")
    if args.dry_run:
        return
    from vh_kb.wiring import build_embedder

    embedder = build_embedder(settings.model_copy(update={"embedder": args.embedder}))
    embeddings = embed_chunks(chunks, embedder)
    with connect() as connection:
        apply_migrations(connection, extra_dirs=[args.migrations])
        PgChunkStore(connection, args.strategy).replace_all(chunks, embeddings)
    print(f"stored {len(chunks)} chunks (strategy={args.strategy.value})")


def main(argv: Sequence[str] | None = None) -> int:
    settings = get_kb_settings()
    args = parse_args(argv, settings)
    try:
        run(args, settings)
    except (ManifestError, ParseError, FileNotFoundError, RuntimeError, psycopg.Error) as exc:
        print(f"ingestion failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
