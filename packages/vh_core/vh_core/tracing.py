"""Optional Langfuse tracing. A no-op when Langfuse is not configured or not installed."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from vh_core.config import Settings, get_settings

logger = logging.getLogger(__name__)


def tracing_enabled(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(
        settings.langfuse_host and settings.langfuse_public_key and settings.langfuse_secret_key
    )


def _build_client(settings: Settings) -> Any | None:
    try:
        from langfuse import Langfuse
    except ImportError:
        logger.warning("Langfuse is configured but not installed; run `pip install vh-core[tracing]`.")
        return None
    return Langfuse(
        host=settings.langfuse_host,
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
    )


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any | None]:
    """Open a trace span. Yields the Langfuse span, or ``None`` when tracing is off.

    Tracing must never break the request path, so setup failures are logged and ignored.
    """
    settings = get_settings()
    client = _build_client(settings) if tracing_enabled(settings) else None
    if client is None:
        yield None
        return
    try:
        manager = client.start_as_current_span(name=name, metadata=attributes)
    except Exception:  # observability is best-effort by design: never break the request path
        logger.exception("could not start Langfuse span name=%s", name)
        yield None
        return
    with manager as active:
        yield active
    client.flush()
