# Decision log

One page that lists **every decision** made on AI Control Tower and says where its full record lives.
The full record, with the options, the trade-offs and who decided, stays in the linked file. This page
is only the index, so nothing is written twice.

## Where decisions are recorded

| Kind of decision | Where the full record lives | Trade-offs recorded as |
|---|---|---|
| Owner decisions at a phase gate (scope, APIs, HLD) | The discussion file for that phase (`discussions/NNN-*.md`), in its **Decisions** table | Options and a recommendation, then the owner's answer with a date |
| Architecture decisions | An **ADR** in [`adr/`](adr/README.md) | Context, decision, consequences, **alternatives considered** |
| Changes to something already frozen | A **change note** (`CN-NNN`) inside the discussion that raised it. It lists every frozen document it touched. Changed lines in those documents cite the CN. | Options table plus a "what changed" table |
| Detail decisions made while building | The build-step discussion (`006`, `007`, ...) | A table with **why** for each decision |
| What happened, day by day | [Development log](development-log.md) | A short summary that links here |

Rule: a decision isn't final until it is in one of these places **and** in this index.

## Index

| ID | Decision | Date | Status | Full record |
|---|---|---|---|---|
| R1-1 … R1-14 | Requirements round 1: cloud demo, mock + Anthropic providers, banking context essential, Must items only, AWS + Terraform, USD 5/day cap and ask before spend, 5 milestones, 3 demo stories, fail closed | 2026-12-09 | Agreed | [001](discussions/001-requirements.md) |
| **D-001** | Control Tower down: serve on the last signed bundle for up to 5 min, then **fail closed** (`503` + `Retry-After`) | 2026-12-09 | Agreed | [001](discussions/001-requirements.md), [ADR-0007](adr/0007-bounded-staleness-then-fail-closed-d-001.md) |
| Q1–Q7 | APIs: OpenAI-compatible only; typed catalog; pull bundle every 15 s; service token (mTLS later); separate mock provider; UI uses API only; contract-first public API | 2026-12-09 | Agreed | [002](discussions/002-apis.md) |
| H1–H9 | HLD: FastAPI + HTMX UI; Caddy + sslip.io TLS; self-hosted Grafana stack; GHCR images; one 8 GB instance; S3 Terraform state; spend reservation (Asia/Dubai day); SSM access; stdout JSON logs to Loki | 2026-12-09/10 | Agreed | [003](discussions/003-hld.md) |
| ADR-0001 … 0026 | Architecture and tooling decisions, each with alternatives | 2026-12-09 to 11 | Accepted | [ADR index](adr/README.md), [004](discussions/004-scaffold-and-adrs.md) |
| 005-Q1 / **CN-001** | Agent catalog fields + **kill switch** (A5) in M1; agent identity (B13) and human approval (B14) in M2; 4 backlog items | 2026-12-11 | Agreed, applied | [005](discussions/005-ibm-control-tower-alignment.md) |
| 005-Q2 | Rename "control plane" → **Control Tower** in code and docs | 2026-12-11 | Agreed, applied | [005](discussions/005-ibm-control-tower-alignment.md), [ADR-0026](adr/0026-adopt-ibm-four-layer-terminology.md) |
| H10–H12 | Kill switch: agent suspension in M2; add `global`; suspended route returns 403 (fallback in M3) | 2026-12-11 | Agreed | [UC-6](hld/uc-06-kill-switch.md) |
| C1–C10 | Consumer contract details: unknown fields → 400; temperature 0–1; `n`=1 and `stream`=false only; tools in scope; alias in responses; validate after auth; one 404 for all alias failures | 2026-12-11 | Done (C3 amended by CN-002) | [006](discussions/006-consumer-contract.md) |
| M1–M9 | Mock provider details: current API version; deterministic replies; env + in-message fault directives; no streaming; SDK as dev dependency only | 2026-12-11 | Done | [007](discussions/007-mock-provider.md) |
| G1–G13 | Gateway core details: file bundle stand-in with read-time `issued_at`; suspensions checked before validation and hidden from unentitled callers; `X-ACT-Route` = `alias@vN`; Anthropic translation rules; provider errors → 502/504 with details in logs only, no retries in M1; `user` not forwarded | 2026-12-11 | Done | [008](discussions/008-gateway-core.md) |
| T1–T14 | Control Tower and signed bundles: signed bytes inside the envelope; `kind` for domain separation; heartbeat in `304` headers; freshness from verified receipt with replay checks; version bumped in the change's transaction; only approved, complete assets; two service tokens and a mandatory acting user; real PostgreSQL in tests; no unsigned source | 2026-12-11 | Done | [009](discussions/009-control-tower-service.md) |
| WA-6, WA-10 | Definition of done: a milestone is done only when every test level passes (unit, component, contract, fuzz, concurrency, integration, performance, resilience) with coverage ≥ 80%; then the milestone guide with a code walkthrough and the website update, grouped by milestone | 2026-12-11 | Agreed (owner request) | [working agreement](discussions/000-working-agreement.md), [test strategy](testing/test-strategy.md) |
| P1–P12 | Spend cap: integer nano-USD; fixed UTC+4 day; per-provider caps required for priced models; size-based input estimate; timeout charged worst case; acks prevent double counting; idempotent usage ingestion; only priced usage bumps the bundle | 2026-12-18 | Done | [010](discussions/010-spend-cap.md) |
| O1–O11, ADR-0029 | Telemetry: OTel and Prometheus libraries (newest for Go 1.24); gateway metrics on an internal port; bounded labels; trace IDs always present; noisy endpoints untraced; logs self-label their service; collector reads Docker logs as root; dashboards generated and tested | 2026-12-18 | Done (Q1 → S4 in 012) | [011](discussions/011-telemetry.md), [ADR-0029](adr/0029-telemetry-libraries-and-collection.md) |
| **CN-005** | Spend-cap API details: provider caps, cap and spend endpoints, exact usage-event fields, bundle spend section with acks. 002 and UC-3 updated. | 2026-12-18 | Agreed, applied | [010 §4](discussions/010-spend-cap.md) |
| S1–S6 | Rest of Milestone 1: UI shell with login, overview, catalog, onboarding and kill switch; three demo roles; Trivy image scan, SBOM and config checks (fail on fixable CRITICAL/HIGH); Go upgrade first; k6 as a separate gated workflow; order 6a → 6c → 6b → 6d → 7 | 2026-12-18 | Agreed; 6a, 6b, 6c and 6d done | [012](discussions/012-m1-remaining-scope.md) |
| U1–U8 | UI implementation: scrypt (stdlib) with only hashes in the UI; signed SameSite=Strict cookie; CSRF tokens; strict CSP and no-store; htmx vendored after an integrity check; uniform login failures; IDs validated before API calls; audit identity `ui:<role>` | 2026-12-19 | Done | [012 §4](discussions/012-m1-remaining-scope.md) |
| D1–D10 | Cloud deployment (step 7a): t3.large; GHCR images by commit SHA, publishing off until the owner enables it; SSM split into runtime and demo paths; secrets read into tmpfs at boot; Elastic IP; systemd auto-stop after 4 h; IMDSv2 hop limit 1; USD 20 budget alarm with the email given at apply time; dev ports removed in the cloud; Anthropic profiles only in me-central-1 | 2026-12-19 | Done (7a); 5 owner questions open | [013](discussions/013-cloud-deployment.md) |
| **CN-004** | No `expires_at` in the bundle header: age is measured from the gateway's own receipt time. UC-3 corrected. | 2026-12-11 | Agreed, applied | [009 §4](discussions/009-control-tower-service.md) |
| ADR-0028 | Integration tests run against the real Docker Compose stack in CI; performance tests use k6; integration suite built before step 5 | 2026-12-11 | Accepted | [ADR-0028](adr/0028-integration-tests-on-the-compose-stack-and-k6-for-performance.md) |
| **CN-003** | `X-ACT-Route` = `alias@vN`; the physical model is never exposed to callers. UC-1 and 002 corrected. | 2026-12-11 | Agreed, applied | [008 §4](discussions/008-gateway-core.md) |
| **CN-002** (F1, F2) | Parameters the route's model can't honour (`temperature`, `top_p`, forced `tool_choice`) → `400 invalid_request`, never silently dropped; per-route capability flags | 2026-12-11 | Agreed, applied | [007 §3](discussions/007-mock-provider.md), [ADR-0027](adr/0027-reject-parameters-a-routes-model-cannot-honour.md) |
