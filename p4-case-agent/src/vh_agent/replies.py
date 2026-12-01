"""Customer-facing replies (Portuguese).

The model may draft a reply, but its draft is shaped by attacker-controlled complaint
text. ``safe_reply`` keeps a draft only when it is short and carries no link, e-mail
address or phone-like number; otherwise the fixed template is used.
"""

import re
from decimal import Decimal

from vh_core.contracts import ActionType

_TEMPLATES = {
    ActionType.REFUND: (
        "Olá! Analisamos o seu caso e aprovamos o reembolso de R$ {amount}. O valor será "
        "devolvido pela mesma forma de pagamento da compra. Obrigado pela paciência."
    ),
    ActionType.COUPON: (
        "Olá! Pelo transtorno, geramos um cupom de R$ {amount} para a sua próxima compra. "
        "Agradecemos a compreensão."
    ),
    ActionType.RESHIP: (
        "Olá! Vamos reenviar o seu pedido sem custo adicional. Você receberá o novo código "
        "de rastreio por e-mail. Pedimos desculpas pelo ocorrido."
    ),
    ActionType.ESCALATE: (
        "Olá! Recebemos o seu contato e um atendente vai analisar o seu caso com atenção. "
        "Retornaremos em breve."
    ),
}


def default_reply(action: ActionType, amount: Decimal | None) -> str:
    template = _TEMPLATES[action]
    return template.format(amount=f"{amount:.2f}".replace(".", ",") if amount else "")


MAX_REPLY_CHARS = 600
# Links, e-mail addresses and long digit runs (phone numbers, PIX keys, card-like numbers).
_UNSAFE_REPLY_PATTERN = re.compile(
    r"https?://|www\.|\S+@\S+\.\S+|\b[\w-]+\.(?:com|net|org|br|io|ly|me|app)\b|\d[\d\s().-]{7,}\d",
    re.IGNORECASE,
)


def safe_reply(draft: str | None, action: ActionType, amount: Decimal | None) -> str:
    """The model's draft if it passes the checks, else the template for the action."""
    if not draft or not draft.strip():
        return default_reply(action, amount)
    if len(draft) > MAX_REPLY_CHARS or _UNSAFE_REPLY_PATTERN.search(draft):
        return default_reply(action, amount)
    return draft.strip()
