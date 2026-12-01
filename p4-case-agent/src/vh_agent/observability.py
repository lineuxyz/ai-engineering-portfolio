"""Aggregates over ``agent_runs`` for the observability page. Pure functions, no I/O."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from vh_core.evals.metrics import percentile

from vh_agent.models import RunOutcome, RunRecord


@dataclass(frozen=True)
class RunStats:
    total: int
    success_rate: float | None
    total_cost_usd: float
    avg_cost_usd: float | None
    avg_steps: float | None
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    outcomes: dict[str, int]
    failure_reasons: dict[str, int]
    violations: dict[str, int]


def summarize(runs: Sequence[RunRecord]) -> RunStats:
    """Success = resolved. An empty window reports ``None`` rather than a fake zero."""
    total = len(runs)
    if total == 0:
        return RunStats(0, None, 0.0, None, None, None, None, {}, {}, {})
    cost = sum(r.cost_usd for r in runs)
    latencies = [r.latency_ms for r in runs]
    return RunStats(
        total=total,
        success_rate=sum(1 for r in runs if r.outcome is RunOutcome.RESOLVED) / total,
        total_cost_usd=cost,
        avg_cost_usd=cost / total,
        avg_steps=sum(r.steps for r in runs) / total,
        latency_p50_ms=percentile(latencies, 50),
        latency_p95_ms=percentile(latencies, 95),
        outcomes=dict(Counter(r.outcome.value for r in runs)),
        failure_reasons=dict(Counter(r.failure_reason for r in runs if r.failure_reason)),
        violations=dict(Counter(v for r in runs for v in r.violations)),
    )
