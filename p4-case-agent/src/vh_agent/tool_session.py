"""Per-run tool access: argument checks, scope pinning, caching, trace and citation grounding.

A ``ToolSession`` is the only way the model's tool calls reach the gateway. It also
fetches the order itself (code, not model) so guardrails never depend on what the
model chose to look at.
"""

import logging
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError
from vh_core.contracts import AskResponse, Case, Citation, OrderView, ToolName
from vh_core.tracing import span

from vh_agent.gateway import ToolError, ToolGateway
from vh_agent.models import TraceEvent
from vh_agent.tool_defs import validate_read_args

logger = logging.getLogger(__name__)


class ForbiddenToolCall(ValueError):
    """The model asked for a tool or a target it is not allowed to use."""


class ToolSession:
    def __init__(self, gateway: ToolGateway, case: Case):
        self._gateway = gateway
        self._case = case
        self._order_payload: dict[str, Any] | None = None
        self._grounded: dict[str, Citation] = {}
        self._trace: list[TraceEvent] = []

    @property
    def trace(self) -> tuple[TraceEvent, ...]:
        return tuple(self._trace)

    @property
    def grounded_citations(self) -> dict[str, Citation]:
        return dict(self._grounded)

    def record(self, event: TraceEvent) -> None:
        self._trace.append(event)

    def fetch_order(self) -> tuple[OrderView, Decimal]:
        """Order and prior refunds for the case. Raises ``ToolError`` if unusable."""
        payload = self._order_payload or self._call(
            ToolName.GET_ORDER.value, {"order_id": self._case.order_id}
        )
        try:
            order = OrderView.model_validate(payload["pedido"])
            prior = Decimal(str(payload["reembolsos_anteriores_total"]))
        except (KeyError, ValidationError, InvalidOperation) as exc:
            raise ToolError("Resposta de buscar_pedido fora do contrato.") from exc
        self._order_payload = payload
        return order, prior

    def call_read(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Execute a model-requested READ tool. Raises ``ForbiddenToolCall`` / ``ToolError``."""
        try:
            checked = validate_read_args(name, arguments)
        except ValueError as exc:
            if name not in (ToolName.GET_ORDER.value, ToolName.QUERY_POLICY.value):
                raise ForbiddenToolCall(str(exc)) from exc
            raise
        if name == ToolName.GET_ORDER.value:
            return self._read_order(checked)
        result = self._call(name, checked)
        self._remember_citations(result)
        return result

    def _read_order(self, checked: dict[str, Any]) -> dict[str, Any]:
        if checked["order_id"] != self._case.order_id:
            raise ForbiddenToolCall("Só é permitido consultar o pedido do caso em análise.")
        self.fetch_order()
        assert self._order_payload is not None  # set by fetch_order
        return self._order_payload

    def _call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        with span(f"tool.{name}"):
            try:
                result = self._gateway.call(name, arguments)
            except ToolError as exc:
                self._trace.append(TraceEvent(kind="tool", name=name, detail={"error": str(exc)}))
                raise
        self._trace.append(TraceEvent(kind="tool", name=name, detail={"ok": True}))
        return result

    def _remember_citations(self, result: dict[str, Any]) -> None:
        try:
            answer = AskResponse.model_validate(
                {k: v for k, v in result.items() if k != "aviso_dados_nao_confiaveis"}
            )
        except ValidationError:
            logger.warning("consultar_politica returned a payload outside the AskResponse contract")
            return
        for citation in answer.citations:
            self._grounded[citation.chunk_id] = citation
