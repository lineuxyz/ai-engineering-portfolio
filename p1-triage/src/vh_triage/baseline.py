"""Keyword/regex baseline: pure Python, zero cost. The bar the LLM systems must beat."""

import re
import time
import unicodedata

from vh_core.contracts import ComplaintReason, DesiredOutcome, Urgency

from vh_triage.routing import build_result, route
from vh_triage.schema import MAX_PRODUCT_CHARS, TriageExtraction, TriageOutcome

SYSTEM_NAME = "keyword"
MS_PER_SECOND = 1000.0
SUMMARY_EXCERPT_CHARS = 110
MAX_PRODUCT_WORDS = 4

REASON_LABELS_PT = {
    ComplaintReason.LATE_DELIVERY: "Atraso na entrega",
    ComplaintReason.NOT_RECEIVED: "Pedido não recebido",
    ComplaintReason.WRONG_OR_DEFECTIVE: "Produto errado ou com defeito",
    ComplaintReason.BILLING: "Problema de cobrança",
    ComplaintReason.OTHER: "Outro motivo",
}

# Order matters: the first matching rule wins. Patterns run on accent-free lowercase text.
REASON_RULES: tuple[tuple[ComplaintReason, re.Pattern[str]], ...] = (
    (
        ComplaintReason.BILLING,
        re.compile(r"cobrad|cobranca|estorno|fatura|debitar|debitaram|cartao.*(duas|dobro)"),
    ),
    (
        ComplaintReason.NOT_RECEIVED,
        re.compile(
            r"nao (recebi|chegou|foi entregue|entregaram)|nunca (chegou|recebi)|"
            r"nada de chegar|extravi|cancelaram meu pedido|ate hoje nao"
        ),
    ),
    (
        ComplaintReason.LATE_DELIVERY,
        re.compile(r"atras|demor|fora do prazo|passou do prazo|so chegou|chegou depois"),
    ),
    (
        ComplaintReason.WRONG_OR_DEFECTIVE,
        re.compile(
            r"errad|defeit|quebrad|danificad|amassad|nao (liga|funciona)|diferente do|"
            r"faltando|falsific|trocaram|veio outro"
        ),
    ),
)

HIGH_URGENCY = re.compile(
    r"procon|justica|processo|advogad|golpe|fraude|urgente|reclame aqui|policia|inadmissivel"
)
REFUND = re.compile(
    r"reembols|dinheiro de volta|estorno|valor de volta|devolv\w+ (o )?(meu )?(dinheiro|valor)"
)
EXCHANGE = re.compile(r"troca|trocar|substitu|enviar (outro|um novo)|mandar outro")
INFORMATION = re.compile(
    r"onde (esta|fica)|cade|previsao|quando (chega|vai chegar)|informac|rastre"
)
PRODUCT = re.compile(
    r"(?:comprei|pedi|recebi|adquiri)\s+(?:um|uma|o|a|os|as|uns|umas)\s+"
    r"([a-z0-9À-ÿ][a-z0-9À-ÿ ]*?)"
    r"(?=\s+(?:e|mas|que|porem|e a|e o|chegou|veio)\b|[,.;!?\n]|$)",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    """Lowercase and strip accents so rules do not depend on how the customer typed."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def classify_reason(normalized: str) -> ComplaintReason:
    for reason, pattern in REASON_RULES:
        if pattern.search(normalized):
            return reason
    return ComplaintReason.OTHER


def classify_urgency(normalized: str, reason: ComplaintReason) -> Urgency:
    if HIGH_URGENCY.search(normalized):
        return Urgency.HIGH
    return Urgency.LOW if reason == ComplaintReason.OTHER else Urgency.MEDIUM


def classify_outcome(normalized: str) -> DesiredOutcome:
    for outcome, pattern in (
        (DesiredOutcome.REFUND, REFUND),
        (DesiredOutcome.EXCHANGE, EXCHANGE),
        (DesiredOutcome.INFORMATION, INFORMATION),
    ):
        if pattern.search(normalized):
            return outcome
    return DesiredOutcome.UNKNOWN


def extract_product(text: str) -> str | None:
    match = PRODUCT.search(text)
    if not match:
        return None
    words = match.group(1).split()[:MAX_PRODUCT_WORDS]
    return " ".join(words)[:MAX_PRODUCT_CHARS] or None


def summarise(reason: ComplaintReason, text: str) -> str:
    excerpt = " ".join(text.split())[:SUMMARY_EXCERPT_CHARS]
    return f"{REASON_LABELS_PT[reason]}: {excerpt}"


class KeywordBaseline:
    name = SYSTEM_NAME

    def triage(self, text: str) -> TriageOutcome:
        started = time.perf_counter()
        normalized = normalize(text)
        reason = classify_reason(normalized)
        extraction = TriageExtraction(
            reason=reason,
            urgency=classify_urgency(normalized, reason),
            desired_outcome=classify_outcome(normalized),
            product=extract_product(text),
            summary=summarise(reason, text),
        )
        latency_ms = (time.perf_counter() - started) * MS_PER_SECOND
        return TriageOutcome(
            system=self.name,
            queue=route(reason),
            result=build_result(extraction),
            cost_usd=0.0,
            latency_ms=latency_ms,
            attempts=1,
        )
