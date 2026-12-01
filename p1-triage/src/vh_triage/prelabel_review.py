"""AI-drafted pre-labels and their human review.

A pre-labelled row is a *draft*: it is flagged ``reviewed: false`` and
``reportable: false``, so the eval scores it for harness checks only and writes no
results. A row becomes reportable only when a person accepts or corrects it here.
"""

from pathlib import Path
from typing import Any

from vh_core.contracts import ComplaintReason, DesiredOutcome, Urgency

from vh_triage.labelling import (
    QUIT,
    Ask,
    Say,
    _is_labelled,
    _label_row,
    _read_rows,
    _save_rows,
)

EDIT = "e"
COLUMNS = 6
REQUIRED_COLUMNS = 4  # row, reason, urgency, desired_outcome
SOURCE_AI_DRAFT = "ai_draft"
SOURCE_REVIEWED = "ai_draft_human_reviewed"
SOURCE_CORRECTED = "human_corrected"
LABEL_FIELDS = ("reason", "urgency", "desired_outcome", "product")


class PrelabelError(ValueError):
    """The pre-label file is malformed or does not fit the gold file."""


def _parse_line(line_number: int, line: str) -> tuple[int, dict[str, Any]]:
    cells = line.split("\t")
    if not REQUIRED_COLUMNS <= len(cells) <= COLUMNS:
        raise PrelabelError(
            f"line {line_number}: expected {REQUIRED_COLUMNS} to {COLUMNS} tab-separated "
            f"columns, got {len(cells)}."
        )
    # Editors strip trailing tabs, so an empty product and note may be missing altogether.
    padded = [*cells, *[""] * (COLUMNS - len(cells))]
    index, reason, urgency, outcome, product, note = (cell.strip() for cell in padded)
    if not index.isdigit():
        raise PrelabelError(f"line {line_number}: '{index}' is not a row number.")
    try:
        labels = {
            "reason": ComplaintReason(reason).value,
            "urgency": Urgency(urgency).value,
            "desired_outcome": DesiredOutcome(outcome).value,
        }
    except ValueError as exc:
        raise PrelabelError(f"row {index}: {exc}") from exc
    return int(index), {**labels, "product": product or None, "label_note": note or None}


def read_prelabels(path: Path) -> dict[int, dict[str, Any]]:
    """Parse the TSV (``row, reason, urgency, desired_outcome, product, note``; 1-based rows)."""
    prelabels: dict[int, dict[str, Any]] = {}
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.startswith("#"):
            continue
        index, labels = _parse_line(line_number, line)
        if index in prelabels:
            raise PrelabelError(f"row {index} appears twice.")
        prelabels[index] = labels
    return prelabels


def apply_prelabels(
    rows: list[dict[str, Any]], prelabels: dict[int, dict[str, Any]]
) -> list[dict[str, Any]]:
    """New rows carrying the draft labels. Refuses partial coverage and existing labels."""
    expected = set(range(1, len(rows) + 1))
    if set(prelabels) != expected:
        missing = sorted(expected - set(prelabels))
        extra = sorted(set(prelabels) - expected)
        raise PrelabelError(
            f"pre-labels must cover every row exactly once (missing rows {missing}, "
            f"unknown rows {extra})."
        )
    if any(_is_labelled(row) for row in rows):
        raise PrelabelError("the gold file is already labelled; refusing to overwrite it.")
    return [
        {
            **row,
            **prelabels[index],
            "label_source": SOURCE_AI_DRAFT,
            "reviewed": False,
            "reportable": False,
        }
        for index, row in enumerate(rows, start=1)
    ]


def apply_prelabel_file(gold_path: Path, prelabel_path: Path) -> int:
    rows = apply_prelabels(_read_rows(gold_path), read_prelabels(prelabel_path))
    _save_rows(gold_path, rows)
    return len(rows)


def _needs_review(row: dict[str, Any]) -> bool:
    return row.get("reviewed") is False


def review_progress(rows: list[dict[str, Any]]) -> tuple[int, int]:
    return sum(1 for row in rows if not _needs_review(row)), len(rows)


def _mark_reviewed(row: dict[str, Any], source: str) -> dict[str, Any]:
    kept = {key: value for key, value in row.items() if key != "reportable"}
    return {**kept, "reviewed": True, "label_source": source}


def _show(row: dict[str, Any], say: Say) -> None:
    say(f"\n--- {row['id']} (score {row.get('review_score', '?')}) ---\n{row['text']}\n")
    say("Draft: " + "  ".join(f"{field}={row.get(field)}" for field in LABEL_FIELDS))
    if row.get("label_note"):
        say(f"Note:  {row['label_note']}")


def _review_row(row: dict[str, Any], ask: Ask, say: Say) -> dict[str, Any] | None:
    """Accepted or corrected row, or None when the reviewer quits."""
    _show(row, say)
    while True:
        answer = ask(f"[Enter] accept  [{EDIT}] edit  [{QUIT}] stop > ").strip().lower()
        if answer == QUIT:
            return None
        if answer == "":
            return _mark_reviewed(row, SOURCE_REVIEWED)
        if answer == EDIT:
            corrected = _label_row(row, ask, say)
            return None if corrected is None else _mark_reviewed(corrected, SOURCE_CORRECTED)
        say(f"Press Enter to accept, '{EDIT}' to edit or '{QUIT}' to stop.")


def review_file(path: Path, ask: Ask = input, say: Say = print) -> int:
    """Walk the unreviewed rows; saves after each one. Returns rows reviewed this session."""
    rows = _read_rows(path)
    reviewed_now = 0
    for index, row in enumerate(rows):
        if not _needs_review(row):
            continue
        done, total = review_progress(rows)
        say(f"[{done}/{total} reviewed]")
        updated = _review_row(row, ask, say)
        if updated is None:
            break
        rows = [*rows[:index], updated, *rows[index + 1 :]]
        _save_rows(path, rows)
        reviewed_now += 1
    return reviewed_now
