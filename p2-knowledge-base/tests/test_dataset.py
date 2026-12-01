from __future__ import annotations

import re
from collections import Counter

import pytest

from tests.conftest import CORPUS_DIR, DATASET_PATH, PROJECT_ROOT
from vh_kb.answering.verify import locate_quote
from vh_kb.evaluation import is_relevant, load_questions, relevant_chunk_ids

REQUIRED_QUESTIONS = 60
REQUIRED_UNANSWERABLE = 10


@pytest.fixture(scope="module")
def questions():
    return load_questions(DATASET_PATH)


def test_dataset_has_sixty_questions_of_which_ten_are_unanswerable(questions):
    unanswerable = [q for q in questions if not q.answerable]

    assert len(questions) == REQUIRED_QUESTIONS
    assert len(unanswerable) == REQUIRED_UNANSWERABLE
    assert all(q.category == "unanswerable" and q.reference is None for q in unanswerable)


def test_question_ids_and_texts_are_unique(questions):
    assert len({q.id for q in questions}) == len(questions)
    assert len({q.question for q in questions}) == len(questions)


def test_every_reference_quote_is_a_verbatim_substring_of_the_corpus(questions, documents):
    # Arrange
    by_id = {doc.doc_id: doc for doc in documents}

    # Act
    failures = [
        q.id
        for q in questions
        if q.reference and locate_quote(q.reference.quote, by_id[q.reference.doc_id].text) is None
    ]

    # Assert
    assert failures == []


def test_reference_source_matches_the_document_source(questions, documents):
    by_id = {doc.doc_id: doc.source for doc in documents}

    mismatches = [
        q.id for q in questions if q.reference and by_id[q.reference.doc_id] != q.reference.source
    ]

    assert mismatches == []


def test_every_reference_and_alternative_section_exists_in_the_chunked_corpus(
    questions, structure_chunks
):
    labels = {(c.source, c.section) for c in structure_chunks}

    missing = []
    for q in questions:
        if q.reference and (q.reference.source, q.reference.section) not in labels:
            missing.append((q.id, q.reference.section))
        missing += [(q.id, a.section) for a in q.alt_sections if (a.source, a.section) not in labels]

    assert missing == []


def test_the_reference_quote_lives_in_a_chunk_of_the_reference_section(questions, structure_chunks):
    # The quote must be reachable by the structure-aware strategy, or recall@5 can never hit.
    unreachable = [
        q.id
        for q in questions
        if q.answerable and not relevant_chunk_ids(q, structure_chunks)
    ]

    assert unreachable == []


def test_quotes_are_also_reachable_with_fixed_chunking(questions, fixed_chunks_all):
    unreachable = [q.id for q in questions if q.answerable and not relevant_chunk_ids(q, fixed_chunks_all)]

    assert unreachable == []


def test_unanswerable_questions_have_no_relevant_chunk(questions, structure_chunks):
    unanswerable = next(q for q in questions if not q.answerable)

    assert not any(is_relevant(unanswerable, chunk) for chunk in structure_chunks)


def test_conflict_questions_point_at_conflicts_documented_in_conflicts_md(questions):
    documented = set(re.findall(r"^## (C\d+)\.", (CORPUS_DIR / "CONFLICTS.md").read_text(), re.M))
    used = {q.conflict_id for q in questions if q.expects_conflict}

    assert used and used <= documented
    assert all(q.conflict_id for q in questions if q.expects_conflict)


def test_dataset_covers_law_policy_conflict_and_unanswerable_categories(questions):
    categories = Counter(q.category for q in questions)

    assert set(categories) == {"law", "policy", "conflict", "unanswerable"}
    assert categories["conflict"] >= 5


def test_dataset_readme_declares_the_ai_drafted_review_status():
    readme = (PROJECT_ROOT / "evals" / "datasets" / "README.md").read_text(encoding="utf-8")

    assert "pending human review" in readme
    assert "AI-drafted" in readme
