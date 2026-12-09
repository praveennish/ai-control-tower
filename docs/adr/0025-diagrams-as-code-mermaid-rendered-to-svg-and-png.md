# ADR-0025: Diagrams as code: Mermaid rendered to SVG and PNG

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | documentation | [docs/diagrams](../diagrams/README.md) |

## Context

Diagrams must be editable, reviewable in pull requests, and sharp at any zoom (first renders were unreadable).

## Decision

Mermaid sources in `docs/diagrams/src/`; a Playwright renderer produces **vector SVG** (linked from docs) and **3x PNG** (for slides and chat).

## Consequences

Diagrams change with the code they describe; crisp output. Layout control is limited compared with hand-drawn tools.

## Alternatives considered

draw.io (binary-ish XML, hard to review); hand-drawn images (not maintainable).
