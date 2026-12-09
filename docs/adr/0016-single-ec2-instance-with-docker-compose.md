# ADR-0016: Single EC2 instance with Docker Compose

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | infrastructure | [003 HLD H5](../discussions/003-hld.md) |

## Context

Demo infrastructure must be cheap, ephemeral and quick to create and destroy.

## Decision

One EC2 instance (8 GB RAM, exact type confirmed with the owner before provisioning) runs all containers with Docker Compose. **No NAT gateway, ALB, RDS or EKS.**

## Consequences

Lowest cost; simple to reason about. Not highly available: stated openly, with the multi-node path documented (N4, N13).

## Alternatives considered

EKS or ECS (cost and complexity far beyond a demo).
