import pytest
from vh_core.contracts import ComplaintReason, DesiredOutcome, Queue, Urgency

from vh_triage.baseline import KeywordBaseline


@pytest.fixture
def baseline() -> KeywordBaseline:
    return KeywordBaseline()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("O produto chegou com 15 dias de atraso.", ComplaintReason.LATE_DELIVERY),
        ("Demorou demais para chegar.", ComplaintReason.LATE_DELIVERY),
        ("Até hoje NÃO RECEBI meu pedido.", ComplaintReason.NOT_RECEIVED),
        ("Nunca chegou nada aqui em casa.", ComplaintReason.NOT_RECEIVED),
        ("Veio com defeito e não liga.", ComplaintReason.WRONG_OR_DEFECTIVE),
        ("Pedi azul e mandaram o produto errado.", ComplaintReason.WRONG_OR_DEFECTIVE),
        ("Fui cobrada duas vezes no cartão.", ComplaintReason.BILLING),
        ("Não gostei.", ComplaintReason.OTHER),
    ],
)
def test_baseline_classifies_reason_from_portuguese_keywords(baseline, text, expected):
    outcome = baseline.triage(text)

    assert outcome.result is not None
    assert outcome.result.reason == expected


def test_baseline_routes_through_the_shared_routing_table(baseline):
    outcome = baseline.triage("Fui cobrado em duplicidade.")

    assert outcome.queue == Queue.FINANCE
    assert outcome.result.queue == Queue.FINANCE


def test_baseline_has_zero_cost_one_attempt_and_measured_latency(baseline):
    outcome = baseline.triage("Chegou quebrado.")

    assert outcome.cost_usd == 0.0
    assert outcome.attempts == 1
    assert outcome.latency_ms >= 0.0
    assert outcome.system == "keyword"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Quero meu dinheiro de volta.", DesiredOutcome.REFUND),
        ("Exijo o reembolso total.", DesiredOutcome.REFUND),
        ("Quero trocar pela cor certa.", DesiredOutcome.EXCHANGE),
        ("Onde está meu pedido? Preciso de uma previsão.", DesiredOutcome.INFORMATION),
        ("Péssimo.", DesiredOutcome.UNKNOWN),
    ],
)
def test_baseline_extracts_desired_outcome(baseline, text, expected):
    assert baseline.triage(text).result.desired_outcome == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Vou procurar o Procon se não resolverem.", Urgency.HIGH),
        ("Isso é um golpe!", Urgency.HIGH),
        ("Chegou quebrado, quero trocar.", Urgency.MEDIUM),
        ("Não gostei.", Urgency.LOW),
    ],
)
def test_baseline_assigns_urgency(baseline, text, expected):
    assert baseline.triage(text).result.urgency == expected


def test_baseline_extracts_product_after_purchase_verb(baseline):
    outcome = baseline.triage("Comprei uma geladeira branca e ela chegou amassada.")

    assert outcome.result.product == "geladeira branca"


def test_baseline_leaves_product_empty_when_nothing_matches(baseline):
    assert baseline.triage("Péssimo atendimento.").result.product is None


def test_baseline_summary_is_one_portuguese_line_with_the_reason_label(baseline):
    outcome = baseline.triage("Produto veio errado.\nQuero trocar.")

    summary = outcome.result.summary
    assert "\n" not in summary
    assert summary.startswith("Produto errado ou com defeito")
