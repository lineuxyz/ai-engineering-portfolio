"""Stratified sampling of complaints for hand labelling.

Strata are the keyword baseline's reason guesses, only to make sure rare reasons show
up in a 200-row sample. The guess is never written to the output file, so it cannot
anchor the human labeller.
"""

import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

from vh_triage.baseline import classify_reason, normalize
from vh_triage.repository import Complaint

DEFAULT_SAMPLE_SIZE = 200
DEFAULT_SEED = 42
EMPTY_LABEL_FIELDS = ("reason", "urgency", "desired_outcome", "product")


def stratified_sample(complaints: list[Complaint], n: int, seed: int) -> list[Complaint]:
    """Round-robin over strata (each shuffled with ``seed``) until ``n`` are drawn."""
    if len(complaints) <= n:
        return list(complaints)
    strata: dict[str, list[Complaint]] = defaultdict(list)
    for complaint in complaints:
        strata[classify_reason(normalize(complaint.text)).value].append(complaint)
    rng = random.Random(seed)
    queues = []
    for name in sorted(strata):
        members = list(strata[name])
        rng.shuffle(members)
        queues.append(members)
    sample: list[Complaint] = []
    while len(sample) < n:
        for members in queues:
            if members and len(sample) < n:
                sample.append(members.pop())
    return sample


def to_label_rows(sample: list[Complaint]) -> list[dict[str, Any]]:
    return [
        {
            "id": f"{c.review_id}:{c.order_id}",
            "review_id": c.review_id,
            "order_id": c.order_id,
            "review_score": c.score,
            "text": c.text,
            **{field: "" for field in EMPTY_LABEL_FIELDS},
        }
        for c in sample
    ]


def write_sample(rows: list[dict[str, Any]], path: Path, force: bool = False) -> None:
    """Never overwrite an existing file unless forced: it may hold hours of hand labels."""
    if path.exists() and not force:
        raise FileExistsError(
            f"{path} already exists and may contain hand labels. Use --force to overwrite it."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = (json.dumps(row, ensure_ascii=False) for row in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
