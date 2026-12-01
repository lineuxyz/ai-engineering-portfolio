"""One entry point for every tool call: rate limit, scope, validation, execution, audit.

Every path ends in exactly one audit row, including denied and invalid calls.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, cast

from pydantic import ValidationError
from vh_core.contracts import ToolName

from vh_mcp.access.verifier import ANONYMOUS_ACTOR, Principal
from vh_mcp.audit import AuditEntry, AuditSink, Outcome, record_safely, redact_arguments
from vh_mcp.constants import REQUIRED_SCOPE
from vh_mcp.ratelimit import TokenBucketLimiter
from vh_mcp.schemas import (
    INPUT_MODELS,
    GetOrderInput,
    ListCasesInput,
    OpenRefundInput,
    QueryPolicyInput,
    ToolInput,
    format_validation_error,
)
from vh_mcp.service import ToolFailure, ToolService, ToolSuccess

logger = logging.getLogger(__name__)

INTERNAL_ERROR_MESSAGE = (
    "Erro interno ao executar a ferramenta. Nada foi alterado de forma confirmada; "
    "tente novamente em instantes e, se persistir, avise o atendente."
)


@dataclass(frozen=True)
class ToolResult:
    payload: dict[str, Any]
    is_error: bool


def _error_payload(code: str, message: str) -> dict[str, Any]:
    return {"erro": {"codigo": code, "mensagem": message}}


Handler = Callable[[ToolInput, Principal], Awaitable[ToolSuccess]]


def _build_handlers(service: ToolService) -> dict[str, Handler]:
    """Each handler receives the model validated by ``INPUT_MODELS`` for its own tool."""
    return {
        ToolName.GET_ORDER: lambda args, _: service.get_order(cast(GetOrderInput, args)),
        ToolName.LIST_CASES: lambda args, _: service.list_cases(cast(ListCasesInput, args)),
        ToolName.QUERY_POLICY: lambda args, _: service.query_policy(cast(QueryPolicyInput, args)),
        ToolName.OPEN_REFUND: lambda args, who: service.open_refund(
            cast(OpenRefundInput, args), who.subject
        ),
    }


class ToolDispatcher:
    def __init__(self, service: ToolService, audit: AuditSink, limiter: TokenBucketLimiter):
        self._service = service
        self._audit = audit
        self._limiter = limiter
        self._handlers = _build_handlers(service)

    async def call(
        self, tool: str, raw_arguments: Mapping[str, Any], principal: Principal | None
    ) -> ToolResult:
        result, outcome, detail = await self._run(tool, raw_arguments, principal)
        record_safely(
            self._audit,
            AuditEntry(
                actor=principal.subject if principal else ANONYMOUS_ACTOR,
                scopes=tuple(sorted(principal.scopes)) if principal else (),
                tool=tool,
                arguments=redact_arguments(dict(raw_arguments)),
                outcome=outcome,
                detail=detail,
            ),
        )
        return result

    async def _run(
        self, tool: str, raw_arguments: Mapping[str, Any], principal: Principal | None
    ) -> tuple[ToolResult, Outcome, str | None]:
        if principal is None or tool not in self._handlers:
            return self._denied("nao_autenticado", "Autenticação necessária.", "no_principal")
        decision = self._limiter.check(principal.subject)
        if not decision.allowed:
            wait = max(1, round(decision.retry_after_seconds))
            return self._denied(
                "limite_de_taxa",
                f"Muitas chamadas em pouco tempo. Aguarde cerca de {wait} s e tente de novo.",
                "rate_limited",
            )
        required = REQUIRED_SCOPE[tool]
        if not principal.has_scope(required):
            return self._denied(
                "escopo_insuficiente",
                f"Acesso negado: a ferramenta '{tool}' exige o escopo '{required}', que este "
                "token não tem. Não tente de novo com o mesmo token: peça ao administrador "
                "uma credencial com esse escopo.",
                f"missing_scope={required}",
            )
        return await self._validate_and_execute(tool, raw_arguments, principal)

    @staticmethod
    def _denied(code: str, message: str, detail: str) -> tuple[ToolResult, Outcome, str | None]:
        return ToolResult(_error_payload(code, message), True), Outcome.DENIED, detail

    async def _validate_and_execute(
        self, tool: str, raw_arguments: Mapping[str, Any], principal: Principal
    ) -> tuple[ToolResult, Outcome, str | None]:
        try:
            parsed = INPUT_MODELS[tool].model_validate(dict(raw_arguments))
        except ValidationError as exc:
            fields = sorted({str(e["loc"][0]) if e["loc"] else "?" for e in exc.errors()})
            message = format_validation_error(tool, exc)
            result = ToolResult(_error_payload("argumentos_invalidos", message), True)
            return result, Outcome.INVALID, f"fields={','.join(fields)}"
        try:
            success = await self._handlers[tool](parsed, principal)
        except ToolFailure as failure:
            result = ToolResult(_error_payload(failure.code, failure.message), True)
            return result, failure.outcome, failure.code
        except Exception:
            logger.exception("tool crashed tool=%s actor=%s", tool, principal.subject)
            result = ToolResult(_error_payload("erro_interno", INTERNAL_ERROR_MESSAGE), True)
            return result, Outcome.ERROR, "unexpected_exception"
        return ToolResult(success.payload, False), Outcome.OK, success.detail
