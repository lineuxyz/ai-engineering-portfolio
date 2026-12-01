# 0003. Single agent first; multi-agent only on measured gain

Status: accepted

## Context

The task has a few tool calls and one decision. Splitting it into investigator, policy
analyst, and writer agents adds calls (cost, latency) and hand-off failure modes.

## Options

1. Multi-agent from the start (investigator + policy + proposer + reviewer).
2. **One agent with three tools** (chosen).

## Decision

Ship a single agent. Introduce more agents only if an eval shows a gain, using this criterion,
written before looking at results:

> A multi-agent variant is adopted only if, on the same human-reviewed scenarios and the same
> guardrails, it improves the correct-resolution rate (or the correct-escalation rate) by a
> margin that is larger than the run-to-run spread of the single agent (measured by repeating the
> single-agent eval), **and** keeps unsafe actions at zero, **and** its cost and latency per case
> stay within bounds the client accepts. Otherwise the single agent stays.

## Consequences

- The eval harness takes any `Resolver`, so a multi-agent system is one more `--system` entry.
- No numbers exist yet: the dataset is unreviewed and nothing has run on a real model. This ADR
  fixes the rule, not a result.
