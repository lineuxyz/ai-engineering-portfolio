"""FastAPI app (port 8002): ``POST /ask`` and ``GET /healthz``.

P3 calls ``/ask`` with ``vh_core.contracts.AskRequest`` and receives ``AskResponse``.
Every error uses one envelope, ``{"error": {"code", "message", "details"?}}``, and never
carries a stack trace.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from vh_core.contracts import AskRequest, AskResponse
from vh_core.llm.base import LLMError

from vh_kb.answering.service import AnswerService
from vh_kb.settings import API_PORT
from vh_kb.wiring import build_service

logger = logging.getLogger(__name__)

MIN_QUESTION_CHARS = 3
HTTP_UNPROCESSABLE = 422
HTTP_BAD_GATEWAY = 502
HTTP_SERVER_ERROR = 500


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _error_body(code: str, message: str, details: list[dict[str, str]] | None = None) -> dict:
    error: dict[str, Any] = {"code": code, "message": message}
    if details:
        error["details"] = details
    return {"error": error}


def _validation_details(exc: RequestValidationError) -> list[dict[str, str]]:
    return [
        {"field": ".".join(str(part) for part in err["loc"]), "message": str(err["msg"])}
        for err in exc.errors()
    ]


def create_app(
    service: AnswerService | None = None,
    service_factory: Callable[[], AnswerService] = build_service,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.service = service if service is not None else service_factory()
        yield

    app = FastAPI(title="Varejo Horizonte knowledge base", version="0.1.0", lifespan=lifespan)
    _register_error_handlers(app)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/ask", response_model=AskResponse)
    def ask(request: AskRequest, http_request: Request) -> AskResponse:
        if len(request.question.strip()) < MIN_QUESTION_CHARS:
            raise ApiError(
                HTTP_UNPROCESSABLE,
                "validation_error",
                f"The question needs at least {MIN_QUESTION_CHARS} non-blank characters.",
            )
        answer_service: AnswerService = http_request.app.state.service
        try:
            return answer_service.ask(request)
        except LLMError as exc:
            logger.error("LLM failure while answering: %s: %s", type(exc).__name__, exc)
            raise ApiError(
                HTTP_BAD_GATEWAY,
                "llm_unavailable",
                "The answer service could not produce an answer. Try again shortly.",
            ) from exc

    return app


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(_error_body(exc.code, exc.message), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        body = _error_body("validation_error", "Invalid request.", _validation_details(exc))
        return JSONResponse(body, status_code=HTTP_UNPROCESSABLE)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            _error_body("http_error", str(exc.detail)), status_code=exc.status_code
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error: %s", exc)
        return JSONResponse(
            _error_body("internal_error", "Unexpected server error."),
            status_code=HTTP_SERVER_ERROR,
        )


if __name__ == "__main__":
    uvicorn.run(create_app(), host="0.0.0.0", port=API_PORT)  # noqa: S104
