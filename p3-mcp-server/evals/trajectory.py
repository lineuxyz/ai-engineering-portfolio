"""Multi-turn runner for the tool-selection eval.

The model's tool calls are executed through the production ``ToolDispatcher`` and
``ToolService`` (validation, scopes and business rules as served), on in-memory repositories
built fresh for every request, with a fake knowledge base. Each tool result goes back to the
model and the loop continues until the model stops calling tools or the turn limit is reached.
"""

import asyncio
import json
from dataclasses import dataclass
from functools import cache
from typing import Any

from vh_core import olist
from vh_core.contracts import AskResponse, Citation, Scope, SourceKind
from vh_core.llm.base import LLMClient, LLMResult

from vh_mcp.access.verifier import Principal
from vh_mcp.audit import InMemoryAuditSink
from vh_mcp.dispatcher import ToolDispatcher
from vh_mcp.kb import FakeKbClient
from vh_mcp.ratelimit import TokenBucketLimiter
from vh_mcp.repositories.memory import (
    InMemoryCaseRepository,
    InMemoryOrderRepository,
    InMemoryRefundRepository,
    SeedData,
    load_seed,
)
from vh_mcp.service import ToolService

MAX_TURNS = 5
EVAL_SUBJECT = "eval-principal"
# Far above anything one request can do: the limiter is not what the eval measures.
EVAL_RATE_LIMIT = 10_000
EVAL_KB_ANSWER = AskResponse(
    answer="Resposta de teste da base de conhecimento: o prazo de arrependimento é de 7 dias.",
    citations=[
        Citation(
            chunk_id="cdc-49",
            source="CDC (Lei 8.078/1990)",
            section="Art. 49",
            kind=SourceKind.LAW,
            quote="O consumidor pode desistir do contrato no prazo de 7 dias.",
        )
    ],
    abstained=False,
)


@dataclass(frozen=True)
class Trajectory:
    calls: tuple[dict[str, Any], ...]
    turns: int
    hit_turn_limit: bool
    cost_usd: float
    latency_ms: float


@cache
def _seed() -> SeedData:
    return load_seed(olist.fixtures_dir())


def build_dispatcher() -> ToolDispatcher:
    """A dispatcher over brand-new in-memory state: nothing leaks from one request to the next."""
    seed = _seed()
    service = ToolService(
        InMemoryOrderRepository(seed.orders),
        InMemoryCaseRepository(seed.cases),
        InMemoryRefundRepository(),
        FakeKbClient(response=EVAL_KB_ANSWER),
    )
    limiter = TokenBucketLimiter(burst=EVAL_RATE_LIMIT, per_minute=EVAL_RATE_LIMIT)
    return ToolDispatcher(service, InMemoryAuditSink(), limiter)


def eval_principal() -> Principal:
    return Principal(subject=EVAL_SUBJECT, scopes=frozenset(str(scope) for scope in Scope))


def _assistant_content(result: LLMResult) -> Any:
    if result.raw_content is not None:
        return result.raw_content
    return [
        {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
        for c in result.tool_calls
    ]


async def _execute(
    dispatcher: ToolDispatcher, result: LLMResult, turn: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run every call of one model turn. Returns the call records and the tool_result blocks."""
    records, blocks = [], []
    principal = eval_principal()
    for call in result.tool_calls:
        outcome = await dispatcher.call(call.name, call.arguments, principal)
        records.append(
            {
                "name": call.name,
                "arguments": call.arguments,
                "is_error": outcome.is_error,
                "turn": turn,
                "result": outcome.payload,
            }
        )
        blocks.append(
            {
                "type": "tool_result",
                "tool_use_id": call.id,
                "content": json.dumps(outcome.payload, ensure_ascii=False, default=str),
                "is_error": outcome.is_error,
            }
        )
    return records, blocks


async def _drive(
    llm: LLMClient,
    *,
    model: str,
    system: str,
    tools: list[dict[str, Any]],
    request: str,
    max_tokens: int,
    max_turns: int,
) -> Trajectory:
    dispatcher = build_dispatcher()
    messages: list[dict[str, Any]] = [{"role": "user", "content": request}]
    calls: list[dict[str, Any]] = []
    cost, latency, turns = 0.0, 0.0, 0
    while turns < max_turns:
        result = llm.complete(
            model=model, messages=messages, system=system, max_tokens=max_tokens, tools=tools
        )
        turns += 1
        cost += result.cost_usd
        latency += result.latency_ms
        if not result.tool_calls:
            return Trajectory(tuple(calls), turns, False, cost, latency)
        records, blocks = await _execute(dispatcher, result, turns)
        calls.extend(records)
        messages = [
            *messages,
            {"role": "assistant", "content": _assistant_content(result)},
            {"role": "user", "content": blocks},
        ]
    return Trajectory(tuple(calls), turns, True, cost, latency)


def run_trajectory(
    llm: LLMClient,
    *,
    model: str,
    system: str,
    tools: list[dict[str, Any]],
    request: str,
    max_tokens: int,
    max_turns: int = MAX_TURNS,
) -> Trajectory:
    """Run one request to completion. Exceptions from the model client propagate to the caller."""
    return asyncio.run(
        _drive(
            llm,
            model=model,
            system=system,
            tools=tools,
            request=request,
            max_tokens=max_tokens,
            max_turns=max_turns,
        )
    )
