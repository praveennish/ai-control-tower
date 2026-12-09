# ADR-0015: Container images built by GitHub Actions and published to GHCR

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | delivery | [003 HLD H4](../discussions/003-hld.md) |

## Context

The instance needs versioned, scanned images. The repository is public.

## Decision

CI builds, scans and generates an SBOM for each image and pushes it to **GHCR** (public). The instance pulls pinned tags; no pull token is needed.

## Consequences

Free; reproducible; supply-chain evidence (SBOM, scan). Images are public, so they must contain no secrets (enforced by design: secrets come from SSM at runtime).

## Alternatives considered

Building on the instance (slow, unscanned); ECR (cost, credentials).
