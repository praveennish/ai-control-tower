# ADR-0012: UI with FastAPI, Jinja2 and HTMX

| Status | Date | Area | Source |
|---|---|---|---|
| **Accepted** | 2026-12-09 | ui | [003 HLD H1](../discussions/003-hld.md) |

## Context

The demo needs a decent, multi-page admin UI with logins, built in Python without learning a frontend framework.

## Decision

Server-rendered **FastAPI + Jinja2 templates + HTMX** for partial updates, with a clean CSS kit.

## Consequences

Pure Python, fast pages, real routing and auth. Less interactive than a SPA (not needed).

## Alternatives considered

Streamlit (notebook look, weak auth and layout); React (another language and toolchain).
