"""Per-subject token bucket.

Single-instance only: buckets live in this process's memory. With N replicas the effective
limit is N times higher. A shared store (Redis) or a gateway is the next step.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from vh_mcp.constants import UNAUTH_AUDIT_MAX_PER_MINUTE, UNAUTH_AUDIT_MAX_TRACKED_CLIENTS

logger = logging.getLogger(__name__)

SECONDS_PER_MINUTE = 60.0


@dataclass(frozen=True)
class _Window:
    started_at: float
    written: int
    suppressed: int


class UnauthenticatedAuditLimiter:
    """Caps audit rows written for requests without a valid token, per client address.

    Fixed one-minute window held in this process's memory: single instance only (N replicas
    allow N times as many rows) and, behind a proxy, the address seen is the proxy's. The table
    cannot grow without bound from a no-token flood; suppressed requests are counted in a log
    line (at the first suppression and when the window closes).
    """

    def __init__(
        self,
        *,
        max_per_minute: int = UNAUTH_AUDIT_MAX_PER_MINUTE,
        max_clients: int = UNAUTH_AUDIT_MAX_TRACKED_CLIENTS,
        clock: Callable[[], float] = time.monotonic,
    ):
        if max_per_minute < 1 or max_clients < 1:
            raise ValueError("max_per_minute and max_clients must be at least 1")
        self._max = max_per_minute
        self._max_clients = max_clients
        self._clock = clock
        self._lock = threading.Lock()
        self._windows: dict[str, _Window] = {}

    @property
    def tracked_clients(self) -> int:
        with self._lock:
            return len(self._windows)

    def allow(self, client: str) -> bool:
        """True if an audit row may be written for this unauthenticated request."""
        now = self._clock()
        with self._lock:
            window = self._current(client, now)
            if window is None:
                logger.warning("unauthenticated audit table full: row suppressed client=%s", client)
                return False
            if window.written < self._max:
                self._windows[client] = _Window(window.started_at, window.written + 1, 0)
                return True
            self._windows[client] = _Window(
                window.started_at, window.written, window.suppressed + 1
            )
            if window.suppressed == 0:
                logger.warning(
                    "unauthenticated audit rows suppressed client=%s limit_per_minute=%d",
                    client,
                    self._max,
                )
            return False

    def _current(self, client: str, now: float) -> _Window | None:
        window = self._windows.get(client)
        if window is not None and now - window.started_at < SECONDS_PER_MINUTE:
            return window
        if window is not None and window.suppressed:
            logger.warning(
                "unauthenticated audit rows suppressed client=%s suppressed=%d in last window",
                client,
                window.suppressed,
            )
        if window is None and len(self._windows) >= self._max_clients:
            self._prune(now)
            if len(self._windows) >= self._max_clients:
                return None
        fresh = _Window(now, 0, 0)
        self._windows[client] = fresh
        return fresh

    def _prune(self, now: float) -> None:
        expired = [c for c, w in self._windows.items() if now - w.started_at >= SECONDS_PER_MINUTE]
        for client in expired:
            del self._windows[client]


@dataclass(frozen=True)
class _Bucket:
    tokens: float
    updated_at: float


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    retry_after_seconds: float = 0.0


class TokenBucketLimiter:
    def __init__(
        self,
        *,
        burst: int,
        per_minute: int,
        clock: Callable[[], float] = time.monotonic,
    ):
        if burst < 1 or per_minute < 1:
            raise ValueError("burst and per_minute must be at least 1")
        self._burst = float(burst)
        self._refill_per_second = per_minute / SECONDS_PER_MINUTE
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, _Bucket] = {}

    def check(self, subject: str) -> RateDecision:
        now = self._clock()
        with self._lock:
            bucket = self._buckets.get(subject, _Bucket(self._burst, now))
            elapsed = max(0.0, now - bucket.updated_at)
            tokens = min(self._burst, bucket.tokens + elapsed * self._refill_per_second)
            if tokens >= 1.0:
                self._buckets[subject] = _Bucket(tokens - 1.0, now)
                return RateDecision(allowed=True)
            self._buckets[subject] = _Bucket(tokens, now)
            wait = (1.0 - tokens) / self._refill_per_second
            return RateDecision(allowed=False, retry_after_seconds=wait)
