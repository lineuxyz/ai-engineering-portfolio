"""Entry point: ``python -m vh_mcp`` serves Streamable HTTP on ``VH_MCP_PORT`` (default 8003)."""

import logging

import uvicorn
from pydantic import ValidationError

from vh_mcp.app import build_app
from vh_mcp.settings import ConfigError, McpSettings
from vh_mcp.wiring import build_dependencies

logger = logging.getLogger("vh_mcp")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        settings = McpSettings()
        app = build_app(settings, build_dependencies(settings))
    except (ValidationError, ConfigError) as exc:
        logger.error("invalid configuration: %s", exc)
        raise SystemExit(2) from exc
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
