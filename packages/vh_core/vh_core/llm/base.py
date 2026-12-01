"""Provider-neutral request/response types for LLM calls."""

from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel

DEFAULT_MAX_TOKENS = 4096


class LLMError(Exception):
    """Base class for failures of the LLM layer."""


class LLMRefusalError(LLMError):
    """The provider declined the request (safety classifier). Route to a human."""


class LLMOutputError(LLMError):
    """The model answered, but the output is truncated or does not fit the schema."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    usage: Usage
    cost_usd: float
    latency_ms: float
    stop_reason: str
    parsed: BaseModel | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    # Provider-native assistant content. Append it back unchanged as the assistant
    # turn when continuing a tool-use conversation.
    raw_content: Any = field(default=None, repr=False)


class LLMClient(Protocol):
    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        system: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        schema: type[BaseModel] | None = None,
        tools: list[dict[str, Any]] | None = None,
        effort: str | None = None,
    ) -> LLMResult:
        """Run one model turn.

        ``schema`` asks for structured output validated against a Pydantic model
        (returned in ``parsed``). ``tools`` enables tool use (see ``tool_calls``).
        """
        ...
