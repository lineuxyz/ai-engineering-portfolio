"""Environment-driven settings (prefix ``VH_MCP_``). Nothing here has a secret default."""

from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from vh_mcp.constants import DEFAULT_PORT, MCP_PATH

DEFAULT_RATE_BURST = 20
DEFAULT_RATE_PER_MINUTE = 60
DEFAULT_KB_TIMEOUT_SECONDS = 10.0
DEFAULT_ALGORITHMS = ("RS256", "ES256")
# PyJWT itself refuses other schemes (file://, ftp://); plain http is meant for local dev only.
ALLOWED_JWKS_SCHEMES = ("https", "http")
# JWT algorithms that must never be accepted, whatever the environment says.
FORBIDDEN_ALGORITHMS = frozenset({"none", "HS256", "HS384", "HS512"})


class ConfigError(ValueError):
    """The server was configured in a way it cannot run safely with."""


class McpSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VH_MCP_", env_file=".env", extra="ignore", frozen=True
    )

    # Managed OAuth provider (the server only validates tokens, it never issues them).
    issuer: str = Field(
        description="Expected `iss` claim; also advertised as the authorization server."
    )
    audience: str = Field(description="Expected `aud` claim: this server's resource identifier.")
    jwks_url: str = Field(description="Where the provider publishes its signing keys.")
    algorithms: tuple[str, ...] = DEFAULT_ALGORITHMS

    # Public URL of the /mcp endpoint, used in the protected-resource metadata.
    resource_url: str = f"http://localhost:{DEFAULT_PORT}{MCP_PATH}"

    host: str = "0.0.0.0"  # noqa: S104 - container entrypoint; the platform terminates TLS.
    port: int = DEFAULT_PORT

    policy_dir: Path = Path("policies")
    description_version: str = "v2"
    # "memory" seeds repositories from the synthetic Olist fixtures; "postgres" is production.
    storage: str = "postgres"
    database_url: str = ""

    rate_limit_burst: int = DEFAULT_RATE_BURST
    rate_limit_per_minute: int = DEFAULT_RATE_PER_MINUTE

    kb_url: str = "http://localhost:8002"
    kb_timeout_seconds: float = DEFAULT_KB_TIMEOUT_SECONDS

    @field_validator("algorithms")
    @classmethod
    def _reject_unsafe_algorithms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unsafe = FORBIDDEN_ALGORITHMS & set(value)
        if unsafe:
            raise ValueError(f"unsafe JWT algorithms are not allowed: {sorted(unsafe)}")
        if not value:
            raise ValueError("at least one JWT algorithm is required")
        return value

    @field_validator("jwks_url")
    @classmethod
    def _check_jwks_scheme(cls, value: str) -> str:
        if urlparse(value).scheme not in ALLOWED_JWKS_SCHEMES:
            raise ValueError(f"jwks_url must use one of {ALLOWED_JWKS_SCHEMES}")
        return value

    @field_validator("description_version")
    @classmethod
    def _check_description_version(cls, value: str) -> str:
        if value not in ("v1", "v2"):
            raise ValueError("description_version must be 'v1' or 'v2'")
        return value

    @field_validator("storage")
    @classmethod
    def _check_storage(cls, value: str) -> str:
        if value not in ("memory", "postgres"):
            raise ValueError("storage must be 'memory' or 'postgres'")
        return value

    @property
    def public_host(self) -> str:
        return urlparse(self.resource_url).netloc
