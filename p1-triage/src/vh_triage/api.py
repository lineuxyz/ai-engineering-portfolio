"""FastAPI service (port 8001). Every response, errors included, uses one envelope."""

import logging
import os
from collections.abc import Callable
from functools import cache
from typing import Annotated, Any, Generic, TypeVar

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException
from vh_core.contracts import Case, CaseStatus, Queue, TriageResult
from vh_core.llm.base import LLMError

from vh_triage.factory import TriageSystem, build_system
from vh_triage.repository import (
    DEFAULT_CASE_LIMIT,
    MAX_CASE_LIMIT,
    CaseRepository,
    RepositoryError,
)

logger = logging.getLogger(__name__)

MAX_TEXT_CHARS = 4000
MAX_ORDER_ID_CHARS = 64
ORDER_ID_PATTERN = r"^[A-Za-z0-9_-]+$"
DEFAULT_API_SYSTEM = "zero-shot-small"
API_SYSTEM_ENV = "VH_TRIAGE_API_SYSTEM"

STATUS_UNPROCESSABLE = 422
STATUS_BAD_GATEWAY = 502
STATUS_UNAVAILABLE = 503
STATUS_SERVER_ERROR = 500
LLM_UNAVAILABLE_MESSAGE = "The language model is unavailable. Try again shortly."
INTERNAL_ERROR_MESSAGE = "Internal server error."

T = TypeVar("T")
SystemProvider = Callable[[], TriageSystem]


class Envelope(BaseModel, Generic[T]):
    success: bool
    data: T | None = None
    error: str | None = None
    meta: dict[str, Any] | None = None


class TriageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    order_id: str | None = Field(
        default=None, max_length=MAX_ORDER_ID_CHARS, pattern=ORDER_ID_PATTERN
    )

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must not be blank")
        return value


class TriageResponse(BaseModel):
    result: TriageResult | None
    queue: Queue
    needs_human_review: bool
    system: str
    cost_usd: float
    latency_ms: float
    attempts: int


def ok(data: Any, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"success": True, "data": data, "error": None, "meta": meta}


def failure(status_code: int, message: str) -> JSONResponse:
    body = {"success": False, "data": None, "error": message, "meta": None}
    return JSONResponse(status_code=status_code, content=body)


def _validation_message(exc: RequestValidationError) -> str:
    """Field and reason only: the submitted input is never echoed back."""
    parts = [
        f"{'.'.join(str(p) for p in e['loc'][1:]) or 'body'}: {e['msg']}" for e in exc.errors()
    ]
    return "Invalid request. " + "; ".join(parts)


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        return failure(STATUS_UNPROCESSABLE, _validation_message(exc))

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return failure(exc.status_code, str(exc.detail))

    @app.exception_handler(RepositoryError)
    async def _storage(_: Request, exc: RepositoryError) -> JSONResponse:
        return failure(STATUS_UNAVAILABLE, str(exc))

    @app.exception_handler(LLMError)
    async def _llm(_: Request, exc: LLMError) -> JSONResponse:
        logger.error("llm unavailable error=%s", exc)
        return failure(STATUS_BAD_GATEWAY, LLM_UNAVAILABLE_MESSAGE)

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", exc_info=exc)
        return failure(STATUS_SERVER_ERROR, INTERNAL_ERROR_MESSAGE)


def create_app(system_provider: SystemProvider, repository: CaseRepository) -> FastAPI:
    app = FastAPI(title="Varejo Horizonte - complaint triage", version="0.1.0")
    _register_error_handlers(app)

    @app.get("/healthz", response_model=Envelope[dict[str, str]])
    def healthz() -> dict[str, Any]:
        return ok({"status": "ok"})

    @app.post("/triage", response_model=Envelope[TriageResponse])
    def triage(request: TriageRequest) -> dict[str, Any]:
        outcome = system_provider().triage(request.text)
        data = TriageResponse(
            result=outcome.result,
            queue=outcome.queue,
            needs_human_review=outcome.needs_human_review,
            system=outcome.system,
            cost_usd=outcome.cost_usd,
            latency_ms=outcome.latency_ms,
            attempts=outcome.attempts,
        )
        return ok(data)

    @app.get("/cases", response_model=Envelope[list[Case]])
    def cases(
        queue: Queue | None = None,
        status: CaseStatus | None = None,
        limit: Annotated[int, Query(ge=1, le=MAX_CASE_LIMIT)] = DEFAULT_CASE_LIMIT,
    ) -> dict[str, Any]:
        found = repository.list_cases(queue=queue, status=status, limit=limit)
        return ok(found, meta={"count": len(found), "limit": limit})

    return app


def create_default_app() -> FastAPI:
    """Entry point for ``uvicorn --factory``. The LLM client is built on first use, so the
    service starts (and /healthz answers) even before credentials are configured."""
    from vh_core.db import connect

    from vh_triage.postgres import PostgresCaseRepository

    system_name = os.environ.get(API_SYSTEM_ENV, DEFAULT_API_SYSTEM)

    @cache
    def provider() -> TriageSystem:
        return build_system(system_name)

    return create_app(provider, PostgresCaseRepository(connect))
