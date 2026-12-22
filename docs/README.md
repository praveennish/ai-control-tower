# Docs: start here

This folder holds everything decided and built for AI Control Tower, in the order it happened.
If you are new, read the sections below in order. Each section takes 10–30 minutes.

## Reading path

| Step | Read | What you learn |
|---|---|---|
| 00 | [**Study guide, end to end**](study-guide.md) | **Start here if you want a guided path:** seven sessions from the problem to the code, with self-check questions |
| 0 | [**The explained guide**](guide/README.md) | How the system works, in prose, one diagram at a time, before any code |
| 0b | [**Milestone 1 code walkthrough**](milestone1/code-walkthrough.md) | Then the code: edge, control plane, Control Tower and observability, layer by layer |
| 0c | [Security baseline](security/security-baseline.md) and [availability and scale-out](architecture/availability-and-scale.md) | OWASP LLM Top 10 and ASVS coverage with gaps (N7); the 99.9% design and the path to it (N4) |
| 1 | [Development log](development-log.md) | The whole journey on one page: what was decided, when, and why |
| 1b | [Decision log](decision-log.md) | Every decision in one index, and where its options and trade-offs are recorded |
| 1c | [Test strategy](testing/test-strategy.md) | Test levels, the definition of done, and every scenario with the test that covers it |
| 2 | [Working agreement](discussions/000-working-agreement.md) | How we work: phase gates, records, cost rules |
| 3 | [Requirements v1.1](requirements/requirements.md) | What the product must do (FR) and how well (NFR), milestone by milestone |
| 4 | [API discussion v1.1](discussions/002-apis.md) | Every API: when, why, who calls it, who maintains it |
| 5 | [HLD overview](hld/README.md), then UC-0 to UC-6 | Components and arrows: how a request flows end to end |
| 6 | [ADRs](adr/README.md) | 29 decisions, each with context, consequences and alternatives |
| 7 | [Consumer API contract](../api/openapi/consumer-v1.yaml) and [notes](discussions/006-consumer-contract.md) | The first Milestone 1 build step |
| 7b | [Mock provider](discussions/007-mock-provider.md) and [service README](../services/mock-provider/README.md) | The second build step: a free, fault-injecting stand-in for the LLM API |
| 7c | [Gateway core](discussions/008-gateway-core.md) and [gateway README](../gateway/README.md) | The third build step: the AI Gateway governing real requests end to end |
| 7d | [Control Tower service](discussions/009-control-tower-service.md) and [service README](../services/control-tower/README.md) | The fourth build step: catalog, keys, kill switch, audit, and signed policy bundles |
| 7e | [Spend cap](discussions/010-spend-cap.md) | The fifth build step: a hard daily cost cap with exact accounting |
| 7f | [Telemetry](discussions/011-telemetry.md) | The sixth build step: traces, metrics, logs and Grafana dashboards |
| 7g | [The rest of Milestone 1](discussions/012-m1-remaining-scope.md) | Scope for the UI shell, image scanning and SBOM, the Go upgrade and the k6 performance suite |
| 7h | [Cloud deployment](discussions/013-cloud-deployment.md) | Terraform, the cloud Compose overlay, secrets in SSM, and the cost estimate for the first run |
| 8 | [IBM four-layer alignment](discussions/005-ibm-control-tower-alignment.md) | How the design maps onto the industry reference model |
| 9 | [Learning path and reading list](learning/reading-list.md) | What to read to build and explain this |

## Folder map

| Folder | Contents |
|---|---|
| `guide/` | The explained guide: narrative chapters that walk through each diagram |
| `milestone1/` | Milestone 1 code walkthrough (test report after the cloud run) |
| `security/` | Security baseline: OWASP coverage and known gaps |
| `architecture/` | Availability, failure modes and the scale-out path |
| `discussions/` | One file per discussion or build step (`NNN-topic.md`): proposals, questions, decisions, learnings |
| `requirements/` | The frozen requirements baseline and change history |
| `hld/` | High-level design: container view, deployment view, one file per use case |
| `adr/` | Architecture Decision Records |
| `diagrams/` | Mermaid sources (`src/`), SVG (`svg/`, sharp at any zoom) and PNG (`png/`) renders |
| `learning/` | Reading list and learning schedule |
| `testing/` | Test strategy and scenario catalogue |
| `website/` | Product brief for the website builder |
| `milestone1/` *(created when Milestone 1 is complete)* | A beginner-friendly guide to everything built in Milestone 1 |

## Status at a glance

| Phase | Status |
|---|---|
| 1. Requirements | Frozen v1.1 |
| 2. APIs | Frozen v1.1 |
| 3. HLD (UC-0 to UC-6) | Frozen |
| 4. Scaffold and ADRs | Done (29 ADRs) |
| 5. Build Milestone 1 | **In progress**: steps 1–6 done (consumer API contract, mock provider, gateway core, Control Tower, spend cap, telemetry); UI shell, CI image scan, performance suite and Terraform remain |
