# Developer entry points. Run `make help` for the list.
.DEFAULT_GOAL := help
.PHONY: help setup test lint fmt test-go test-py lint-go lint-py api-lint diagrams up down seed dev-secrets coverage fuzz integration scan trivy perf k6

REDOCLY := REDOCLY_TELEMETRY=off npx --yes @redocly/cli@2.84.0

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

setup: ## Install Python dependencies (uv workspace)
	uv sync --all-packages

test: test-go test-py ## Run all tests

test-go: ## Go tests with the race detector
	cd gateway && go test -race -count=1 ./...

test-py: ## Python tests
	uv run pytest -q -W error

coverage: ## Test coverage for Go and Python (gate: 80%, N15)
	cd gateway && go test -count=1 -coverpkg=./... -coverprofile=cover.out ./... >/dev/null && go tool cover -func=cover.out | tail -1
	uv run pytest -q -W error --cov=act_control_tower --cov=act_mock_provider --cov=act_ui --cov-report=term-missing:skip-covered --cov-fail-under=80

fuzz: ## Longer fuzz runs before a milestone gate (2 minutes per target)
	cd gateway && go test -run='^$$' -fuzz=FuzzDecodeChatRequest -fuzztime=2m ./internal/openai
	cd gateway && go test -run='^$$' -fuzz=FuzzOpenBundle -fuzztime=2m ./internal/bundle

perf: ## k6 performance gate (N1, N3) against the stack from `make integration`; needs k6 (make k6)
	set -a && . deploy/compose/.env && set +a && ACT_MOCK_URL=http://mock-provider:8002 k6 run tests/perf/m1.js

k6: ## Install the pinned, checksum-verified k6 into ~/.local/bin
	tools/ci/install-k6.sh "$$HOME/.local/bin"

scan: ## Supply-chain checks: dependency CVEs, secrets, Dockerfile config (needs trivy; see make trivy)
	tools/ci/scan.sh deps
	tools/ci/scan.sh config

trivy: ## Install the pinned, checksum-verified Trivy into ~/.local/bin
	tools/ci/install-trivy.sh "$$HOME/.local/bin"

lint: lint-go lint-py api-lint ## Run all linters and type checks

lint-go: ## gofmt + go vet
	cd gateway && test -z "$$(gofmt -l .)" && go vet ./...

lint-py: ## ruff + mypy strict
	uv run ruff check . && uv run ruff format --check . && for s in services/*; do uv run mypy $$s/src $$s/tests || exit 1; done && uv run mypy tests/integration tests/policy

api-lint: ## Lint the public OpenAPI contract (Redocly, examples validated against schemas)
	$(REDOCLY) lint --config redocly.yaml api/openapi/consumer-v1.yaml

fmt: ## Format Go and Python code
	cd gateway && gofmt -w .
	uv run ruff format . && uv run ruff check --fix .

diagrams: ## Render Mermaid diagrams to SVG and PNG
	cd tools/diagrams && npm ci && node render.cjs

COMPOSE := docker compose -f deploy/compose/docker-compose.yml

dev-secrets: ## Create deploy/compose/.env: signing key, tokens, demo logins (git-ignored)
	@test ! -f deploy/compose/.env || (echo "deploy/compose/.env exists; delete it first to rotate" && exit 1)
	uv run python -m act_control_tower dev-secrets > deploy/compose/.env
	uv run python -m act_ui dev-secrets >> deploy/compose/.env
	@echo "Wrote deploy/compose/.env (UI demo passwords: UI_DEMO_PASSWORD_*)"

up: ## Start the local stack (dev profile); needs make dev-secrets once
	$(COMPOSE) up --build -d

COMPOSE_IT := $(COMPOSE) -f deploy/compose/docker-compose.integration.yml

integration: ## Start the stack with test settings and run the integration suite (ADR-0028)
	$(COMPOSE_IT) up --build -d
	set -a && . deploy/compose/.env && set +a && ACT_IT_TELEMETRY=1 uv run pytest tests/integration -v -W error -s

seed: ## Load the synthetic demo catalog and print demo consumer keys (once)
	$(COMPOSE) exec control-tower python -m act_control_tower seed-demo

down: ## Stop the local stack
	$(COMPOSE) down
