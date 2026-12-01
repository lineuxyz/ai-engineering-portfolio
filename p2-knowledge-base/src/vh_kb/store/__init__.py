"""Chunk storage behind a protocol: Postgres for real use, in-memory for tests and smoke runs."""

from vh_kb.store.base import ChunkStore
from vh_kb.store.memory import InMemoryChunkStore

__all__ = ["ChunkStore", "InMemoryChunkStore"]
