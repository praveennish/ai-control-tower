# 004 — Scaffold and ADRs

- **Date:** 2026-12-09
- **Status:** **Closed** (2026-12-10): ADR-0023 and ADR-0024 accepted by Praveen ("accept both")

## What was produced

- **25 ADRs** in [docs/adr](../adr/README.md):
  - 23 **Accepted**, each recording a decision already frozen in discussions 000–003;
  - 2 **Proposed** tooling decisions for Praveen to review.
- **Repository scaffold** (structure only, no business logic):
  - `gateway/`: Go module with `/healthz` and `/readyz`. `/readyz` honestly returns 503 `no_policy_bundle`, per ADR-0007. Package stubs show where each responsibility will live. The code is commented for a Go learner (N19).
  - `services/{control-plane,ui,mock-provider}`: Python uv workspace, each with `/healthz` and a test.
  - CI (`.github/workflows/ci.yml`) has three jobs:
    - Go: gofmt, vet, race tests;
    - Python: ruff, format, mypy strict, pytest with warnings as errors;
    - Docker: image builds for all four services.
  - `Makefile` (`make setup | test | lint | fmt | diagrams | up | down`), `.editorconfig`, compose skeleton.
  - Placeholder READMEs for `api/openapi`, `infra/terraform` and `scripts`, describing what arrives in Milestone 1.

## Verified locally

| Check | Result |
|---|---|
| `gofmt -l`, `go vet`, `go test -race` | Pass |
| `ruff check`, `ruff format --check` | Pass |
| `mypy --strict` (sources and tests) | Pass |
| `pytest -W error` | 3 passed |
| Docker image builds | Not buildable locally (no Docker daemon). **CI run on a918f04: all 6 jobs green**, including the 4 image builds. |

## Learnings

- `starlette.testclient` now warns that `httpx` is deprecated in favour of **`httpx2`**. Switched the dev dependency so tests run with warnings as errors.
- mypy rejects two test files with the same module name (`test_health.py`) across services. Test files are named per service.

## Decisions for Praveen

| ADR | Decision | Status |
|---|---|---|
| [0023](../adr/0023-python-tooling-uv-workspace-ruff-mypy-strict-pytest.md) | uv workspace, Ruff, mypy strict, pytest, Python 3.12 | **Accepted** |
| [0024](../adr/0024-go-tooling-standard-library-first-slog-go-vet-and-race-tests.md) | Go standard library first, `slog` instead of zap, Go 1.24 | **Accepted** |
