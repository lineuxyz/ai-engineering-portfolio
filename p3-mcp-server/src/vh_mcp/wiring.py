"""Production wiring: turns settings into concrete dependencies."""

from vh_core import olist

from vh_mcp.access.verifier import JwksKeyResolver, JwtVerifier
from vh_mcp.app import Dependencies
from vh_mcp.audit import AuditSink, InMemoryAuditSink, PostgresAuditSink
from vh_mcp.kb import HttpKbClient
from vh_mcp.policies import discover_policies
from vh_mcp.ratelimit import TokenBucketLimiter
from vh_mcp.repositories.memory import (
    InMemoryCaseRepository,
    InMemoryOrderRepository,
    InMemoryRefundRepository,
    load_seed,
)
from vh_mcp.repositories.postgres import (
    PostgresCaseRepository,
    PostgresOrderRepository,
    PostgresRefundRepository,
)
from vh_mcp.service import ToolService
from vh_mcp.settings import ConfigError, McpSettings


def _database_url(settings: McpSettings) -> str:
    if not settings.database_url:
        raise ConfigError("VH_MCP_DATABASE_URL is required when VH_MCP_STORAGE=postgres.")
    return settings.database_url


def build_dependencies(settings: McpSettings) -> Dependencies:
    kb = HttpKbClient(settings.kb_url, settings.kb_timeout_seconds)
    audit: AuditSink
    if settings.storage == "memory":
        seed = load_seed(olist.fixtures_dir())
        orders = InMemoryOrderRepository(seed.orders)
        cases = InMemoryCaseRepository(seed.cases)
        refunds = InMemoryRefundRepository()
        audit = InMemoryAuditSink()
    else:
        url = _database_url(settings)
        orders = PostgresOrderRepository(url)
        cases = PostgresCaseRepository(url)
        refunds = PostgresRefundRepository(url)
        audit = PostgresAuditSink(url)
    return Dependencies(
        verifier=JwtVerifier(
            JwksKeyResolver(settings.jwks_url),
            issuer=settings.issuer,
            audience=settings.audience,
            algorithms=settings.algorithms,
        ),
        audit=audit,
        limiter=TokenBucketLimiter(
            burst=settings.rate_limit_burst, per_minute=settings.rate_limit_per_minute
        ),
        service=ToolService(orders, cases, refunds, kb),
        policies=discover_policies(settings.policy_dir),
    )
