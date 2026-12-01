"""Store policy documents exposed as MCP resources (markdown files in ``VH_MCP_POLICY_DIR``)."""

import re
from dataclasses import dataclass
from pathlib import Path

from vh_mcp.constants import POLICY_URI_PREFIX

MARKDOWN_SUFFIX = ".md"
SLUG_PATTERN = re.compile(r"[^a-z0-9_-]+")
MAX_POLICY_BYTES = 200_000


class PolicyDirectoryError(ValueError):
    """The configured policy directory is missing or unusable."""


@dataclass(frozen=True)
class PolicyDocument:
    uri: str
    name: str
    title: str
    path: Path

    def read(self) -> str:
        if self.path.stat().st_size > MAX_POLICY_BYTES:
            raise PolicyDirectoryError(f"policy file too large: {self.path.name}")
        return self.path.read_text(encoding="utf-8")


def _title_of(path: Path) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return path.stem


def discover_policies(directory: Path) -> tuple[PolicyDocument, ...]:
    """List ``*.md`` files. URIs derive from sanitised file stems, so a request can never
    name a path: only documents found here are readable."""
    if not directory.is_dir():
        raise PolicyDirectoryError(
            f"Policy directory not found: {directory}. "
            "Set VH_MCP_POLICY_DIR to a folder of .md files."
        )
    root = directory.resolve()
    documents = []
    for path in sorted(root.glob(f"*{MARKDOWN_SUFFIX}")):
        if not path.is_file() or path.resolve().parent != root:
            continue  # skips symlinks that point outside the directory
        slug = SLUG_PATTERN.sub("-", path.stem.lower()).strip("-")
        if not slug:
            continue
        documents.append(
            PolicyDocument(
                uri=f"{POLICY_URI_PREFIX}{slug}",
                name=slug,
                title=_title_of(path),
                path=path,
            )
        )
    return tuple(documents)
