"""Audit log: one row per tool call, including denied and invalid ones. Never holds tokens."""

import logging
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

from psycopg.types.json import Jsonb
from vh_core import db

from vh_mcp.constants import AUDIT_MAX_STRING_CHARS

logger = logging.getLogger(__name__)

MAX_REDACT_DEPTH = 4


class Outcome(StrEnum):
    OK = "ok"
    DENIED = "denied"
    INVALID = "invalid"
    ERROR = "error"


@dataclass(frozen=True)
class AuditEntry:
    actor: str
    scopes: tuple[str, ...]
    tool: str
    arguments: Mapping[str, Any]
    outcome: Outcome
    detail: str | None = None
    at: datetime = field(default_factory=lambda: datetime.now(UTC))


class AuditSink(Protocol):
    def record(self, entry: AuditEntry) -> None: ...


def _truncate(value: str) -> str:
    if len(value) <= AUDIT_MAX_STRING_CHARS:
        return value
    return value[:AUDIT_MAX_STRING_CHARS] + f"...[+{len(value) - AUDIT_MAX_STRING_CHARS} chars]"


def redact_arguments(value: Any, depth: int = 0) -> Any:
    """JSON-safe copy of tool arguments with long strings cut and nesting bounded."""
    if depth > MAX_REDACT_DEPTH:
        return "[nested too deep]"
    if isinstance(value, str):
        return _truncate(value)
    if isinstance(value, Mapping):
        return {_truncate(str(k)): redact_arguments(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact_arguments(v, depth + 1) for v in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return _truncate(str(value))


class InMemoryAuditSink:
    """Keeps entries in a list. Thread-safe; for tests and the in-memory storage mode."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: list[AuditEntry] = []

    def record(self, entry: AuditEntry) -> None:
        with self._lock:
            self._entries.append(entry)

    @property
    def entries(self) -> tuple[AuditEntry, ...]:
        with self._lock:
            return tuple(self._entries)


class PostgresAuditSink:
    """Writes to the shared ``audit_log`` table (migration 002_engagement.sql)."""

    def __init__(self, database_url: str | None = None):
        self._database_url = database_url

    def record(self, entry: AuditEntry) -> None:
        with db.connect(self._database_url) as connection:
            connection.execute(
                "INSERT INTO audit_log (at, actor, scopes, tool, arguments, outcome, detail) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    entry.at,
                    entry.actor,
                    list(entry.scopes),
                    entry.tool,
                    Jsonb(dict(entry.arguments)),
                    entry.outcome.value,
                    entry.detail,
                ),
            )


def record_safely(sink: AuditSink, entry: AuditEntry) -> None:
    """Audit failures are logged loudly but must not turn into a crash for the caller."""
    try:
        sink.record(entry)
    except Exception:
        logger.exception("audit write failed tool=%s outcome=%s", entry.tool, entry.outcome)
