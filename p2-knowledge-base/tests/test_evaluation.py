from __future__ import annotations

import re

import pytest
from vh_core.llm.fake import FakeLLM

from tests.conftest import DATASET_PATH, make_chunk
from vh_kb.answering.schema import LLMAnswer, UsedChunk
from vh_kb.answering.service import AnswerConfig, AnswerService
from vh_kb.evaluation import (
    NOT_RUN,
    EvalQuestion,
    Reference,
    SectionRef,
    SystemRow,
    evaluate_answers,
    evaluate_retrieval,
    is_relevant,
    load_questions,
    merge_rows,
    parse_question,
    results_table,
)
from vh_kb.retrieval.retriever import NAMED_CONFIGS


def _question(**overrides) -> EvalQuestion:
    base = {
        "id": "q1",
        "question": "Qual o prazo de arrependimento?",
        "answerable": True,
        "reference_answer": "7 dias",
        "reference": Reference("cdc", "CDC", "Art. 49", "no prazo de 7 dias"),
        "alt_sections": (),
        "expects_conflict": False,
        "conflict_id": None,
        "category": "law",
    }
    return EvalQuestion(**(base | overrides))


def test_chunk_is_relevant_by_section_label_even_without_the_quote():
    chunk = make_chunk("cdc#art-49", "texto qualquer", section="Art. 49", source="CDC")

    assert is_relevant(_question(), chunk)


def test_chunk_is_relevant_by_quote_even_with_a_different_section_label():
    chunk = make_chunk("cdc#fixed-001", "...no prazo de 7 dias...", section="Art. 48", source="CDC")

    assert is_relevant(_question(), chunk)


def test_chunk_from_another_source_is_not_relevant_even_with_the_same_label():
    chunk = make_chunk("x#1", "no prazo de 7 dias", section="Art. 49", source="Outra fonte")

    assert not is_relevant(_question(), chunk)


def test_alternative_sections_count_as_relevant():
    question = _question(alt_sections=(SectionRef("FAQ", "4. Estorno"),))
    chunk = make_chunk("faq#4", "texto", section="4. Estorno", source="FAQ")

    assert is_relevant(question, chunk)


def test_unanswerable_question_has_no_relevant_chunk():
    question = _question(answerable=False, reference=None, reference_answer=None)

    assert not is_relevant(question, make_chunk(source="CDC", section="Art. 49"))


def test_parse_question_rejects_rows_whose_answerable_flag_contradicts_the_reference():
    row = {
        "id": "q9", "question": "pergunta válida", "answerable": True, "reference_answer": None,
        "reference": None, "expects_conflict": False, "category": "law",
    }

    with pytest.raises(ValueError, match="q9"):
        parse_question(row)


def test_parse_question_reports_missing_fields_with_the_row_id():
    with pytest.raises(ValueError, match="Malformed dataset row q8"):
        parse_question({"id": "q8"})


def test_retrieval_evaluation_reports_recall_and_latency_with_the_hash_embedder(
    hash_retriever, structure_chunks
):
    questions = load_questions(DATASET_PATH)

    row, run = evaluate_retrieval(
        hash_retriever, structure_chunks, questions, NAMED_CONFIGS["hybrid"], "structure", "hybrid"
    )

    assert row.questions == 60 and row.errors == 0
    assert 0.0 < row.recall_at_5 <= 1.0
    assert row.p95_ms >= row.p50_ms > 0
    assert len(run.results) == 60
    assert row.correct_abstention is None  # not measured at the retrieval stage


def test_answer_evaluation_measures_abstention_citations_conflicts_and_cost(hash_retriever):
    questions = [
        _question(id="a1", question="prazo para desistir da compra pela internet"),
        _question(id="a2", question="prazo para desistir da compra pela internet",
                  expects_conflict=True, conflict_id="C1"),
        _question(id="u1", question="horário de funcionamento da central", answerable=False,
                  reference=None, reference_answer=None, category="unanswerable"),
    ]

    def handler(request):
        content = request["messages"][0]["content"]
        if "horário" in content:
            return LLMAnswer(answer="Não sei.", used=[], abstain=True)
        chunk_id, text = re.search(
            r'<trecho id="([^"]+)"[^>]*>\n(.*?)\n</trecho>', content, re.DOTALL
        ).groups()
        quote = text[:40]
        return LLMAnswer(
            answer="Resposta.",
            used=[UsedChunk(chunk_id=chunk_id, quote=quote), UsedChunk(chunk_id=chunk_id, quote="inventada que não existe")],
            abstain=False,
        )

    service = AnswerService(
        hash_retriever, FakeLLM(handler=handler), AnswerConfig(model="fake", min_vector_score=0.0,
                                                               retrieval=NAMED_CONFIGS["hybrid"])
    )

    row, run = evaluate_answers(service, questions, "structure", "hybrid")

    assert row.correct_abstention == 1.0
    assert row.false_abstention == 0.0
    assert row.citation_validity == pytest.approx(0.5)  # one real quote, one fabricated, per answer
    assert row.conflict_flag_rate == 0.0  # the model never set a conflict note
    assert row.cost_per_1000_usd == 0.0 and row.errors == 0
    assert len(run.results) == 3


def test_a_failing_case_is_counted_and_does_not_abort_the_run(hash_retriever):
    def handler(_request):
        raise RuntimeError("provider down")

    service = AnswerService(
        hash_retriever, FakeLLM(handler=handler),
        AnswerConfig(model="fake", min_vector_score=0.0, retrieval=NAMED_CONFIGS["hybrid"]),
    )

    row, _ = evaluate_answers(service, [_question(question="prazo para desistir")], "s", "c")

    assert row.errors == 1
    assert row.false_abstention is None


def test_merge_rows_combines_retrieval_and_answer_metrics():
    retrieval = SystemRow("structure", "hybrid", 60, 0, recall_at_5=0.9, p50_ms=1.0, p95_ms=2.0)
    answers = SystemRow("structure", "hybrid", 60, 1, correct_abstention=1.0, cost_per_1000_usd=3.0,
                        p50_ms=900.0, p95_ms=1500.0)

    merged = merge_rows(retrieval, answers)

    assert merged.recall_at_5 == 0.9 and merged.correct_abstention == 1.0
    assert merged.errors == 1 and merged.p95_ms == 1500.0
    assert merge_rows(retrieval, None) is retrieval


def test_results_table_marks_unmeasured_metrics_as_not_run():
    table = results_table([SystemRow("fixed", "vector", 60, 0, recall_at_5=0.5)])

    lines = table.splitlines()
    assert lines[0].startswith("| Chunking | Retrieval | recall@5")
    assert "fixed" in lines[2] and "0.500" in lines[2]
    assert lines[2].count(NOT_RUN) == 7  # the seven unmeasured metrics
    assert "Ragas" not in lines[0]
