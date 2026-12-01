"""Code-level enforcement of citations: the model's word is never enough."""

from __future__ import annotations

import html
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from vh_core.contracts import Citation, SourceKind

from vh_kb.answering.schema import UsedChunk
from vh_kb.models import Chunk

# A quote shorter than this proves nothing (a stopword is a "substring" of everything).
MIN_QUOTE_CHARS = 12
MAX_CITATIONS = 5
KIND_ORDER = {SourceKind.LAW: 0, SourceKind.POLICY: 1, SourceKind.FAQ: 2}


@dataclass(frozen=True)
class VerificationStats:
    quotes_total: int
    quotes_valid: int


def locate_quote(quote: str, chunk_text: str) -> str | None:
    """Return the exact slice of ``chunk_text`` the quote matches, or None.

    Matching is verbatim except that any run of whitespace in the quote may stand for any
    run of whitespace in the chunk (line wraps in PDFs, collapsed newlines).
    """
    for candidate in dict.fromkeys((quote, html.unescape(quote))):
        words = candidate.split()
        if len(candidate.strip()) < MIN_QUOTE_CHARS:
            continue
        pattern = r"\s+".join(re.escape(word) for word in words)
        match = re.search(pattern, chunk_text)
        if match:
            return match.group(0)
    return None


def verify_citations(
    used: Sequence[UsedChunk], chunks_by_id: Mapping[str, Chunk]
) -> tuple[list[Citation], VerificationStats]:
    """Keep only citations whose chunk was retrieved and whose quote is verbatim in it.

    Law comes first, so the answer's pointer to the statute is the first citation.
    """
    citations: list[Citation] = []
    seen: set[tuple[str, str]] = set()
    for item in used:
        chunk = chunks_by_id.get(item.chunk_id)
        exact = locate_quote(item.quote, chunk.text) if chunk else None
        if chunk is None or exact is None or (chunk.chunk_id, exact) in seen:
            continue
        seen.add((chunk.chunk_id, exact))
        citations.append(
            Citation(
                chunk_id=chunk.chunk_id,
                source=chunk.source,
                section=chunk.section,
                kind=chunk.kind,
                quote=exact,
            )
        )
    citations.sort(key=lambda citation: KIND_ORDER[citation.kind])
    stats = VerificationStats(quotes_total=len(used), quotes_valid=len(citations))
    return citations[:MAX_CITATIONS], stats


def conflict_note_is_supported(note: str | None, citations: Sequence[Citation]) -> bool:
    """A law-vs-policy note needs both sides cited, otherwise it cannot be checked."""
    if not note or not note.strip():
        return False
    kinds = {citation.kind for citation in citations}
    return SourceKind.LAW in kinds and bool(kinds & {SourceKind.POLICY, SourceKind.FAQ})
