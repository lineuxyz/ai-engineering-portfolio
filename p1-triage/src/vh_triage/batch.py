"""Batch job: read untriaged complaints, triage them, insert cases.

python -m vh_triage.batch --system keyword --limit 500
"""

import argparse
import json
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass

from vh_core.llm.base import LLMError

from vh_triage.factory import SYSTEM_NAMES, TriageSystem, build_system
from vh_triage.repository import CaseRepository, ComplaintSource, NewCase

logger = logging.getLogger(__name__)

DEFAULT_LIMIT = 100
EXIT_OK = 0
EXIT_PARTIAL_FAILURE = 1

Deps = Callable[[argparse.Namespace], tuple[TriageSystem, ComplaintSource, CaseRepository]]


@dataclass(frozen=True)
class BatchSummary:
    fetched: int
    inserted: int
    already_existing: int
    human_review: int
    failed: int
    cost_usd: float


def run_batch(
    system: TriageSystem, source: ComplaintSource, repository: CaseRepository, limit: int
) -> BatchSummary:
    """Triage up to ``limit`` complaints. A complaint whose LLM call fails for infrastructure
    reasons is skipped (it stays untriaged and is picked up by the next run), never dropped."""
    complaints = source.fetch_untriaged(limit)
    inserted = existing = human_review = failed = 0
    cost = 0.0
    for complaint in complaints:
        try:
            outcome = system.triage(complaint.text)
        except LLMError as exc:
            failed += 1
            logger.error("triage failed review=%s order=%s error=%s", *_ids(complaint), exc)
            continue
        cost += outcome.cost_usd
        human_review += int(outcome.needs_human_review)
        stored = repository.add(
            NewCase(complaint.review_id, complaint.order_id, complaint.text, outcome)
        )
        inserted += int(stored)
        existing += int(not stored)
    return BatchSummary(len(complaints), inserted, existing, human_review, failed, cost)


def _ids(complaint) -> tuple[str, str]:
    return complaint.review_id, complaint.order_id


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m vh_triage.batch", description=__doc__)
    parser.add_argument("--system", choices=SYSTEM_NAMES, required=True)
    parser.add_argument("--limit", type=_positive_int, default=DEFAULT_LIMIT)
    parser.add_argument(
        "--skip-migrations", action="store_true", help="do not apply pending SQL migrations first"
    )
    return parser.parse_args(argv)


def _positive_int(raw: str) -> int:
    value = int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _postgres_deps(args: argparse.Namespace):
    from vh_core.db import connect

    from vh_triage.postgres import (
        PostgresCaseRepository,
        PostgresComplaintSource,
        apply_project_migrations,
    )

    if not args.skip_migrations:
        apply_project_migrations()
    return (
        build_system(args.system),
        PostgresComplaintSource(connect),
        PostgresCaseRepository(connect),
    )


def main(argv: Sequence[str] | None = None, deps: Deps = _postgres_deps) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    args = parse_args(argv)
    system, source, repository = deps(args)
    summary = run_batch(system, source, repository, args.limit)
    print(json.dumps(asdict(summary)))
    return EXIT_PARTIAL_FAILURE if summary.failed else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
