# Build context is the WORKSPACE ROOT (the folder holding packages/ and p1-triage/):
#   docker build -f p1-triage/Dockerfile -t vh-p1-triage .
# Set --build-arg EXTRAS="[dashboard]" to include Streamlit for the queue dashboard.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY packages/vh_core packages/vh_core
COPY p1-triage p1-triage

# Editable installs on purpose: the app finds its SQL migrations next to the source tree.
ARG EXTRAS=""
RUN pip install -e ./packages/vh_core -e "./p1-triage${EXTRAS}"

RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app

WORKDIR /app/p1-triage
EXPOSE 8001 8501

# VH_DATABASE_URL, ANTHROPIC_API_KEY and VH_TRIAGE_API_SYSTEM come from the environment.
CMD ["uvicorn", "--factory", "vh_triage.api:create_default_app", "--host", "0.0.0.0", "--port", "8001"]
