# ADR 0001 - A workflow, not an agent

Status: accepted

## Context

P1 reads a complaint and must produce a classification, a few extracted fields, a summary
and a queue. The tempting design is "give an LLM tools and let it figure the case out".

Anthropic's guide [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
draws the line this decision rests on. **Workflows** are systems where LLMs and tools are
orchestrated through *predefined code paths*. **Agents** are systems where the LLM
*dynamically directs its own process and tool usage*, deciding how to accomplish the task.
The guide recommends starting with the simplest solution and adding complexity only when it
demonstrably improves outcomes, and notes that agents trade latency and cost for
flexibility. It describes routing (classify an input, then send it to a specialised
follow-up) as a workflow pattern suited to tasks with distinct categories.

For this problem:

- The steps are known in advance and never change: ingest, classify and extract, route,
  store. There is nothing for a model to plan.
- The output is a small closed schema (five reasons, three urgencies, four outcomes).
- Every complaint needs the same treatment; no step depends on what an earlier step found.
- The cost of a wrong turn is high and invisible: an agent that picks its own steps can
  skip one, loop, or follow instructions planted in customer text.
- Volume is high and cost per 1,000 complaints is a headline metric.

## Options

1. **Agent with tools.** The model decides what to look up, when to stop, and where to
   route. Flexible, but unbounded in cost and latency, hard to test, and the routing
   decision is not auditable.
2. **Workflow with one structured call (chosen).** Code owns the control flow. The model
   is a function from text to a validated form.
3. **Workflow of several chained calls** (classify, then extract, then summarise). More
   moving parts and more cost; no evidence yet that splitting improves quality.
4. **No LLM** (keywords only). Cheap and deterministic, but weak on paraphrase and
   extraction. Kept as the baseline, not as the answer.

## Decision

Build a workflow. One structured-output call returns `TriageExtraction`; code validates it,
retries once on invalid output, routes by a fixed table, and sends the case to
`human_review` if the second attempt fails or the model refuses. The keyword baseline and
the two model systems share one interface so the eval compares like with like.

## Consequences

- Behaviour is predictable and testable with a scripted fake model; no test needs a network.
- Cost and latency are bounded: at most two calls per complaint.
- Prompt injection has a small blast radius. The model can only fill a form; it cannot call
  tools, choose a queue, or approve anything.
- We give up flexibility: a complaint that needs a lookup (order status, payment history)
  is out of reach. That is the job of P3/P4, where tools and an approval step exist.
- If the eval later shows a class of complaints that needs multi-step reasoning, revisit:
  add a chained step first, an agent last.
