"""Agent settings (``VH_AGENT_*`` environment variables). No secret has a default."""

from decimal import Decimal
from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

API_PORT = 8004
PANEL_PORT = 8504

# Defaults below are configuration, not results: calibrate them with the client.
DEFAULT_APPROVAL_THRESHOLD_BRL = Decimal("200.00")
DEFAULT_MAX_STEPS = 8
DEFAULT_MAX_COST_USD = 0.25


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VH_AGENT_", env_file=".env", extra="ignore", frozen=True
    )

    # Above this value (BRL) nothing is executed until a human approves.
    approval_threshold_brl: Decimal = DEFAULT_APPROVAL_THRESHOLD_BRL
    max_steps: int = DEFAULT_MAX_STEPS
    max_cost_usd: float = DEFAULT_MAX_COST_USD
    # Empty means "use vh_core llm_model_small".
    model: str = ""
    # Credential required by every endpoint except /healthz. Unset: the API refuses
    # (503) instead of opening up.
    operator_token: SecretStr | None = None
    # Bearer token the MCP client presents to the P3 server.
    mcp_token: SecretStr | None = None


@lru_cache
def get_agent_settings() -> AgentSettings:
    return AgentSettings()
