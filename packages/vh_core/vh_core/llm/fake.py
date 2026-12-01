"""Deterministic LLM double for tests and offline demos. Never use it for eval numbers."""

from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel

from vh_core.llm.base import DEFAULT_MAX_TOKENS, LLMResult, ToolCall, Usage

FAKE_MODEL = "fake"

# A handler receives the keyword arguments of ``complete`` and returns either a
# string, a Pydantic object (structured output), a list of ToolCall, or an exception to raise.
Handler = Callable[[dict[str, Any]], Any]


class FakeLLM:
    """Replays scripted responses (in order) or delegates to a handler function."""

    def __init__(self, script: Sequence[Any] | None = None, handler: Handler | None = None):
        if (script is None) == (handler is None):
            raise ValueError("Provide exactly one of 'script' or 'handler'.")
        self._script = list(script) if script is not None else None
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        *,
        model: str = FAKE_MODEL,
        messages: list[dict[str, Any]],
        system: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        schema: type[BaseModel] | None = None,
        tools: list[dict[str, Any]] | None = None,
        effort: str | None = None,
    ) -> LLMResult:
        request = {
            "model": model,
            "messages": messages,
            "system": system,
            "max_tokens": max_tokens,
            "schema": schema,
            "tools": tools,
            "effort": effort,
        }
        self.calls.append(request)
        response = self._next_response(request)
        if isinstance(response, Exception):
            raise response
        return _to_result(response, model)

    def _next_response(self, request: dict[str, Any]) -> Any:
        if self._handler is not None:
            return self._handler(request)
        index = len(self.calls) - 1
        if index >= len(self._script):
            raise AssertionError(f"FakeLLM script exhausted after {len(self._script)} calls.")
        return self._script[index]


def _to_result(response: Any, model: str) -> LLMResult:
    base = {"model": model, "usage": Usage(), "cost_usd": 0.0, "latency_ms": 0.0}
    if isinstance(response, BaseModel):
        return LLMResult(
            text=response.model_dump_json(), parsed=response, stop_reason="end_turn", **base
        )
    if isinstance(response, list) and response and all(isinstance(c, ToolCall) for c in response):
        raw = [
            {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
            for c in response
        ]
        return LLMResult(
            text="", tool_calls=tuple(response), raw_content=raw, stop_reason="tool_use", **base
        )
    if isinstance(response, str):
        return LLMResult(
            text=response,
            raw_content=[{"type": "text", "text": response}],
            stop_reason="end_turn",
            **base,
        )
    raise TypeError(f"Unsupported fake response type: {type(response).__name__}")
