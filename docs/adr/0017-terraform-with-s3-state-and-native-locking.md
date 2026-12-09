# ADR-0017: Terraform with S3 state and native locking

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | infrastructure | [003 HLD H6](../discussions/003-hld.md) |

## Context

The environment must be created and destroyed cleanly from any machine (owner requirement).

## Decision

Terraform state lives in an **S3 bucket in me-central-1** (versioned, encrypted, public access blocked) with **S3-native locking** (`use_lockfile`, Terraform 1.10 or later). A separate `infra/terraform/bootstrap` stack creates the bucket once; it survives environment teardown.

## Consequences

Works from any machine; recoverable state history; cost well under USD 0.01/month; no DynamoDB.

## Alternatives considered

Local state (tied to one laptop); DynamoDB locking (extra resource, no longer required).
