"""Tool definitions shown to the model: READ tools plus the local terminal tool.

``abrir_reembolso`` is deliberately absent. Writes happen in code (executor.py),
after guardrails and, above the threshold, after a human approves.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from vh_core.contracts import ProposedAction, ToolName

PROPOSE_TOOL = "propor_acao"
READ_TOOLS = frozenset({ToolName.GET_ORDER.value, ToolName.QUERY_POLICY.value})
ORDER_ID_REGEX = r"^[0-9a-f]{32}$"
MAX_QUESTION_CHARS = 500


class GetOrderArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    order_id: str = Field(pattern=ORDER_ID_REGEX)


class QueryPolicyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    pergunta: str = Field(min_length=3, max_length=MAX_QUESTION_CHARS)


_ARG_MODELS: dict[str, type[BaseModel]] = {
    ToolName.GET_ORDER.value: GetOrderArgs,
    ToolName.QUERY_POLICY.value: QueryPolicyArgs,
}


def validate_read_args(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Validate model-supplied arguments before they reach a tool. Raises ValueError."""
    model = _ARG_MODELS.get(name)
    if model is None:
        raise ValueError(f"Ferramenta '{name}' não está disponível.")
    try:
        return model.model_validate(arguments).model_dump()
    except ValidationError as exc:
        raise ValueError(_first_error(exc)) from exc


def parse_proposal(arguments: dict[str, Any]) -> ProposedAction:
    """Validate ``propor_acao`` input. Raises ValueError with a message the model can act on."""
    try:
        return ProposedAction.model_validate(arguments)
    except ValidationError as exc:
        raise ValueError(_first_error(exc)) from exc


def _first_error(exc: ValidationError) -> str:
    first = exc.errors(include_url=False, include_context=False, include_input=False)[0]
    location = ".".join(str(part) for part in first["loc"]) or "input"
    return f"Argumento inválido em '{location}': {first['msg']}"


def tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "name": ToolName.GET_ORDER.value,
            "description": (
                "Busca o pedido do caso (itens, frete, valor pago, datas) e o total já "
                "reembolsado. Só aceita o pedido do caso em análise."
            ),
            "input_schema": GetOrderArgs.model_json_schema(),
        },
        {
            "name": ToolName.QUERY_POLICY.value,
            "description": (
                "Consulta a política da loja e a lei (CDC) na base de conhecimento. Devolve "
                "resposta com citações (chunk_id). Pergunte de forma específica."
            ),
            "input_schema": QueryPolicyArgs.model_json_schema(),
        },
        {
            "name": PROPOSE_TOOL,
            "description": (
                "Encerra a análise com a ação proposta: refund, reship, coupon ou escalate. "
                "Para refund/coupon informe amount em BRL com duas casas. Cite apenas "
                "chunk_id devolvidos por consultar_politica. customer_reply é a resposta ao "
                "cliente em português. Chame exatamente uma vez, ao final."
            ),
            "input_schema": ProposedAction.model_json_schema(),
        },
    ]
