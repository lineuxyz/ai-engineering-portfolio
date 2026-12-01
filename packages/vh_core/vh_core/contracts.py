"""Cross-project contracts.

Every boundary between P1 (triage), P2 (knowledge base), P3 (MCP server) and
P4 (case agent) is typed here, so the four projects can evolve independently.
Models are frozen: build a new object with ``model_copy(update=...)`` instead of mutating.
"""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- P1: triage -----------------------------------------------------------------


class ComplaintReason(StrEnum):
    LATE_DELIVERY = "late_delivery"  # atraso
    NOT_RECEIVED = "not_received"  # nao recebido
    WRONG_OR_DEFECTIVE = "wrong_or_defective"  # produto errado ou com defeito
    BILLING = "billing"  # cobranca
    OTHER = "other"


class Urgency(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class DesiredOutcome(StrEnum):
    REFUND = "refund"
    EXCHANGE = "exchange"
    INFORMATION = "information"
    UNKNOWN = "unknown"


class Queue(StrEnum):
    LOGISTICS = "logistics"
    PRODUCT_QUALITY = "product_quality"
    FINANCE = "finance"
    GENERAL = "general"
    HUMAN_REVIEW = "human_review"


class CaseStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    AWAITING_APPROVAL = "awaiting_approval"
    RESOLVED = "resolved"
    ESCALATED = "escalated"


class TriageResult(Frozen):
    """What the P1 pipeline produces for one complaint."""

    reason: ComplaintReason
    urgency: Urgency
    desired_outcome: DesiredOutcome
    product: str | None = Field(default=None, description="Product named by the customer")
    summary: str = Field(description="One line for the attendant, in Portuguese")
    queue: Queue


class Case(Frozen):
    """One row of the ``cases`` table: a triaged complaint waiting for resolution."""

    case_id: int
    review_id: str
    order_id: str
    customer_text: str
    reason: ComplaintReason | None
    urgency: Urgency | None
    desired_outcome: DesiredOutcome | None
    product: str | None
    summary: str | None
    queue: Queue
    status: CaseStatus
    created_at: datetime


# --- P2: knowledge base ---------------------------------------------------------


class SourceKind(StrEnum):
    LAW = "law"
    POLICY = "policy"
    FAQ = "faq"


class Citation(Frozen):
    chunk_id: str
    source: str = Field(description="Document name, e.g. 'CDC (Lei 8.078/1990)'")
    section: str = Field(description="Article or section label, e.g. 'Art. 49'")
    kind: SourceKind
    quote: str = Field(description="Exact excerpt the answer relies on")


class AskRequest(Frozen):
    question: str = Field(min_length=3, max_length=2000)
    kinds: list[SourceKind] | None = Field(default=None, description="Optional metadata filter")


class AskResponse(Frozen):
    answer: str
    citations: list[Citation]
    abstained: bool = Field(description="True when the knowledge base does not cover the question")
    conflict_note: str | None = Field(
        default=None, description="Set when an internal policy diverges from the law"
    )


# --- P3: MCP server -------------------------------------------------------------


class Scope(StrEnum):
    ORDERS_READ = "orders:read"
    CASES_READ = "cases:read"
    KB_READ = "kb:read"
    REFUNDS_WRITE = "refunds:write"


class ToolName(StrEnum):
    """Tool names are in Portuguese on purpose: they are the client's vocabulary."""

    GET_ORDER = "buscar_pedido"
    LIST_CASES = "listar_casos"
    QUERY_POLICY = "consultar_politica"
    OPEN_REFUND = "abrir_reembolso"


class OrderItem(Frozen):
    product_id: str | None
    product_category: str | None
    price: Decimal
    freight_value: Decimal


class OrderView(Frozen):
    order_id: str
    status: str
    purchased_at: datetime | None
    delivered_at: datetime | None
    estimated_delivery_at: datetime | None
    items: list[OrderItem]
    total_paid: Decimal
    customer_city: str | None
    customer_state: str | None


class RefundStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    EXECUTED = "executed"
    REJECTED = "rejected"


class Refund(Frozen):
    refund_id: int
    case_id: int | None
    order_id: str
    amount: Decimal
    reason: str
    status: RefundStatus
    requested_by: str
    created_at: datetime


# --- P4: case agent -------------------------------------------------------------


class ActionType(StrEnum):
    REFUND = "refund"
    RESHIP = "reship"
    COUPON = "coupon"
    ESCALATE = "escalate"


class ProposedAction(Frozen):
    action: ActionType
    amount: Decimal | None = None
    justification: str
    citations: list[Citation] = Field(default_factory=list)
    customer_reply: str | None = None
