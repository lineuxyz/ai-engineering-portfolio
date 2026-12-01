"""Builds the configured ``LLMClient``. Adding a provider means adding one branch here."""

from vh_core.config import Settings, get_settings
from vh_core.llm.base import LLMClient

SUPPORTED_PROVIDERS = ("anthropic",)


def build_llm(settings: Settings | None = None) -> LLMClient:
    settings = settings or get_settings()
    if settings.llm_provider == "anthropic":
        from vh_core.llm.anthropic_client import AnthropicLLM

        return AnthropicLLM()
    raise ValueError(
        f"Unsupported VH_LLM_PROVIDER '{settings.llm_provider}'. "
        f"Supported: {', '.join(SUPPORTED_PROVIDERS)}. Tests should inject FakeLLM directly."
    )
