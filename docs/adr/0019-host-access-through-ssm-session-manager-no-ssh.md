# ADR-0019: Host access through SSM Session Manager, no SSH

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | security | [003 HLD H8](../discussions/003-hld.md) |

## Context

Engineers occasionally need a shell on the instance; open SSH ports are an audit finding in a bank.

## Decision

**No port 22.** Shell access only through **AWS SSM Session Manager**, authorised by IAM and logged.

## Consequences

Nothing exposed; access is audited. Requires the SSM agent and an instance profile.

## Alternatives considered

SSH with a key pair and IP allow-list (exposed port, key management).
