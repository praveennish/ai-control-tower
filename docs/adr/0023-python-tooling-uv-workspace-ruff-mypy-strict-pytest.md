# ADR-0023: Python tooling: uv workspace, Ruff, mypy strict, pytest

| Status | Date | Area | Source |
|---|---|---|---|
| **Proposed** | 2026-12-09 | tooling | Scaffold review |

## Context

Three Python services need consistent, fast, reproducible tooling, and typed code (N15).

## Decision

**uv** workspace with a committed lock file; **Ruff** for lint and format; **mypy --strict**; **pytest**. Python **3.12**.

## Consequences

One fast tool for environments and locking; strict typing catches errors early.

## Alternatives considered

Poetry or pip-tools (slower, multiple tools); no type checking.
