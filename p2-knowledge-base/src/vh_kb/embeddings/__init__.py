"""Embedders behind one protocol: a deterministic one for tests, a local model for real use."""

from vh_kb.embeddings.base import EMBEDDING_DIMENSION, Embedder
from vh_kb.embeddings.hash import HashEmbedder

__all__ = ["EMBEDDING_DIMENSION", "Embedder", "HashEmbedder"]
