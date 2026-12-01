"""Answer a question: retrieve, call the LLM once, then enforce the rules in code."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from vh_core.contracts import AskRequest, AskResponse
from vh_core.llm.base import LLMClient, LLMOutputError, LLMResult

from vh_kb.answering.prompt import SYSTEM_PROMPT, build_user_message
from vh_kb.answering.schema import LLMAnswer
from vh_kb.answering.verify import (
    VerificationStats,
    conflict_note_is_supported,
    verify_citations,
)
from vh_kb.models import Chunk, Hit
from vh_kb.retrieval.retriever import NAMED_CONFIGS, RetrievalConfig, Retriever

logger = logging.getLogger(__name__)

ABSTAIN_MESSAGE = (
    "Não encontrei base na legislação ou nas políticas da loja para responder a esta pergunta."
)
# Calibrated for intfloat/multilingual-e5-small (cosine scores are compressed into ~0.83-0.95
# for that model); a different model needs its own value. See docs/adr/0004-relevance-threshold.md.
DEFAULT_MIN_VECTOR_SCORE = 0.85
MS_PER_SECOND = 1000.0
MAX_ANSWER_TOKENS = 1500

REASON_NO_CONTEXT = "no_relevant_context"
REASON_MODEL_ABSTAINED = "model_abstained"
REASON_NO_VALID_CITATION = "no_valid_citation"
REASON_EMPTY_ANSWER = "empty_answer"


@dataclass(frozen=True)
class AnswerConfig:
    model: str
    retrieval: RetrievalConfig = field(default_factory=lambda: NAMED_CONFIGS["hybrid+rerank"])
    min_vector_score: float = DEFAULT_MIN_VECTOR_SCORE


@dataclass(frozen=True)
class Diagnostics:
    """Per-question measurements for the eval; never returned over HTTP."""

    retrieved_ids: tuple[str, ...]
    latency_ms: float
    cost_usd: float = 0.0
    llm_calls: int = 0
    retried: bool = False
    quotes_total: int = 0
    quotes_valid: int = 0
    abstain_reason: str | None = None


@dataclass(frozen=True)
class AnswerOutcome:
    response: AskResponse
    diagnostics: Diagnostics


def _abstain() -> AskResponse:
    return AskResponse(answer=ABSTAIN_MESSAGE, citations=[], abstained=True, conflict_note=None)


class AnswerService:
    def __init__(self, retriever: Retriever, llm: LLMClient, config: AnswerConfig) -> None:
        self._retriever = retriever
        self._llm = llm
        self._config = config

    def ask(self, request: AskRequest) -> AskResponse:
        return self.answer_with_diagnostics(request).response

    def answer_with_diagnostics(self, request: AskRequest) -> AnswerOutcome:
        started = time.perf_counter()
        result = self._retriever.retrieve(request.question, self._config.retrieval, request.kinds)
        retrieved_ids = tuple(hit.chunk.chunk_id for hit in result.hits)
        if not result.has_relevant(self._config.min_vector_score):
            return _outcome(started, retrieved_ids, _abstain(), abstain_reason=REASON_NO_CONTEXT)
        parsed, cost = self._ask_model(request.question, result.hits)
        call = {"cost_usd": cost, "llm_calls": 1}
        if parsed.abstain:
            return _outcome(
                started, retrieved_ids, _abstain(), abstain_reason=REASON_MODEL_ABSTAINED, **call
            )
        chunks_by_id = {hit.chunk.chunk_id: hit.chunk for hit in result.hits}
        response, reason, stats = _enforce(parsed, chunks_by_id)
        if reason == REASON_NO_VALID_CITATION:
            logger.info("retrying once: the answer had no verifiable quote")
            retry_parsed, retry_cost = self._ask_model(request.question, result.hits, retry=True)
            call = {"cost_usd": cost + retry_cost, "llm_calls": 2, "retried": True}
            if retry_parsed.abstain:
                no_quotes = VerificationStats(quotes_total=0, quotes_valid=0)
                response, reason, stats = _abstain(), REASON_MODEL_ABSTAINED, no_quotes
            else:
                response, reason, stats = _enforce(retry_parsed, chunks_by_id)
        fields = {
            "quotes_total": stats.quotes_total,
            "quotes_valid": stats.quotes_valid,
            "abstain_reason": reason,
            **call,
        }
        return _outcome(started, retrieved_ids, response, **fields)

    def _ask_model(
        self, question: str, hits: Sequence[Hit], *, retry: bool = False
    ) -> tuple[LLMAnswer, float]:
        llm_result = self._call_llm(question, hits, retry=retry)
        parsed = llm_result.parsed
        if not isinstance(parsed, LLMAnswer):
            raise LLMOutputError("The model returned no structured answer.")
        return parsed, llm_result.cost_usd

    def _call_llm(self, question: str, hits: Sequence[Hit], *, retry: bool = False) -> LLMResult:
        return self._llm.complete(
            model=self._config.model,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_user_message(question, hits, retry=retry)}],
            schema=LLMAnswer,
            max_tokens=MAX_ANSWER_TOKENS,
        )


def _outcome(
    started: float, retrieved_ids: tuple[str, ...], response: AskResponse, **fields: Any
) -> AnswerOutcome:
    elapsed = (time.perf_counter() - started) * MS_PER_SECOND
    return AnswerOutcome(response, Diagnostics(retrieved_ids, latency_ms=elapsed, **fields))


def _enforce(
    parsed: LLMAnswer, chunks_by_id: Mapping[str, Chunk]
) -> tuple[AskResponse, str | None, VerificationStats]:
    """Apply the rules the model cannot be trusted with: verbatim quotes, law-vs-policy note."""
    citations, stats = verify_citations(parsed.used, chunks_by_id)
    if not citations:
        logger.info("abstaining: no verifiable citation (%d quotes)", stats.quotes_total)
        return _abstain(), REASON_NO_VALID_CITATION, stats
    if not parsed.answer.strip():
        return _abstain(), REASON_EMPTY_ANSWER, stats
    supported = conflict_note_is_supported(parsed.conflict_note, citations)
    if parsed.conflict_note and not supported:
        logger.warning("dropped conflict_note: law and policy were not both cited")
    response = AskResponse(
        answer=parsed.answer.strip(),
        citations=citations,
        abstained=False,
        conflict_note=parsed.conflict_note.strip() if supported and parsed.conflict_note else None,
    )
    return response, None, stats
