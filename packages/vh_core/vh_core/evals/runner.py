"""Runs a labelled dataset through a system under test, recording cost and latency per case."""

import json
import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from vh_core.evals.metrics import percentile

logger = logging.getLogger(__name__)

MS_PER_SECOND = 1000.0
CASES_PER_THOUSAND = 1000


@dataclass(frozen=True)
class Prediction:
    """What a system under test returns for one case."""

    output: Any
    cost_usd: float = 0.0
    # Leave as None to let the runner measure wall-clock time.
    latency_ms: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    output: Any
    cost_usd: float
    latency_ms: float
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EvalRun:
    system: str
    results: tuple[CaseResult, ...]

    @property
    def errors(self) -> int:
        return sum(1 for r in self.results if r.error)

    @property
    def total_cost_usd(self) -> float:
        return sum(r.cost_usd for r in self.results)

    @property
    def cost_per_1000_usd(self) -> float:
        if not self.results:
            return 0.0
        return self.total_cost_usd / len(self.results) * CASES_PER_THOUSAND

    def latency_ms(self, pct: float) -> float:
        return percentile([r.latency_ms for r in self.results], pct)

    def outputs(self) -> list[Any]:
        return [r.output for r in self.results]


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a labelled dataset: one JSON object per line, blank lines ignored."""
    if not path.exists():
        raise FileNotFoundError(f"Eval dataset not found: {path}")
    rows = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_number} is not valid JSON: {exc.msg}") from exc
    return rows


def run_eval(
    system: str,
    cases: Iterable[dict[str, Any]],
    predict: Callable[[dict[str, Any]], Prediction],
    id_field: str = "id",
) -> EvalRun:
    """Call ``predict`` on every case. A failing case is recorded, not swallowed or fatal."""
    results = []
    for case in cases:
        case_id = str(case[id_field])
        started = time.perf_counter()
        try:
            prediction = predict(case)
        except Exception as exc:  # noqa: BLE001 - one bad case must not abort the whole run
            elapsed = (time.perf_counter() - started) * MS_PER_SECOND
            logger.warning("eval case failed system=%s case=%s error=%s", system, case_id, exc)
            results.append(
                CaseResult(case_id, None, 0.0, elapsed, error=f"{type(exc).__name__}: {exc}")
            )
            continue
        elapsed = (time.perf_counter() - started) * MS_PER_SECOND
        latency = prediction.latency_ms if prediction.latency_ms is not None else elapsed
        results.append(
            CaseResult(case_id, prediction.output, prediction.cost_usd, latency, meta=prediction.meta)
        )
    return EvalRun(system=system, results=tuple(results))


def save_run(run: EvalRun, path: Path, summary: dict[str, Any]) -> None:
    """Persist raw results next to the summary so every number in a README is reproducible."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "system": run.system,
        "summary": summary,
        "results": [asdict(result) for result in run.results],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
