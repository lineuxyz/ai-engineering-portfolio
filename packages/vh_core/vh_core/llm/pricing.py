"""USD prices per million tokens. Verified against Anthropic's price list on 2026-11-03.

Re-check before publishing eval numbers: https://platform.claude.com/docs/en/pricing
"""

from dataclasses import dataclass

from vh_core.llm.base import Usage

TOKENS_PER_MILLION = 1_000_000
CACHE_WRITE_MULTIPLIER = 1.25
DEFAULT_CACHE_READ_MULTIPLIER = 0.1


@dataclass(frozen=True)
class ModelPrice:
    input_per_mtok: float
    output_per_mtok: float
    cache_read_per_mtok: float | None = None

    @property
    def cache_read(self) -> float:
        if self.cache_read_per_mtok is not None:
            return self.cache_read_per_mtok
        return self.input_per_mtok * DEFAULT_CACHE_READ_MULTIPLIER


PRICES: dict[str, ModelPrice] = {
    "claude-haiku-5-5": ModelPrice(0.10, 0.50),
    "claude-sonnet-5-5": ModelPrice(2.00, 10.00, 0.10),
    "claude-opus-5-5": ModelPrice(4.00, 20.00, 0.20),
    "claude-fable-5-2": ModelPrice(8.00, 40.00, 0.20),
    "fake": ModelPrice(0.0, 0.0),
}


class UnknownModelPriceError(KeyError):
    pass


def cost_usd(model: str, usage: Usage) -> float:
    """Cost of one call. Raises instead of guessing when the model has no price."""
    try:
        price = PRICES[model]
    except KeyError as exc:
        raise UnknownModelPriceError(
            f"No price registered for model '{model}'. Add it to vh_core.llm.pricing.PRICES."
        ) from exc
    total = (
        usage.input_tokens * price.input_per_mtok
        + usage.output_tokens * price.output_per_mtok
        + usage.cache_read_tokens * price.cache_read
        + usage.cache_write_tokens * price.input_per_mtok * CACHE_WRITE_MULTIPLIER
    )
    return total / TOKENS_PER_MILLION
