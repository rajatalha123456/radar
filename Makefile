# Novu Deal Radar. Run `make help` for the list of targets.
COMPOSE = docker compose -f infra/docker-compose.yml --env-file .env
BACKEND = cd backend &&
PY = $(BACKEND) .venv/bin/python

.PHONY: help setup up down logs dev dev-backend dev-worker dev-frontend test test-backend \
        test-frontend lint migrate migration seed backup restore restore-check dev-beat dev-services \
        e2e e2e-local metabase-user metabase perf-seed perf-check coverage

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

setup: ## First-time setup on a fresh server: .env, images
	@test -f .env || (cp .env.example .env && echo "Created .env: fill in the secrets, then run 'make up'")
	$(COMPOSE) build

up: ## Start all services (production)
	$(COMPOSE) up -d

down: ## Stop all services
	$(COMPOSE) down

logs: ## Follow logs
	$(COMPOSE) logs -f --tail 100

dev: ## Local development: Postgres+Redis in Docker, API and frontend on the host
	$(COMPOSE) up -d postgres redis
	@echo "Now run in separate terminals: make dev-backend | make dev-worker | make dev-beat | make dev-frontend"

dev-backend: ## Run the API with reload
	$(BACKEND) .venv/bin/alembic upgrade head && .venv/bin/uvicorn app.main:app --reload --port 8000

dev-services: ## Local development WITHOUT Docker: embedded Postgres (+ existing or in-memory Redis)
	$(PY) scripts/dev_services.py

dev-worker: ## Run one Celery worker on both queues
	$(BACKEND) .venv/bin/celery -A app.workers.celery_app worker -Q default,ai --loglevel INFO

dev-beat: ## Run the Celery Beat scheduler (separate process; -B is not supported on Windows)
	$(BACKEND) .venv/bin/celery -A app.workers.celery_app beat --loglevel INFO --schedule ../.localdev/celerybeat-schedule

dev-frontend: ## Run the Next.js dev server
	cd frontend && npm run dev

test: test-backend test-frontend ## Run all tests

test-backend: ## Backend tests with coverage
	$(BACKEND) .venv/bin/pytest --cov=app --cov-report=term-missing

test-frontend: ## Frontend type check and unit tests
	cd frontend && npm run typecheck && npm test

COMPOSE_E2E = docker compose -f infra/docker-compose.yml -f infra/docker-compose.e2e.yml --env-file .env

e2e: ## End-to-end tests (Playwright) against the Docker stack with the mock AI and portal
	$(COMPOSE_E2E) up -d --build
	cd frontend && E2E_BASE_URL=$${E2E_BASE_URL:-http://localhost} \
		E2E_PORTAL_URL=$${E2E_PORTAL_URL:-http://host.docker.internal:4010/portal} \
		E2E_ADMIN_PASSWORD=$${E2E_ADMIN_PASSWORD:-$$(grep -E '^ADMIN_PASSWORD=' ../.env | cut -d= -f2-)} \
		npx playwright test

e2e-local: ## End-to-end tests against a stack you started by hand (README, no Docker)
	cd frontend && E2E_BASE_URL=$${E2E_BASE_URL:-http://localhost:3000} npx playwright test

lint: ## ruff + mypy (backend), ESLint (frontend)
	$(BACKEND) .venv/bin/ruff check . && .venv/bin/mypy app
	cd frontend && npm run lint

migrate: ## Apply database migrations
	$(BACKEND) .venv/bin/alembic upgrade head

migration: ## Create a migration: make migration m="add tenders"
	$(BACKEND) .venv/bin/alembic revision --autogenerate -m "$(m)"

seed: ## Load seed data (idempotent)
	$(PY) -m app.seed

backup: ## Run a backup now
	bash infra/backup.sh

restore: ## Restore: make restore f=/path/to/novu-....tar.gz
	bash infra/restore.sh "$(f)"

restore-check: ## Monthly restore test into a scratch DB: make restore-check f=/path/to/novu-....tar.gz
	bash infra/restore-check.sh "$(f)"

metabase-user: ## AN-04: create/refresh the read-only DB user for Metabase (METABASE_DB_PASSWORD in .env)
	$(COMPOSE) exec -T postgres sh -c 'test -n "$$METABASE_DB_PASSWORD" || { echo "Set METABASE_DB_PASSWORD in .env and run make up first"; exit 1; }; psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -v ro_password="$$METABASE_DB_PASSWORD"' < infra/metabase-readonly.sql

metabase: ## AN-04: start the optional Metabase container on 127.0.0.1:3001
	$(COMPOSE) --profile metabase up -d metabase

coverage: ## Backend tests with the NFR-12 coverage gate (70% on app/services)
	$(BACKEND) .venv/bin/pytest --cov=app/services --cov-report=term-missing:skip-covered --cov-fail-under=70

perf-seed: ## NFR-09: fill a SEPARATE database with 50,000 tenders and 20,000 contacts
	$(PY) scripts/perf_seed.py

perf-check: ## NFR-09: time the list endpoints against the perf database
	$(PY) scripts/perf_check.py
