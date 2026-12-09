# ADR-0002: Monorepo with a Go gateway and Python services

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | structure | [HLD container view](../hld/README.md) |

## Context

Two languages, five deployables (gateway, control plane, UI, mock provider, infrastructure), one owner, one demo.

## Decision

One repository. `gateway/` is a Go module. `services/*` are Python packages in a single **uv workspace**. `infra/` holds Terraform, `deploy/` holds runtime config, `api/` holds public contracts, `docs/` holds all documentation.

## Consequences

Atomic changes across components; one CI; one place to read. Per-component CI jobs keep feedback fast.

## Alternatives considered

Repository per service (coordination overhead with no team to justify it).
