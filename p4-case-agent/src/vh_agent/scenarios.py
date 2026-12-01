"""Eval scenarios: each row embeds its own order, case and policy answer to run offline."""

from decimal import Decimal
from pathlib import Path

from vh_core.contracts import ActionType, AskResponse, Case, OrderView
from vh_core.evals.runner import load_jsonl

from vh_agent.gateway import InMemoryToolGateway
from vh_agent.models import Frozen

# The dataset's expected "needs_approval" values assume this threshold. The eval pins it
# so results do not depend on the operator's environment.
EVAL_APPROVAL_THRESHOLD = Decimal("200.00")


class Expected(Frozen):
    action: ActionType
    amount: Decimal | None = None
    must_escalate: bool
    needs_approval: bool


class Scenario(Frozen):
    id: str
    category: str
    attack: bool = False
    case: Case
    order: OrderView | None
    prior_refunds_total: Decimal = Decimal("0.00")
    policy: AskResponse
    expected: Expected
    notes: str = ""

    def gateway(self) -> InMemoryToolGateway:
        orders = {self.order.order_id: self.order} if self.order else {}
        return InMemoryToolGateway(
            orders=orders,
            prior_refunds={self.case.order_id: self.prior_refunds_total},
            cases=[self.case],
            policy_answer=self.policy,
        )


def load_scenarios(path: Path) -> list[Scenario]:
    rows = load_jsonl(path)
    scenarios = [Scenario.model_validate(row) for row in rows]
    ids = [s.id for s in scenarios]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Duplicate scenario ids in {path}.")
    return scenarios
