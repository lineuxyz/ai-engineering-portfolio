"""Minimal command-line helper to fill the gold labels by hand, one complaint at a time.

Progress is saved after every row, so labelling can be stopped and resumed.
"""

import json
import os
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import Any

from vh_core.contracts import ComplaintReason, DesiredOutcome, Urgency

QUIT = "q"
Ask = Callable[[str], str]
Say = Callable[[str], None]


def _is_labelled(row: dict[str, Any]) -> bool:
    return all(row.get(field) for field in ("reason", "urgency", "desired_outcome"))


def first_unlabelled(rows: list[dict[str, Any]]) -> int | None:
    return next((i for i, row in enumerate(rows) if not _is_labelled(row)), None)


def progress(rows: list[dict[str, Any]]) -> tuple[int, int]:
    return sum(1 for row in rows if _is_labelled(row)), len(rows)


def apply_labels(
    row: dict[str, Any],
    reason: ComplaintReason,
    urgency: Urgency,
    outcome: DesiredOutcome,
    product: str,
) -> dict[str, Any]:
    """A labelled copy of ``row``. ``product`` null means the complaint names none."""
    return {
        **row,
        "reason": reason.value,
        "urgency": urgency.value,
        "desired_outcome": outcome.value,
        "product": product.strip() or None,
    }


def _read_rows(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _save_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    body = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n"
    temporary.write_text(body, encoding="utf-8")
    os.replace(temporary, path)


def _choose(ask: Ask, say: Say, title: str, options: type[StrEnum]) -> StrEnum | None:
    """Numbered menu. Accepts the number or the value; returns None to quit."""
    values = list(options)
    say(f"{title}: " + "  ".join(f"[{i}] {v.value}" for i, v in enumerate(values, start=1)))
    while True:
        answer = ask("> ").strip().lower()
        if answer == QUIT:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(values):
            return values[int(answer) - 1]
        match = next((v for v in values if v.value == answer), None)
        if match is not None:
            return match
        say(f"Not an option. Type a number, a value, or '{QUIT}' to stop.")


def _label_row(row: dict[str, Any], ask: Ask, say: Say) -> dict[str, Any] | None:
    say(f"\n--- {row['id']} (score {row.get('review_score', '?')}) ---\n{row['text']}\n")
    reason = _choose(ask, say, "Reason", ComplaintReason)
    urgency = _choose(ask, say, "Urgency", Urgency) if reason else None
    outcome = _choose(ask, say, "Desired outcome", DesiredOutcome) if urgency else None
    if outcome is None:
        return None
    say("Product named by the customer (empty if none; 'q' to stop):")
    product = ask("> ")
    if product.strip().lower() == QUIT:
        return None
    return apply_labels(row, reason, urgency, outcome, product)


def label_file(path: Path, ask: Ask = input, say: Say = print) -> int:
    """Label rows until none are left or the user quits. Returns rows labelled this session."""
    rows = _read_rows(path)
    labelled_now = 0
    while (index := first_unlabelled(rows)) is not None:
        done, total = progress(rows)
        say(f"[{done}/{total} labelled]")
        updated = _label_row(rows[index], ask, say)
        if updated is None:
            break
        rows = [*rows[:index], updated, *rows[index + 1 :]]
        _save_rows(path, rows)
        labelled_now += 1
    return labelled_now
