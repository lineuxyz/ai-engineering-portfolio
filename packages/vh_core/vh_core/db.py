"""Postgres access: connection helper and a tiny forward-only migration runner."""

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from importlib import resources
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from vh_core.config import get_settings

logger = logging.getLogger(__name__)


@contextmanager
def connect(database_url: str | None = None) -> Iterator[psycopg.Connection]:
    """Yield a connection that commits on success and rolls back on error."""
    url = database_url or get_settings().database_url
    with psycopg.connect(url, row_factory=dict_row) as connection:
        yield connection


def core_migrations_dir() -> Path:
    return Path(str(resources.files("vh_core") / "migrations"))


def apply_migrations(connection: psycopg.Connection, extra_dirs: Sequence[Path] = ()) -> list[str]:
    """Apply pending ``*.sql`` files (core first, then each project dir), in filename order.

    File names must be unique across directories; projects prefix theirs (``p2_001_kb.sql``).
    Returns the names applied in this call.
    """
    connection.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    already = {row["name"] for row in connection.execute("SELECT name FROM schema_migrations")}
    applied = []
    for directory in (core_migrations_dir(), *extra_dirs):
        if not directory.is_dir():
            raise FileNotFoundError(f"Migrations directory not found: {directory}")
        for path in sorted(directory.glob("*.sql")):
            if path.name in already:
                continue
            logger.info("applying migration %s", path.name)
            connection.execute(path.read_text(encoding="utf-8"))
            connection.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            already.add(path.name)
            applied.append(path.name)
    return applied
