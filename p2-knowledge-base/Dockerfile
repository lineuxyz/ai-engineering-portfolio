# Build context is the WORKSPACE ROOT (vh_core lives next to this project):
#   docker build -f p2-knowledge-base/Dockerfile -t vh-kb .
# Not built or run in the environment that produced this file (Docker was unavailable).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY packages/vh_core packages/vh_core
COPY p2-knowledge-base p2-knowledge-base

# [models] pulls torch + sentence-transformers for the local embedder and the reranker.
RUN pip install ./packages/vh_core "./p2-knowledge-base[models]" \
    && useradd --create-home app

WORKDIR /app/p2-knowledge-base
USER app

# Ingest once per strategy before serving: python -m vh_kb.ingest --strategy structure
# Secrets (ANTHROPIC_API_KEY, VH_DATABASE_URL) come from the environment, never the image.
EXPOSE 8002
CMD ["uvicorn", "vh_kb.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8002"]
