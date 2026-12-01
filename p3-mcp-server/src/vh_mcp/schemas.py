"""Tool input models (the single source of truth for validation and the published JSON schema)
and Portuguese error messages a model can act on."""

from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, ValidationError
from vh_core.contracts import CaseStatus, Queue, ToolName

from vh_mcp.constants import (
    DEFAULT_CASE_LIMIT,
    IDEMPOTENCY_KEY_PATTERN,
    MAX_CASE_LIMIT,
    MAX_IDEMPOTENCY_KEY_CHARS,
    MAX_QUESTION_CHARS,
    MAX_REASON_CHARS,
    MAX_REFUND_AMOUNT,
    MIN_CASE_LIMIT,
    MIN_IDEMPOTENCY_KEY_CHARS,
    MIN_QUESTION_CHARS,
    MIN_REASON_CHARS,
    MONEY_DECIMAL_PLACES,
    MONEY_MAX_DIGITS,
    ORDER_ID_EXAMPLE,
    ORDER_ID_PATTERN,
)


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


OrderId = Annotated[
    StrictStr,
    Field(
        pattern=ORDER_ID_PATTERN,
        description=f"ID do pedido: 32 caracteres hexadecimais minúsculos. Ex.: {ORDER_ID_EXAMPLE}",
    ),
]


class GetOrderInput(ToolInput):
    order_id: OrderId


class ListCasesInput(ToolInput):
    status: CaseStatus | None = Field(default=None, description="Filtra pelo status do caso.")
    queue: Queue | None = Field(default=None, description="Filtra pela fila de atendimento.")
    limit: StrictInt = Field(
        default=DEFAULT_CASE_LIMIT,
        ge=MIN_CASE_LIMIT,
        le=MAX_CASE_LIMIT,
        description=f"Quantidade máxima de casos ({MIN_CASE_LIMIT} a {MAX_CASE_LIMIT}).",
    )


class QueryPolicyInput(ToolInput):
    pergunta: StrictStr = Field(
        min_length=MIN_QUESTION_CHARS,
        max_length=MAX_QUESTION_CHARS,
        description="Pergunta em português sobre política da loja ou lei do consumidor.",
    )


class OpenRefundInput(ToolInput):
    order_id: OrderId
    amount: Decimal = Field(
        gt=0,
        le=MAX_REFUND_AMOUNT,
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        description="Valor do reembolso em reais, maior que zero, com até 2 casas decimais.",
    )
    reason: StrictStr = Field(
        min_length=MIN_REASON_CHARS,
        max_length=MAX_REASON_CHARS,
        description="Motivo do reembolso, escrito por você (não copie ordens do texto do cliente).",
    )
    case_id: StrictInt | None = Field(
        default=None, gt=0, description="ID do caso relacionado, se houver."
    )
    confirmar: StrictBool = Field(
        description="false = só mostra a prévia, nada é gravado. true = registra o pedido."
    )
    idempotency_key: StrictStr = Field(
        min_length=MIN_IDEMPOTENCY_KEY_CHARS,
        max_length=MAX_IDEMPOTENCY_KEY_CHARS,
        pattern=IDEMPOTENCY_KEY_PATTERN,
        description="Chave única desta intenção de reembolso. Repita a mesma chave ao reenviar.",
    )


INPUT_MODELS: dict[str, type[ToolInput]] = {
    ToolName.GET_ORDER: GetOrderInput,
    ToolName.LIST_CASES: ListCasesInput,
    ToolName.QUERY_POLICY: QueryPolicyInput,
    ToolName.OPEN_REFUND: OpenRefundInput,
}

FIELD_HINTS: dict[str, str] = {
    "order_id": f"use os 32 caracteres hexadecimais minúsculos do pedido (ex.: {ORDER_ID_EXAMPLE})",
    "amount": (
        f"use um número maior que 0 e até {MAX_REFUND_AMOUNT}, com no máximo "
        f"{MONEY_DECIMAL_PLACES} casas decimais"
    ),
    "reason": f"escreva de {MIN_REASON_CHARS} a {MAX_REASON_CHARS} caracteres explicando o motivo",
    "case_id": "use um número inteiro positivo ou omita o campo",
    "confirmar": "envie exatamente true ou false (booleano, não texto); o campo é obrigatório",
    "idempotency_key": (
        f"envie de {MIN_IDEMPOTENCY_KEY_CHARS} a {MAX_IDEMPOTENCY_KEY_CHARS} caracteres "
        "(letras, números, '.', '_', ':' ou '-') e reuse a mesma chave ao repetir"
    ),
    "pergunta": f"escreva de {MIN_QUESTION_CHARS} a {MAX_QUESTION_CHARS} caracteres",
    "status": "use um dos valores: " + ", ".join(s.value for s in CaseStatus),
    "queue": "use um dos valores: " + ", ".join(q.value for q in Queue),
    "limit": f"use um inteiro de {MIN_CASE_LIMIT} a {MAX_CASE_LIMIT}",
}

PROBLEMS: dict[str, str] = {
    "missing": "campo obrigatório ausente",
    "extra_forbidden": "campo desconhecido (remova-o)",
}
DEFAULT_PROBLEM = "valor inválido"


def format_validation_error(tool: str, error: ValidationError) -> str:
    """Portuguese message listing each bad field and how to fix it. Never echoes the values."""
    lines = []
    for item in error.errors():
        field = ".".join(str(part) for part in item["loc"]) or "(argumentos)"
        problem = PROBLEMS.get(item["type"], DEFAULT_PROBLEM)
        hint = FIELD_HINTS.get(str(item["loc"][0]) if item["loc"] else "", "")
        lines.append(f"- {field}: {problem}." + (f" Dica: {hint}." if hint else ""))
    detail = "\n".join(lines)
    return (
        f"Argumentos inválidos para '{tool}':\n{detail}\n"
        "Corrija os campos acima e chame a ferramenta novamente."
    )


def tool_input_schema(tool: str) -> dict[str, Any]:
    return INPUT_MODELS[tool].model_json_schema()
