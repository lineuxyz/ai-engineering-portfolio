"""Production wiring: ``uvicorn vh_agent.main:create_app --factory --port 8004``.

Postgres for state, the P3 MCP server for tools, Anthropic for the model. Nothing here
runs at import time, so importing the package never needs credentials or a database.
"""

from fastapi import FastAPI
from vh_core.config import get_settings
from vh_core.llm.factory import build_llm

from vh_agent.agent import AgentLimits, CaseAgent
from vh_agent.api import create_app as build_api
from vh_agent.executor import ActionExecutor
from vh_agent.mcp_gateway import McpToolGateway
from vh_agent.postgres_repos import (
    PostgresApprovalRepository,
    PostgresCaseLock,
    PostgresCaseSource,
    PostgresRunRepository,
)
from vh_agent.service import CaseRunService
from vh_agent.settings import AgentSettings, get_agent_settings


def build_service(core, settings: AgentSettings) -> CaseRunService:
    token = settings.mcp_token.get_secret_value() if settings.mcp_token else None
    gateway = McpToolGateway(core.mcp_url, token)
    limits = AgentLimits(
        max_steps=settings.max_steps,
        max_cost_usd=settings.max_cost_usd,
        approval_threshold=settings.approval_threshold_brl,
    )
    agent = CaseAgent(build_llm(core), gateway, settings.model or core.llm_model_small, limits)
    return CaseRunService(
        resolver=agent,
        cases=PostgresCaseSource(core.database_url),
        runs=PostgresRunRepository(core.database_url),
        approvals=PostgresApprovalRepository(core.database_url),
        executor=ActionExecutor(gateway),
        locks=PostgresCaseLock(core.database_url),
    )


def create_app() -> FastAPI:
    core, settings = get_settings(), get_agent_settings()
    return build_api(build_service(core, settings), settings)
