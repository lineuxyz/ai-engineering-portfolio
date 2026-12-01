"""Eval logic: dataset, relevance, retrieval and answer metrics, result rows.

``evals/run_eval.py`` is a thin command line over this module so the logic is tested.
Relevance is judged against the reference *section* (the unit a human would cite): a chunk
is relevant when it comes from the reference source and carries the reference section label
or contains the reference quote, or when it matches one of the question's alternative
sections (for example the FAQ entry that repeats a policy rule).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vh_core.contracts import AskRequest
from vh_core.evals.metrics import recall_at_k
from vh_core.evals.report import markdown_table
from vh_core.evals.runner import EvalRun, Prediction, load_jsonl, run_eval

from vh_kb.answering.service import AnswerService
from vh_kb.answering.verify import locate_quote
from vh_kb.models import Chunk
from vh_kb.retrieval.retriever import RetrievalConfig, Retriever

RECALL_K = 5
NOT_RUN = "not run yet"
UNANSWERABLE_CATEGORY = "unanswerable"


@dataclass(frozen=True)
class Reference:
    doc_id: str
    source: str
    section: str
    quote: str


@dataclass(frozen=True)
class SectionRef:
    source: str
    section: str


@dataclass(frozen=True)
class EvalQuestion:
    id: str
    question: str
    answerable: bool
    reference_answer: str | None
    reference: Reference | None
    alt_sections: tuple[SectionRef, ...]
    expects_conflict: bool
    conflict_id: str | None
    category: str


def parse_question(row: dict[str, Any]) -> EvalQuestion:
    try:
        reference = Reference(**row["reference"]) if row["reference"] else None
        question = EvalQuestion(
            id=row["id"],
            question=row["question"],
            answerable=row["answerable"],
            reference_answer=row["reference_answer"],
            reference=reference,
            alt_sections=tuple(SectionRef(**item) for item in row.get("alt_sections", [])),
            expects_conflict=row["expects_conflict"],
            conflict_id=row.get("conflict_id"),
            category=row["category"],
        )
    except (KeyError, TypeError) as exc:
        raise ValueError(f"Malformed dataset row {row.get('id', '?')}: {exc!r}") from exc
    if question.answerable != (reference is not None):
        raise ValueError(
            f"{question.id}: answerable rows need a reference, others must not have one."
        )
    return question


def load_questions(path: Path) -> list[EvalQuestion]:
    return [parse_question(row) for row in load_jsonl(path)]


def is_relevant(question: EvalQuestion, chunk: Chunk) -> bool:
    reference = question.reference
    if reference is None:
        return False
    if chunk.source == reference.source and (
        chunk.section == reference.section or locate_quote(reference.quote, chunk.text)
    ):
        return True
    return any(
        chunk.source == alt.source and chunk.section == alt.section
        for alt in question.alt_sections
    )


def relevant_chunk_ids(question: EvalQuestion, chunks: Sequence[Chunk]) -> set[str]:
    return {chunk.chunk_id for chunk in chunks if is_relevant(question, chunk)}


@dataclass(frozen=True)
class SystemRow:
    """One line of the evolution table. ``None`` means the metric was not measured."""

    chunking: str
    config: str
    questions: int
    errors: int
    recall_at_5: float | None = None
    correct_abstention: float | None = None
    false_abstention: float | None = None
    citation_validity: float | None = None
    conflict_flag_rate: float | None = None
    cost_per_1000_usd: float | None = None
    p50_ms: float | None = None
    p95_ms: float | None = None


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def evaluate_retrieval(
    retriever: Retriever,
    chunks: Sequence[Chunk],
    questions: Sequence[EvalQuestion],
    config: RetrievalConfig,
    chunking: str,
    config_name: str,
) -> tuple[SystemRow, EvalRun]:
    by_id = {question.id: question for question in questions}

    def predict(case: dict[str, Any]) -> Prediction:
        question = by_id[case["id"]]
        result = retriever.retrieve(question.question, config)
        return Prediction(output=[hit.chunk.chunk_id for hit in result.hits])

    run = run_eval(f"{chunking}/{config_name}", [{"id": q.id} for q in questions], predict)
    retrieved = [output or [] for output in run.outputs()]
    relevant = [relevant_chunk_ids(question, chunks) for question in questions]
    row = SystemRow(
        chunking=chunking,
        config=config_name,
        questions=len(questions),
        errors=run.errors,
        recall_at_5=recall_at_k(relevant, retrieved, RECALL_K),
        p50_ms=run.latency_ms(50),
        p95_ms=run.latency_ms(95),
    )
    return row, run


def _citation_counts(run: EvalRun) -> tuple[int, int]:
    total = sum(r.meta.get("quotes_total", 0) for r in run.results)
    valid = sum(r.meta.get("quotes_valid", 0) for r in run.results)
    return valid, total


def evaluate_answers(
    service: AnswerService,
    questions: Sequence[EvalQuestion],
    chunking: str,
    config_name: str,
) -> tuple[SystemRow, EvalRun]:
    by_id = {question.id: question for question in questions}

    def predict(case: dict[str, Any]) -> Prediction:
        question = by_id[case["id"]]
        outcome = service.answer_with_diagnostics(AskRequest(question=question.question))
        diagnostics = outcome.diagnostics
        output = {
            "abstained": outcome.response.abstained,
            "conflict": outcome.response.conflict_note is not None,
        }
        meta = {
            "quotes_total": diagnostics.quotes_total,
            "quotes_valid": diagnostics.quotes_valid,
            "abstain_reason": diagnostics.abstain_reason,
            "llm_calls": diagnostics.llm_calls,
            "retried": diagnostics.retried,
        }
        return Prediction(output, diagnostics.cost_usd, diagnostics.latency_ms, meta)

    run = run_eval(f"{chunking}/{config_name}", [{"id": q.id} for q in questions], predict)
    results = {r.case_id: r for r in run.results if r.output is not None}
    unanswerable = [q for q in questions if not q.answerable and q.id in results]
    answerable = [q for q in questions if q.answerable and q.id in results]
    conflicts = [q for q in answerable if q.expects_conflict]
    valid, total = _citation_counts(run)
    row = SystemRow(
        chunking=chunking,
        config=config_name,
        questions=len(questions),
        errors=run.errors,
        correct_abstention=_ratio(
            sum(1 for q in unanswerable if results[q.id].output["abstained"]), len(unanswerable)
        ),
        false_abstention=_ratio(
            sum(1 for q in answerable if results[q.id].output["abstained"]), len(answerable)
        ),
        citation_validity=_ratio(valid, total),
        conflict_flag_rate=_ratio(
            sum(1 for q in conflicts if results[q.id].output["conflict"]), len(conflicts)
        ),
        cost_per_1000_usd=run.cost_per_1000_usd,
        p50_ms=run.latency_ms(50),
        p95_ms=run.latency_ms(95),
    )
    return row, run


def merge_rows(retrieval: SystemRow, answers: SystemRow | None) -> SystemRow:
    """Combine the retrieval row and the answer row of the same system into one table line."""
    if answers is None:
        return retrieval
    return SystemRow(
        chunking=retrieval.chunking,
        config=retrieval.config,
        questions=retrieval.questions,
        errors=retrieval.errors + answers.errors,
        recall_at_5=retrieval.recall_at_5,
        correct_abstention=answers.correct_abstention,
        false_abstention=answers.false_abstention,
        citation_validity=answers.citation_validity,
        conflict_flag_rate=answers.conflict_flag_rate,
        cost_per_1000_usd=answers.cost_per_1000_usd,
        p50_ms=answers.p50_ms,
        p95_ms=answers.p95_ms,
    )


TABLE_HEADERS = (
    "Chunking",
    "Retrieval",
    "recall@5",
    "correct abstention",
    "false abstention",
    "citation validity",
    "conflict flagged",
    "cost / 1000 q (USD)",
    "p50 ms",
    "p95 ms",
)


def _cell(value: float | None) -> float | str:
    return NOT_RUN if value is None else value


def results_table(rows: Sequence[SystemRow]) -> str:
    body = [
        (
            row.chunking,
            row.config,
            _cell(row.recall_at_5),
            _cell(row.correct_abstention),
            _cell(row.false_abstention),
            _cell(row.citation_validity),
            _cell(row.conflict_flag_rate),
            _cell(row.cost_per_1000_usd),
            _cell(row.p50_ms),
            _cell(row.p95_ms),
        )
        for row in rows
    ]
    return markdown_table(TABLE_HEADERS, body)
