# Build context is the WORKSPACE ROOT (the image needs packages/vh_core too):
#   docker build -f p3-mcp-server/Dockerfile -t vh-mcp .
# NOT built or run yet: Docker was not available when this file was written.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first so code edits do not invalidate the layer cache.
COPY packages/vh_core /app/packages/vh_core
COPY p3-mcp-server/pyproject.toml /app/p3-mcp-server/pyproject.toml
COPY p3-mcp-server/src /app/p3-mcp-server/src
RUN pip install ./packages/vh_core ./p3-mcp-server

COPY p3-mcp-server/policies /app/policies

RUN useradd --system --uid 10001 --no-create-home vhmcp
USER vhmcp

# Non-secret defaults. Issuer, audience, JWKS URL, database URL and the public resource URL
# are required at runtime (VH_MCP_ISSUER, VH_MCP_AUDIENCE, VH_MCP_JWKS_URL,
# VH_MCP_DATABASE_URL, VH_MCP_RESOURCE_URL): the server refuses to start without them.
ENV VH_MCP_HOST=0.0.0.0 \
    VH_MCP_PORT=8003 \
    VH_MCP_STORAGE=postgres \
    VH_MCP_POLICY_DIR=/app/policies

EXPOSE 8003

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8003/healthz', timeout=2)"

CMD ["python", "-m", "vh_mcp"]
