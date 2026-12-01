PROJECTS := p1-triage p2-knowledge-base p3-mcp-server p4-case-agent
TEST_DB  := postgresql://vh:vh@localhost:55432/vh_test

.PHONY: help venvs test test-integration test-db test-db-down lint dev-keys up down

help:
	@echo "make venvs             create one venv per project and install it"
	@echo "make test              unit tests + coverage for vh_core and the four projects"
	@echo "make test-db           start a throwaway Postgres on :55432 for integration tests"
	@echo "make test-integration  run the database tests against it"
	@echo "make lint              ruff on every project"
	@echo "make dev-keys          create the DEV-ONLY key pair the local MCP server trusts"
	@echo "make up / make down    start / stop the whole engagement with Docker"

venvs:
	python3 -m venv .venv && .venv/bin/pip install -q -e "packages/vh_core[dev]"
	@for p in $(PROJECTS); do \
		echo "== $$p"; (cd $$p && python3 -m venv .venv && \
		.venv/bin/pip install -q -e "../packages/vh_core[dev]" -e ".[dev]") || exit 1; done

test:
	cd packages/vh_core && ../../.venv/bin/python -m pytest -q --cov=vh_core
	@for p in $(PROJECTS); do echo "== $$p"; (cd $$p && .venv/bin/python -m pytest -q) || exit 1; done

test-db:
	docker run -d --name vh-test-pg -e POSTGRES_USER=vh -e POSTGRES_PASSWORD=vh \
		-e POSTGRES_DB=vh_test -p 55432:5432 pgvector/pgvector:pg16

test-db-down:
	docker stop vh-test-pg

test-integration:
	cd packages/vh_core && VH_TEST_DATABASE_URL=$(TEST_DB) ../../.venv/bin/python -m pytest -q -m integration
	@for p in $(PROJECTS); do echo "== $$p"; (cd $$p && \
		VH_TEST_DATABASE_URL=$(TEST_DB) .venv/bin/python -m pytest -q -m integration --no-cov) || exit 1; done

lint:
	.venv/bin/ruff check packages/vh_core
	@for p in $(PROJECTS); do echo "== $$p"; (cd $$p && .venv/bin/ruff check .) || exit 1; done

dev-keys:
	cd p3-mcp-server && .venv/bin/python scripts/dev_token.py > /dev/null
	@echo "DEV-ONLY keys in p3-mcp-server/.dev-keys (git-ignored). Mint tokens with scripts/dev_token.py."

up: dev-keys
	docker compose up --build

down:
	docker compose down
