# 0001. Self-hosted manual tool-use loop

Status: accepted

## Context

P4 needs an agent that calls read tools, reaches a proposal, and stops at an approval gate.
Money-related behaviour must be enforceable in code, the tools come from the client's own MCP
server, spend per case must be capped, and traces must go to our own Langfuse.

## Options

1. **Hosted agent runtime** (provider-managed agents). Least code, but the loop, its state and
   its tool execution live outside our process: harder to place an approval gate between
   "model proposes" and "tool runs", harder to cap cost per case from our own accounting, and
   tracing is the provider's, not ours.
2. **Agent framework (for example LangGraph).** Gives graph state and checkpointing, and adds a
   dependency and an abstraction over a loop that is about 100 lines here. Nothing measured says
   we need it.
3. **Plain manual loop on `vh_core.llm.LLMClient`** (chosen). Per turn: `complete(tools=...)`,
   append `raw_content` unchanged as the assistant message, execute every tool call, return all
   `tool_result` blocks in one user message, stop on a valid `propor_acao` or on a limit.

## Decision

Host the loop ourselves (`agent.py`). Reasons:

- **Approval gates and guardrails in code.** The loop never holds a write tool; the executor does,
  after `guardrails.review` and the human gate (ADR 0002). Easy to place when we own the loop.
- **The client's own MCP server.** Tools reach P3 through `ToolGateway`; the same seam is
  replaced by an in-memory gateway for tests and offline evals.
- **Per-case cost and step limits.** The loop sums `LLMResult.cost_usd` and counts turns itself.
- **Self-hosted tracing.** `vh_core.tracing.span` wraps runs, LLM calls and tool calls.
- **Testability.** The whole loop runs against `FakeLLM`, including limits and error paths.

We do not force `tool_choice` (current models reject forced choice); the prompt steers, and the
loop re-prompts once if the model ends without a proposal, then escalates.

## Consequences

- We maintain the loop (message shapes, parallel tool calls, error blocks).
- **LangGraph would only be justified by a measured need**: for example long-running cases that
  must resume after a restart, branching flows with human-in-the-loop checkpoints that the
  approval table no longer covers, or measured duplication across several agents. If an eval or
  an incident shows that, revisit this ADR with the numbers.
