"""FastAPI app (port 8004): consistent envelope, validated input, no stack traces.

Every endpoint except /healthz needs the operator credential from the environment.
That covers approve/reject (they release money) and also run (it spends LLM budget and
can open refunds), listings (they expose customer data). An unset credential means the
API refuses with 503; it is never open.
"""

import hmac
import logging
import re
from typing import Any

from fastapi import Depends, FastAPI, Header, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from vh_agent.models import Approval, RunRecord
from vh_agent.repositories import (
    ApprovalAlreadyDecidedError,
    ApprovalNotFoundError,
    CaseAlreadyHandledError,
    CaseNotFoundError,
)
from vh_agent.service import CaseRunService, RunResult
from vh_agent.settings import AgentSettings

logger = logging.getLogger(__name__)

OPERATOR_ID_PATTERN = re.compile(r"^[A-Za-z0-9._@-]{1,64}$")
DEFAULT_RUNS_LIMIT = 50
MAX_RUNS_LIMIT = 200


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def envelope(data: Any = None, error: dict[str, str] | None = None) -> dict[str, Any]:
    return {"ok": error is None, "data": data, "error": error}


def _error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status, content=envelope(error={"code": code, "message": message})
    )


def approval_json(approval: Approval) -> dict[str, Any]:
    return approval.model_dump(mode="json")


def run_json(run: RunRecord) -> dict[str, Any]:
    return run.model_dump(mode="json", exclude={"trace"})


def result_json(result: RunResult) -> dict[str, Any]:
    reply = (
        result.execution.customer_reply
        if result.execution
        else result.resolution.action.customer_reply
    )
    return {
        "run": run_json(result.run),
        "case_status": result.case_status.value,
        "action": result.resolution.action.model_dump(mode="json"),
        "requires_approval": result.approval is not None and result.approval.decided_at is None,
        "approval": approval_json(result.approval) if result.approval else None,
        "execution": (
            {"kind": result.execution.kind, "detail": result.execution.detail}
            if result.execution
            else None
        ),
        "customer_reply": reply,
    }


def create_app(service: CaseRunService, settings: AgentSettings) -> FastAPI:
    app = FastAPI(title="Varejo Horizonte - case agent", version="0.1.0")
    _register_error_handlers(app)

    def operator(
        x_operator_token: str | None = Header(default=None),
        x_operator_id: str | None = Header(default=None),
    ) -> str:
        return authenticate(settings, x_operator_token, x_operator_id)

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return envelope({"status": "ok"})

    @app.post("/cases/{case_id}/run")
    def run_case(case_id: int = Path(ge=1), _op: str = Depends(operator)) -> dict[str, Any]:
        return envelope(result_json(service.run_case(case_id)))

    @app.get("/approvals")
    def list_approvals(_op: str = Depends(operator)) -> dict[str, Any]:
        return envelope([approval_json(a) for a in service.pending_approvals()])

    @app.post("/approvals/{approval_id}/approve")
    def approve(approval_id: int = Path(ge=1), op: str = Depends(operator)) -> dict[str, Any]:
        return envelope(result_json(service.approve(approval_id, op)))

    @app.post("/approvals/{approval_id}/reject")
    def reject(approval_id: int = Path(ge=1), op: str = Depends(operator)) -> dict[str, Any]:
        return envelope(result_json(service.reject(approval_id, op)))

    @app.get("/runs")
    def list_runs(
        limit: int = Query(default=DEFAULT_RUNS_LIMIT, ge=1, le=MAX_RUNS_LIMIT),
        _op: str = Depends(operator),
    ) -> dict[str, Any]:
        return envelope([run_json(r) for r in service.recent_runs(limit)])

    return app


def authenticate(settings: AgentSettings, token: str | None, operator_id: str | None) -> str:
    """Validate the operator credential (constant-time) and identity. Returns the identity."""
    expected = settings.operator_token
    if expected is None or not expected.get_secret_value():
        raise ApiError(
            503, "operator_credential_not_configured", "Operator credential not configured."
        )
    supplied = (token or "").encode("utf-8")
    if not hmac.compare_digest(supplied, expected.get_secret_value().encode("utf-8")):
        raise ApiError(401, "unauthorized", "Missing or invalid operator credential.")
    if operator_id is None or not OPERATOR_ID_PATTERN.match(operator_id):
        raise ApiError(400, "invalid_operator_id", "X-Operator-Id header is required (1-64 chars).")
    return operator_id


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, exc: ApiError) -> JSONResponse:
        return _error_response(exc.status, exc.code, exc.message)

    @app.exception_handler(CaseNotFoundError)
    async def _case_missing(_: Request, exc: CaseNotFoundError) -> JSONResponse:
        return _error_response(404, "case_not_found", str(exc))

    @app.exception_handler(CaseAlreadyHandledError)
    async def _already_handled(_: Request, exc: CaseAlreadyHandledError) -> JSONResponse:
        return _error_response(409, "case_already_handled", str(exc))

    @app.exception_handler(ApprovalNotFoundError)
    async def _approval_missing(_: Request, exc: ApprovalNotFoundError) -> JSONResponse:
        return _error_response(404, "approval_not_found", str(exc))

    @app.exception_handler(ApprovalAlreadyDecidedError)
    async def _decided(_: Request, exc: ApprovalAlreadyDecidedError) -> JSONResponse:
        return _error_response(409, "approval_already_decided", str(exc))

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        return _error_response(422, "validation_error", f"{where}: {first['msg']}")

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(exc.status_code, "http_error", str(exc.detail))

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled error", exc_info=exc)
        return _error_response(500, "internal_error", "Internal error. See server logs.")
