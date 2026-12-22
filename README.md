# AI Control Tower

A governed, observable, cost-managed access layer for models, agents and MCP tools in a
regulated UAE bank. This is a working interview demo.

> **Status: Phase 4 — Scaffold + ADRs.** Requirements, APIs and HLD frozen for Milestone 1.

## Phases

| # | Phase | Status |
|---|---|---|
| 1 | Requirements (FR/NFR) | **Frozen v1.1** (Milestone 1, CN-001 applied) |
| 2 | APIs | **Frozen v1.1** (Milestone 1, kill switch added) |
| 3 | HLD per use case | **Frozen v1.0** (Milestone 1, UC-0 to UC-6) |
| 4 | Scaffold + ADRs | **Done** (29 ADRs accepted) |
| 5 | Build, milestone by milestone | **In progress**: Milestone 1 steps 1–6 done (consumer API contract, mock provider, gateway core, Control Tower with signed bundles, spend cap, telemetry) |

## Repository layout

| Path | Content |
|---|---|
| `gateway/` | AI Gateway, Go data plane (ADR-0003) |
| `services/control-tower/` | Control Tower service (catalog, keys, policy bundle, spend), Python |
| `services/ui/` | Control Tower UI, Python (FastAPI + Jinja2 + HTMX) |
| `services/mock-provider/` | Mock LLM, Anthropic Messages API subset |
| `api/openapi/` | Public API contracts |
| `deploy/compose/` | Docker Compose stack |
| `infra/terraform/` | AWS bootstrap (state bucket) and environment |
| `scripts/` | Secrets and seed scripts |
| `tools/diagrams/` | Mermaid to SVG/PNG renderer |
| `docs/` | Requirements, discussions, HLD, ADRs, diagrams, learning path |

## Quick start (local)

```bash
make setup   # Python dependencies (uv)
make test    # Go + Python tests
make lint    # gofmt, go vet, ruff, mypy --strict
```

To run the whole stack (needs Docker):

```bash
make dev-secrets   # once: signing key, tokens and demo logins in deploy/compose/.env
make up            # gateway :8080, UI :8001, Grafana :3000
make seed          # synthetic demo catalog; prints demo consumer keys
```

Sign in to the UI at <http://localhost:8001> as `viewer`, `operator` or `admin`; the passwords are the
`UI_DEMO_PASSWORD_*` lines in `deploy/compose/.env`.

## Documents

New here? Start with the [study guide](docs/study-guide.md): seven guided sessions from the problem to the code.


- [Working agreement](docs/discussions/000-working-agreement.md)
- [Requirements](docs/requirements/requirements.md)
- [Requirements discussion](docs/discussions/001-requirements.md)
- [API discussion (Milestone 1)](docs/discussions/002-apis.md)
- [HLD (Milestone 1)](docs/hld/README.md)
- [HLD discussion](docs/discussions/003-hld.md)

Diagrams: Mermaid sources in `docs/diagrams/src`, PNGs in `docs/diagrams/png`, rendered with `tools/diagrams`.
- [Learning path and reading list](docs/learning/reading-list.md)
- [Architecture Decision Records](docs/adr/README.md)
- [Scaffold and ADRs discussion](docs/discussions/004-scaffold-and-adrs.md)
- [IBM control tower alignment (CN-001, closed)](docs/discussions/005-ibm-control-tower-alignment.md)
- [**How it works — the explained guide**](docs/guide/README.md) (start here)
- [Docs index](docs/README.md), [development log](docs/development-log.md) and [decision log](docs/decision-log.md)
- [Product brief for the website](docs/website/product-brief.md) (all milestones, with build status)
