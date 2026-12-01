"""Structured output the LLM must return (validated by the LLM layer)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class UsedChunk(BaseModel):
    chunk_id: str = Field(description="Id of an excerpt from <contexto>")
    quote: str = Field(description="Exact passage copied from that excerpt, character by character")


class LLMAnswer(BaseModel):
    answer: str = Field(description="Answer in Brazilian Portuguese")
    used: list[UsedChunk] = Field(default_factory=list)
    abstain: bool = Field(description="True when the excerpts do not answer the question")
    conflict_note: str | None = Field(
        default=None,
        description="Portuguese note when a policy or FAQ diverges from the law, else null",
    )
