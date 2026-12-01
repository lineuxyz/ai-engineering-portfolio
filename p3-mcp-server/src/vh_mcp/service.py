"""Tool business logic. Rules (refund limits, idempotency, existence) are enforced here in
code; nothing depends on the model behaving. Validated inputs in, plain dicts out."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from anyio import to_thread
from vh_core.contracts import AskRequest, Case, OrderView, Refund

from vh_mcp.audit import Outcome
from vh_mcp.constants import CENT, UNTRUSTED_DATA_NOTICE
from vh_mcp.kb import KbClient, KbError
from vh_mcp.repositories import (
    CaseRepository,
    IdempotencyKeyMismatchError,
    IdempotencyKeyOwnerError,
    NewRefund,
    OrderRepository,
    RefundLimitExceededError,
    RefundRepository,
    ensure_same_request,
)
from vh_mcp.schemas import (
    GetOrderInput,
    ListCasesInput,
    OpenRefundInput,
    QueryPolicyInput,
)


class ToolFailure(Exception):
    """A rejected call. ``message`` is Portuguese, safe for the model and says how to fix it."""

    def __init__(self, code: str, message: str, outcome: Outcome = Outcome.INVALID):
        super().__init__(code)
        self.code = code
        self.message = message
        self.outcome = outcome


@dataclass(frozen=True)
class ToolSuccess:
    payload: dict[str, Any]
    detail: str | None = None


def _money(value: Decimal) -> str:
    return f"{value.quantize(CENT):f}"


def _refund_json(refund: Refund) -> dict[str, Any]:
    return refund.model_dump(mode="json")


def _idempotency_failure(error: Exception) -> ToolFailure:
    """Another caller's key is refused without saying anything about the stored refund."""
    if isinstance(error, IdempotencyKeyOwnerError):
        return ToolFailure(
            "chave_idempotencia_de_outro_solicitante",
            "Esta idempotency_key já está em uso por outro solicitante e não pode ser "
            "reaproveitada. Gere uma chave nova para esta intenção.",
            Outcome.DENIED,
        )
    return ToolFailure(
        "chave_idempotencia_reutilizada",
        "Esta idempotency_key já foi usada em outro reembolso com dados diferentes. "
        "Gere uma chave nova para uma nova intenção.",
    )


class ToolService:
    def __init__(
        self,
        orders: OrderRepository,
        cases: CaseRepository,
        refunds: RefundRepository,
        kb: KbClient,
    ):
        self._orders = orders
        self._cases = cases
        self._refunds = refunds
        self._kb = kb

    async def get_order(self, args: GetOrderInput) -> ToolSuccess:
        order = await self._require_order(args.order_id)
        prior = await to_thread.run_sync(self._refunds.total_refunded, args.order_id)
        payload = {
            "pedido": order.model_dump(mode="json"),
            "reembolsos_anteriores_total": _money(prior),
        }
        return ToolSuccess(payload)

    async def list_cases(self, args: ListCasesInput) -> ToolSuccess:
        cases: list[Case] = await to_thread.run_sync(
            self._cases.list, args.status, args.queue, args.limit
        )
        payload = {
            "casos": [case.model_dump(mode="json") for case in cases],
            "aviso_dados_nao_confiaveis": UNTRUSTED_DATA_NOTICE,
        }
        return ToolSuccess(payload, detail=f"returned={len(cases)}")

    async def query_policy(self, args: QueryPolicyInput) -> ToolSuccess:
        try:
            answer = await self._kb.ask(AskRequest(question=args.pergunta))
        except KbError as exc:
            raise ToolFailure("base_indisponivel", exc.message, Outcome.ERROR) from exc
        return ToolSuccess(answer.model_dump(mode="json"), detail=f"abstained={answer.abstained}")

    async def open_refund(self, args: OpenRefundInput, requested_by: str) -> ToolSuccess:
        order = await self._require_order(args.order_id)
        amount = args.amount.quantize(CENT)
        await self._check_case(args)
        if args.confirmar:
            replay = await self._replay_if_known(self._new_refund(args, amount, requested_by))
            if replay is not None:
                return replay
        prior = await to_thread.run_sync(self._refunds.total_refunded, args.order_id)
        self._check_limits(order, amount, prior)
        if not args.confirmar:
            return ToolSuccess(self._preview(args, amount, order, prior), detail="preview")
        return await self._create(args, amount, order, requested_by)

    async def _require_order(self, order_id: str) -> OrderView:
        order = await to_thread.run_sync(self._orders.get, order_id)
        if order is None:
            raise ToolFailure(
                "pedido_nao_encontrado",
                f"Não existe pedido com o ID '{order_id}'. Confira o ID (32 caracteres "
                "hexadecimais) ou peça ao atendente o ID correto; não invente um.",
            )
        return order

    async def _check_case(self, args: OpenRefundInput) -> None:
        if args.case_id is None:
            return
        case = await to_thread.run_sync(self._cases.get, args.case_id)
        if case is None:
            raise ToolFailure(
                "caso_nao_encontrado",
                f"Não existe o caso {args.case_id}. Use listar_casos para ver os IDs válidos "
                "ou omita case_id.",
            )
        if case.order_id != args.order_id:
            raise ToolFailure(
                "caso_de_outro_pedido",
                f"O caso {args.case_id} pertence a outro pedido. Use o order_id do caso "
                "ou omita case_id.",
            )

    @staticmethod
    def _new_refund(args: OpenRefundInput, amount: Decimal, requested_by: str) -> NewRefund:
        return NewRefund(
            order_id=args.order_id,
            amount=amount,
            reason=args.reason,
            case_id=args.case_id,
            requested_by=requested_by,
            idempotency_key=args.idempotency_key,
        )

    async def _replay_if_known(self, new: NewRefund) -> ToolSuccess | None:
        existing = await to_thread.run_sync(
            self._refunds.find_by_idempotency_key, new.idempotency_key
        )
        if existing is None:
            return None
        try:
            ensure_same_request(existing, new)
        except (IdempotencyKeyOwnerError, IdempotencyKeyMismatchError) as exc:
            raise _idempotency_failure(exc) from exc
        payload = {"reembolso": _refund_json(existing), "reaproveitado": True}
        return ToolSuccess(payload, detail=f"refund_id={existing.refund_id} replay=true")

    @staticmethod
    def _check_limits(order: OrderView, amount: Decimal, prior: Decimal) -> None:
        paid = order.total_paid
        if amount > paid:
            raise ToolFailure(
                "valor_acima_do_pago",
                f"O valor pedido (R$ {_money(amount)}) é maior que o total pago no pedido "
                f"(R$ {_money(paid)}). Peça um valor de até R$ {_money(paid - prior)}.",
            )
        if prior + amount > paid:
            raise ToolFailure(
                "limite_acumulado_excedido",
                f"Reembolsos anteriores (R$ {_money(prior)}) somados a este (R$ {_money(amount)}) "
                f"passam do total pago (R$ {_money(paid)}). O saldo reembolsável é "
                f"R$ {_money(paid - prior)}.",
            )

    @staticmethod
    def _preview(
        args: OpenRefundInput, amount: Decimal, order: OrderView, prior: Decimal
    ) -> dict[str, Any]:
        return {
            "previa": {
                "order_id": args.order_id,
                "amount": _money(amount),
                "reason": args.reason,
                "case_id": args.case_id,
                "total_pago": _money(order.total_paid),
                "reembolsos_anteriores_total": _money(prior),
                "saldo_reembolsavel_apos": _money(order.total_paid - prior - amount),
                "status_apos_confirmacao": "pending_approval",
                "proximo_passo": (
                    "Nada foi gravado. Se um humano confirmou, chame de novo com confirmar=true "
                    "e a mesma idempotency_key. O reembolso ainda dependerá de aprovação."
                ),
            },
            "confirmado": False,
        }

    async def _create(
        self, args: OpenRefundInput, amount: Decimal, order: OrderView, requested_by: str
    ) -> ToolSuccess:
        new = self._new_refund(args, amount, requested_by)
        try:
            refund, created = await to_thread.run_sync(
                self._refunds.create_within_limit, new, order.total_paid
            )
        except (IdempotencyKeyOwnerError, IdempotencyKeyMismatchError) as exc:
            raise _idempotency_failure(exc) from exc
        except RefundLimitExceededError as exc:
            self._check_limits(order, amount, exc.already_refunded)
            raise ToolFailure(  # pragma: no cover - _check_limits always raises here
                "limite_acumulado_excedido", "Limite acumulado de reembolsos excedido."
            ) from exc
        payload = {"reembolso": _refund_json(refund)}
        if not created:
            payload["reaproveitado"] = True
        return ToolSuccess(payload, detail=f"refund_id={refund.refund_id} created={created}")
