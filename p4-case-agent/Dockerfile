# Build context is the WORKSPACE ROOT (the shared vh_core package lives there):
#   docker build -f p4-case-agent/Dockerfile -t vh-case-agent .
# API (default):   docker run -p 8004:8004 --env-file .env vh-case-agent
# Panel:           docker run -p 8504:8504 --env-file .env vh-case-agent \
#                    streamlit run src/vh_agent/panel/app.py --server.port 8504 --server.address 0.0.0.0
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY packages/vh_core /app/packages/vh_core
COPY p4-case-agent /app/p4-case-agent

# Editable on purpose: the migration runner resolves migrations/ relative to the source tree.
RUN pip install -e /app/packages/vh_core && pip install -e "/app/p4-case-agent[panel]" \
    && useradd --create-home --uid 10001 agent && chown -R agent /app/p4-case-agent

USER agent
WORKDIR /app/p4-case-agent
EXPOSE 8004 8504

HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8004/healthz', timeout=2)" || exit 1

CMD ["uvicorn", "vh_agent.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8004"]
