# ADR-0002: Monorepo with a Go gateway and Python services

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | structure | [HLD container view](../hld/README.md) |

> **Terminology (2026-12-11, [ADR-0026](0026-adopt-ibm-four-layer-terminology.md)):** "control plane" renamed to "Control Tower" for the Python governance service. The decision is unchanged.

## Context

Two languages, five deployables (gateway, Control Tower, UI, mock provider, infrastructure), one owner, one demo.

## Decision

One repository. `gateway/` is a Go module. `services/*` are Python packages in a single **uv workspace**. `infra/` holds Terraform, `deploy/` holds runtime config, `api/` holds public contracts, `docs/` holds all documentation.

## Consequences

Atomic changes across components; one CI; one place to read. Per-component CI jobs keep feedback fast.

## Alternatives considered

Repository per service (coordination overhead with no team to justify it).
