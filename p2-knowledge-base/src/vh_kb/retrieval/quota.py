"""Source-kind quota for the final top-k (ADR 0005)."""

from __future__ import annotations

from collections.abc import Sequence

from vh_core.contracts import SourceKind

from vh_kb.models import Hit


def enforce_kind_quota(
    ranked: Sequence[Hit], top_k: int, kind: SourceKind, minimum: int
) -> list[Hit]:
    """Return ``ranked[:top_k]`` with at least ``minimum`` hits of ``kind`` when available.

    Missing hits of ``kind`` are taken from below the cut, best ranked first, and replace the
    lowest-ranked hits of other kinds. Hits keep their relative order; nothing is mutated. If
    ``ranked`` holds fewer than ``minimum`` hits of ``kind`` the quota is met as far as it can be.
    """
    head = list(ranked[:top_k])
    missing = minimum - sum(1 for hit in head if hit.chunk.kind is kind)
    if missing <= 0:
        return head
    promoted = [hit for hit in ranked[top_k:] if hit.chunk.kind is kind][:missing]
    if not promoted:
        return head
    droppable = [i for i in range(len(head) - 1, -1, -1) if head[i].chunk.kind is not kind]
    dropped = set(droppable[: len(promoted)])
    kept = [hit for i, hit in enumerate(head) if i not in dropped]
    return kept + promoted
