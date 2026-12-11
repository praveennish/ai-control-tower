# ADR-0010: UI uses the Control Tower API only

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | architecture | [002 APIs Q6](../discussions/002-apis.md) |

> **Terminology (2026-12-11, [ADR-0026](0026-adopt-ibm-four-layer-terminology.md)):** "control plane" renamed to "Control Tower" for the Python governance service. The decision is unchanged.

## Context

Every administrative action must be authorised and audited consistently.

## Decision

The Control Tower UI is just another API client. It **never reads or writes the database directly**.

## Consequences

One enforcement and audit point; the API is exercised continuously by the UI. Slightly more latency per page.

## Alternatives considered

UI with direct database access (bypasses validation and audit).
