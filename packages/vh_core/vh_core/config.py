"""Environment-driven settings shared by every project (prefix ``VH_``)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "postgresql://vh:vh@localhost:5432/varejo_horizonte"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VH_", env_file=".env", extra="ignore", frozen=True)

    database_url: str = DEFAULT_DATABASE_URL

    # "anthropic" for real calls, "fake" for tests and offline demos.
    llm_provider: str = "anthropic"
    # Two tiers on purpose: comparing them is part of every eval.
    llm_model_small: str = "claude-haiku-5-5"
    llm_model_large: str = "claude-opus-5-5"

    # Service URLs used across projects.
    kb_url: str = "http://localhost:8002"
    mcp_url: str = "http://localhost:8003/mcp"

    # Langfuse is optional; tracing is a no-op when these are empty.
    langfuse_host: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
