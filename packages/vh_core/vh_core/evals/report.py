"""Markdown rendering for eval results, plus in-place update of a README results block."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

START_MARKER = "<!-- evals:start -->"
END_MARKER = "<!-- evals:end -->"


def markdown_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    def cell(value: Any) -> str:
        if isinstance(value, float):
            return f"{value:.3f}"
        return str(value).replace("|", "\\|")

    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        if len(row) != len(headers):
            raise ValueError(f"Row has {len(row)} cells, expected {len(headers)}.")
        lines.append("| " + " | ".join(cell(value) for value in row) + " |")
    return "\n".join(lines)


def replace_block(document: str, new_content: str) -> str:
    """Return ``document`` with the text between the eval markers replaced."""
    start = document.find(START_MARKER)
    end = document.find(END_MARKER)
    if start == -1 or end == -1 or end < start:
        raise ValueError(f"Document must contain '{START_MARKER}' followed by '{END_MARKER}'.")
    head = document[: start + len(START_MARKER)]
    tail = document[end:]
    return f"{head}\n{new_content.strip()}\n{tail}"


def update_readme(readme_path: Path, new_content: str) -> None:
    original = readme_path.read_text(encoding="utf-8")
    readme_path.write_text(replace_block(original, new_content), encoding="utf-8")
