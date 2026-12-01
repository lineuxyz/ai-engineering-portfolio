"""Anthropic implementation of ``LLMClient`` using the official SDK."""

import logging
import time
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from vh_core.llm.base import (
    DEFAULT_MAX_TOKENS,
    LLMError,
    LLMOutputError,
    LLMRefusalError,
    LLMResult,
    ToolCall,
    Usage,
)
from vh_core.llm.pricing import cost_usd

logger = logging.getLogger(__name__)

MS_PER_SECOND = 1000.0


class AnthropicLLM:
    def __init__(self, client: anthropic.Anthropic | None = None):
        # Zero-arg client resolves credentials from the environment
        # (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile).
        self._client = client or anthropic.Anthropic()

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
        params = _build_params(model, messages, system, max_tokens, tools, effort)
        started = time.perf_counter()
        try:
            if schema is not None:
                response = self._client.messages.parse(**params, output_format=schema)
            else:
                response = self._client.messages.create(**params)
        except ValidationError as exc:
            # The SDK validates structured output itself; a truncated or malformed
            # answer surfaces here, before any stop_reason can be inspected.
            logger.warning("structured output could not be parsed model=%s", model)
            raise LLMOutputError(
                f"Model {model} returned structured output that could not be parsed."
            ) from exc
        except anthropic.APIStatusError as exc:
            logger.error("Anthropic API error model=%s status=%s", model, exc.status_code)
            raise LLMError(f"Anthropic API returned {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            logger.error("Anthropic connection error model=%s", model)
            raise LLMError("Could not reach the Anthropic API.") from exc
        latency_ms = (time.perf_counter() - started) * MS_PER_SECOND
        return _to_result(response, model, schema, latency_ms)


def _build_params(
    model: str,
    messages: list[dict[str, Any]],
    system: str | None,
    max_tokens: int,
    tools: list[dict[str, Any]] | None,
    effort: str | None,
) -> dict[str, Any]:
    # No sampling parameters and no explicit `thinking`: current models reject
    # non-default values, and depth is controlled through `effort`.
    params: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "messages": messages}
    if system:
        params["system"] = system
    if tools:
        params["tools"] = tools
    if effort:
        params["output_config"] = {"effort": effort}
    return params


def _to_result(
    response: Any, model: str, schema: type[BaseModel] | None, latency_ms: float
) -> LLMResult:
    if response.stop_reason == "refusal":
        raise LLMRefusalError(f"Model {model} declined the request.")
    if response.stop_reason == "max_tokens":
        raise LLMOutputError(f"Model {model} hit max_tokens before finishing.")

    text = "".join(block.text for block in response.content if block.type == "text")
    tool_calls = tuple(
        ToolCall(id=block.id, name=block.name, arguments=dict(block.input))
        for block in response.content
        if block.type == "tool_use"
    )
    parsed = None
    if schema is not None:
        parsed = response.parsed_output
        if parsed is None:
            raise LLMOutputError(f"Model {model} returned output that does not fit the schema.")

    usage = Usage(
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        cache_read_tokens=getattr(response.usage, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(response.usage, "cache_creation_input_tokens", 0) or 0,
    )
    return LLMResult(
        text=text,
        model=model,
        usage=usage,
        cost_usd=cost_usd(model, usage),
        latency_ms=latency_ms,
        stop_reason=response.stop_reason,
        parsed=parsed,
        tool_calls=tool_calls,
        raw_content=response.content,
    )
