"""The system prompt must state the output contract the code enforces (ADR 0005)."""

from __future__ import annotations

from vh_kb.answering.prompt import SYSTEM_PROMPT


def test_prompt_says_an_answer_without_quotes_is_discarded():
    # Measured failure: the model answered correctly but left `used` empty, and the code turned
    # the answer into an abstention (no_valid_citation with zero quotes).
    assert "abstain=false" in SYSTEM_PROMPT
    assert "never empty" in SYSTEM_PROMPT
    assert "discarded" in SYSTEM_PROMPT


def test_prompt_keeps_the_rule_that_the_law_wins_over_policy():
    assert "follow the law" in SYSTEM_PROMPT
    assert "conflict_note" in SYSTEM_PROMPT
