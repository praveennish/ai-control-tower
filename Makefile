# Developer entry points. Run `make help` for the list.
.DEFAULT_GOAL := help
.PHONY: help setup test lint fmt test-go test-py lint-go lint-py api-lint diagrams up down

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

lint: lint-go lint-py api-lint ## Run all linters and type checks

lint-go: ## gofmt + go vet
	cd gateway && test -z "$$(gofmt -l .)" && go vet ./...

lint-py: ## ruff + mypy strict
	uv run ruff check . && uv run ruff format --check . && uv run mypy services/*/src services/*/tests

api-lint: ## Lint the public OpenAPI contract (Redocly, examples validated against schemas)
	$(REDOCLY) lint --config redocly.yaml api/openapi/consumer-v1.yaml

fmt: ## Format Go and Python code
	cd gateway && gofmt -w .
	uv run ruff format . && uv run ruff check --fix .

diagrams: ## Render Mermaid diagrams to SVG and PNG
	cd tools/diagrams && npm ci && node render.cjs

up: ## Start the local stack (dev profile)
	docker compose -f deploy/compose/docker-compose.yml up --build -d

down: ## Stop the local stack
	docker compose -f deploy/compose/docker-compose.yml down
