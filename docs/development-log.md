# Development log

The story of AI Control Tower, newest entries at the bottom. Each entry says what happened, why, and
where to read more. Commits are on the branch `claude/tender-turing-1amkjh`.

## How the work is organised

```text
Phase 1  Requirements (FR/NFR)  ─┐
Phase 2  APIs                    │  design: nothing is built until each phase is frozen by the owner
Phase 3  HLD per use case       ─┘
Phase 4  Scaffold + ADRs           the empty, tested skeleton and the recorded decisions
Phase 5  Build, milestone by milestone, one component at a time
```

Any change after a freeze goes through a **change note** (for example CN-001), never a silent edit.

---

## 2026-12-09 — Day 1: from idea to frozen design

| Step | What happened | Why it matters | Read |
|---|---|---|---|
| Kick-off | Agreed the way of working. The earlier ResilientGate prototype was kept only as a source of lessons. | The owner decides at every gate; the records are discussions (md), diagrams (PNG/SVG) and ADRs | [000](discussions/000-working-agreement.md) |
| Requirements v0.1 → v1.0 | About 75 functional requirements in 13 areas, mapped to the 11 accountabilities of the role. Scope cut to **Must** items in **5 milestones**; Should/Could kept in a backlog. | A clear baseline, sized for a demo, with a visible roadmap | [001](discussions/001-requirements.md), [requirements](requirements/requirements.md) |
| **D-001** | When the Control Tower is down, the gateway keeps serving on its last signed policy for up to 5 minutes, then **fails closed** (`503` + `Retry-After`). The owner rejected "keep serving forever". | "Governed or not served" became principle P2, and the strongest demo moment | [001](discussions/001-requirements.md), [ADR-0007](adr/0007-bounded-staleness-then-fail-closed-d-001.md) |
| APIs frozen | 9 APIs, each with when, why, who calls it and who maintains it. Consumer API is OpenAI-compatible only. Policy is **pulled and signed**. | One contract for apps; no per-request dependency on the Control Tower | [002](discussions/002-apis.md) |
| HLD frozen | Container and deployment views, plus one HLD per use case (UC-0 to UC-5) with numbered arrows. Found while drawing: the signed heartbeat on `304`, and spend **reservation**. | Design problems were caught on paper, not in code | [003](discussions/003-hld.md), [HLD](hld/README.md) |
| Reading list | About 80 links and a 3-week schedule | So the owner can build and explain every part | [reading list](learning/reading-list.md) |
| Diagram quality fix | The first renders were too small to read. Switched to pure SVG plus 3x PNG with larger fonts. | Diagrams are now readable at any zoom | [ADR-0025](adr/0025-diagrams-as-code-mermaid-rendered-to-svg-and-png.md) |
| Terraform state | State in S3 with native locking, created by a separate bootstrap stack | Safe, cheap and standard | [ADR-0017](adr/0017-terraform-with-s3-state-and-native-locking.md) |
| **Scaffold** | Go gateway and three Python services, each with `/healthz` and tests; uv workspace; CI with 6 jobs, all green; 25 ADRs | A working, tested skeleton before any feature code | [004](discussions/004-scaffold-and-adrs.md) |

## 2026-12-10 — Day 2: checking against the industry reference

| Step | What happened | Why it matters | Read |
|---|---|---|---|
| Tooling ADRs accepted | ADR-0023 (Python: uv, Ruff, mypy strict, pytest) and ADR-0024 (Go: standard library first, slog, vet, race tests). Phase 4 closed. | | [ADR README](adr/README.md) |
| IBM alignment | Compared the design with IBM's four-layer AI agent control tower model. The structure matched, but there were 4 agent-specific gaps: agent identity, human approval, kill switch, shadow agents. There was also a naming clash. | An AI-literate panel will use this vocabulary | [005](discussions/005-ibm-control-tower-alignment.md) |

## 2026-12-11 — Day 3: change note, rename, kill switch, first build steps

| Step | What happened | Why it matters | Read |
|---|---|---|---|
| **CN-001** approved | Agent catalog fields and the **kill switch** (A5) added to M1; agent identity (B13) and **human approval** (B14) added to M2; 4 items added to the backlog. Requirements and APIs became v1.1. | Closes the agent-governance gaps cheaply, before code exists | [005](discussions/005-ibm-control-tower-alignment.md), [requirements](requirements/requirements.md) |
| **Rename** | "Control plane" became **Control Tower** in code (`services/control-tower`), docs and diagrams. The gateway is now the "runtime control plane". | Matches the reference model, so there's no confusion in interviews | [ADR-0026](adr/0026-adopt-ibm-four-layer-terminology.md) |
| **UC-6 kill switch** frozen | Suspend a consumer, alias, route or **all traffic**; enforced through the signed bundle within 15 s; audited. Agent suspension comes in M2, route fallback in M3. | A "big red button" with no new path between tower and gateway | [UC-6](hld/uc-06-kill-switch.md) |
| Website brief | A product brief for the website builder, covering every milestone and backlog item with honest status | The website stays accurate about what's built and what's planned | [brief](website/product-brief.md) |
| **Phase 5, step 1: consumer API contract** | OpenAPI 3.1 contract for `/v1/chat/completions` (including tool calling) and `/v1/models`. Unknown fields are rejected with `400`. 8 error codes with examples. Lint runs in CI. | Contract-first: the gateway will be built and tested against it | [006](discussions/006-consumer-contract.md), [contract](../api/openapi/consumer-v1.yaml) |
| **Phase 5, step 2: mock provider** | A service that answers like the Anthropic Messages API, with text and tool-use replies, real error shapes, and faults on demand (latency, 500/529, rate limits, `[mock:...]` directives). 73 tests, including tests with the official Anthropic SDK. Found 2 API rules that clash with the contract (F1, F2). | The gateway can be built and failure demos rehearsed at zero model cost | [007](discussions/007-mock-provider.md), [service](../services/mock-provider/README.md) |
| **CN-002** approved | F1 and F2 accepted: if a route's model can't honour `temperature`, `top_p` or a forced `tool_choice`, the gateway returns `400 invalid_request` and never silently drops the parameter. Routes gain capability flags. Applied to 002, UC-1, the contract and the check-order diagram. A **decision log** now indexes every decision. | Clients are never misled about what a parameter did; the gateway design is settled before step 3 | [007 §3](discussions/007-mock-provider.md), [ADR-0027](adr/0027-reject-parameters-a-routes-model-cannot-honour.md), [decision log](decision-log.md) |
| **Phase 5, step 3: gateway core** | The Go AI Gateway now governs real requests: bundle freshness (D-001), API keys, the kill switch, strict contract validation, entitlement, route limits (ADR-0027), and translation to and from Anthropic including tool calls. Tested with 120 test cases, the official OpenAI SDK against the real mock, and a live fail-closed test (503 after the staleness limit, recovery in one refresh). | The core of the product works end to end at zero model cost | [008](discussions/008-gateway-core.md), [gateway](../gateway/README.md) |
| **CN-003** approved | `X-ACT-Route` is `alias@vN`; UC-1 example corrected | Callers stay provider-neutral | [008 §4](discussions/008-gateway-core.md) |
| **Phase 5, step 4: Control Tower** | Catalog with owners and approvals, versioned routes, consumer keys (hash only), kill switch, audit log, System API, and **Ed25519-signed bundles** with signed `304` heartbeats. The gateway now trusts only verified bundles, and rejects replays. Live: alias suspended in 2.1 s, key revoked in 2.6 s, fail-closed 18 s into a Control Tower outage (20 s limit), recovery in 1 s, wrong signing key never served. | The Control Tower and the gateway now work together as designed in D-001 and UC-3 | [009](discussions/009-control-tower-service.md), [service](../services/control-tower/README.md) |
| **Test hardening** (owner request) | Added edge, negative, boundary, fuzz and concurrency tests across all services; Go cases 120 → 259, Python tests 134 → 181; coverage Go 93%, Python 99%, both gated at 80% in CI; short fuzz runs in CI. **Found and fixed 2 real bugs:** a JSON `null` body got the wrong error, and two simultaneous suspensions of the same asset could both succeed (now a database unique index, migration 0002). Also added a test that models and migrations never drift. **Definition of done** agreed: a milestone is done only when every test level passes, including integration and performance. | Tests now prove the edge cases, not just the happy path | [test strategy](testing/test-strategy.md), [working agreement](discussions/000-working-agreement.md) item 10 |
| **CN-004, ADR-0028; integration suite** | `expires_at` removed from UC-3. Integration tests run against the real Docker Compose stack in CI; k6 chosen for performance. **25 integration tests built**: OpenAI SDK end to end, every kill-switch kind, key issue and revocation, route versions, audit, and outages of the Control Tower (N5), the database and the provider, plus the wrong-key gateway. | Every check that was done by hand is now automated and runs on every push | [ADR-0028](adr/0028-integration-tests-on-the-compose-stack-and-k6-for-performance.md), [test strategy](testing/test-strategy.md) |

## 2026-12-18 — Day 4: the spend cap

| Step | What happened | Why it matters | Read |
|---|---|---|---|
| **Phase 5, step 5: spend cap** | The gateway reserves the worst-case cost before a paid call, refuses with `429 spend_cap_exceeded` at the cap (`Retry-After` to Dubai midnight), settles the actual cost, and meters every call. The Control Tower ingests usage idempotently, holds per-provider caps, signs today's spend into the bundle, and shows spend per provider and consumer. Money is exact (integer nano-USD). On the real stack, a USD 0.002 cap allowed 4 requests, then 429; USD 0.001528 counted. 200 concurrent reservations never exceeded the cap. | A hard cost control a bank can trust, demonstrated at zero cost | [010](discussions/010-spend-cap.md) |
| **CN-005; Phase 5, step 6: telemetry** | Spend-cap API details recorded in 002 and UC-3. Then traces (OpenTelemetry, GenAI semantic conventions, continuing the caller's trace), metrics (Prometheus, with exemplars and bounded labels), JSON logs with trace IDs, `Server-Timing` for overhead, and the Grafana stack with three dashboards generated as code. On the real stack, a request's trace was in Tempo after 3 s and its log in Loki after 2 s. Tests caught two start-up bugs before they shipped. **Found while checking Milestone 1 scope:** the UI shell (M1), CI image scanning and SBOM (I3), and the k6 performance suite are not in the build plan; steps 6b–6d are proposed. | Any request can be followed from the client to the provider, in one place | [011](discussions/011-telemetry.md), [ADR-0029](adr/0029-telemetry-libraries-and-collection.md) |
| **Documentation standard; the explained guide** (owner feedback) | The docs recorded decisions but didn't explain the system. A new guide (`docs/guide/`) explains each flow in prose, walking through its diagram before pointing to code. Chapters 1 (big picture, with a new "two paths" diagram) and 2 (the journey of one request) are written; 3–8 follow. The UC-1 sequence diagram was out of date (it missed the kill switch and the 400 checks) and was corrected. Working agreement item 11 makes this the standard. | Readers understand the full picture before reading code | [guide](guide/README.md) |
| **Explained guide completed** (style approved by the owner) | Chapters 3–8 written in the approved style: signed policy and failing closed, onboarding and the catalog, the kill switch, the spend cap (with a worked example from the real-stack test), telemetry, and testing. Two new diagrams (the catalog approval chain and the test levels); the UC-3 sequence now shows recovery through a signed heartbeat, and the UC-5 diagram shows how container logs reach the collector. Every chapter was checked against the code before commit. | The whole Milestone 1 system can be understood from the guide before reading code | [guide](guide/README.md) |
| **Scope for the rest of Milestone 1; step 6a: Go 1.27** | Owner accepted discussion 012: UI shell with login, overview, catalog, onboarding and kill switch; three demo roles; Trivy scan, SBOM and config checks; k6 as a gated workflow; order 6a → 6c → 6b → 6d → 7. Then the gateway moved from Go 1.24 (out of security support) to Go 1.27 with current OpenTelemetry and Prometheus libraries. A test caught a JSON error-path change in the new Go, now mapped to the contract's `messages[0]` style. | No unsupported toolchain in the supply chain before the image scan arrives | [012](discussions/012-m1-remaining-scope.md), [ADR-0024](adr/0024-go-tooling-standard-library-first-slog-go-vet-and-race-tests.md) |
| **Step 6c: supply-chain checks** | Trivy (pinned and checksum-verified) scans dependencies, committed secrets, Dockerfiles and every built image on each push, and writes a CycloneDX SBOM per image; policy tests cover the Compose rules Trivy can't read. The first runs failed, as they should: two HIGH CVEs in `golang.org/x/net`, 11 in the Python images' Debian packages, and a gateway runtime image with no version whose line was no longer updated. All fixed; CI 9/9 green. | Every image that could be deployed is known to be free of fixable serious vulnerabilities, with a record of what is inside it | [012 §4](discussions/012-m1-remaining-scope.md) |
| **Step 6b: Control Tower UI shell** | Login with three demo roles (scrypt-hashed passwords, signed cookie, CSRF tokens, strict CSP); overview of the live system with HTMX refresh; catalog pages for every asset kind; onboarding with the key shown once; kill switch with a confirmation for a global stop. Every change reaches the audit log as `ui:<role>`. Tested with a fake Control Tower (109 tests) and on the real stack, including a Chromium browser test: a consumer onboarded in the UI calls the gateway, and a UI suspension stops it. | The platform can now be demonstrated by clicking, not only through the API | [012 §4](discussions/012-m1-remaining-scope.md), [guide ch. 1](guide/01-big-picture.md) |
| **Step 6d: performance gate; product brief progress** (owner request) | A k6 suite measures N1 and N3 on the Compose stack in its own workflow; any missed target fails it. First CI run: gateway overhead p95 0.23 ms (target 10 ms), Control Tower API p95 64 ms (300 ms), UI pages p95 78 ms (2 s). The product brief now shows every Milestone 1 component as Built, with a step-by-step progress table; only the cloud deployment (step 7) remains. | Every test level in the definition of done now exists and passes; Milestone 1 waits only on the first cloud run | [012 §4](discussions/012-m1-remaining-scope.md), [product brief](website/product-brief.md) |
| **Step 7a: Terraform written, not applied** (owner: "Write terraform first") | Two stacks (state bucket; VPC, no-SSH security group, instance role, t3.large with encrypted disk, Elastic IP, auto-stop, budget alarm), a cloud Compose overlay where Caddy is the only public listener, and a script that writes secrets straight to SSM. `terraform validate`, the Caddy config check and the policy tests pass; Trivy's first look at the Terraform found unrestricted egress and a non-customer key on the state bucket, recorded as exceptions pending the owner's decision. Cost estimate from the AWS price list: about USD 0.45 per four-hour session. | The cloud run is one approval away, with its cost known in advance | [013](discussions/013-cloud-deployment.md) |
| **Milestone 1 documents** (owner request) | A four-layer code walkthrough (edge, control plane, Control Tower, observability); the security baseline (N7) mapping the OWASP Top 10 for LLM Applications and ASVS 5.0 chapters to what is built, planned or a gap; and the availability note (N4): what 99.9% means, failure modes with the tests that prove them, and a six-step scale-out path. Cost approval for the first cloud run recorded; the run waits until after the owner's interview. | Milestone 1 now lacks only the cloud run and its close-out | [walkthrough](milestone1/code-walkthrough.md), [security](security/security-baseline.md), [availability](architecture/availability-and-scale.md) |

---

## Milestone 1 build plan

| # | Step | Status |
|---|---|---|
| 1 | Consumer OpenAPI contract | **Done** (2026-12-11) |
| 2 | Mock provider (Anthropic Messages subset, configurable faults) | **Done** (2026-12-11) |
| 3 | Gateway core: auth, routing, Anthropic adapter, error mapping | **Done** (2026-12-11) |
| 4 | Control Tower: catalog, consumer keys, signed bundle, suspensions | **Done** (2026-12-11) |
| 5 | Spend cap (reservation and settlement) | **Done** (2026-12-18) |
| 6 | Telemetry: OTel traces, metrics, logs, Grafana dashboards | **Done** (2026-12-18) |
| 6a | Go upgrade to the current release, with newer OTel and Prometheus libraries (012 S4) | **Done** (2026-12-18) |
| 6c | CI image scan, SBOM and configuration checks with Trivy (requirement I3, 012 S3) | **Done** (2026-12-19) |
| 6b | Control Tower UI shell: login, overview, catalog, onboarding, kill switch (requirement M1, 012 S1–S2) | **Done** (2026-12-19) |
| 6d | k6 performance suite: N1 and N3 gates, separate workflow (012 S5) | **Done** (2026-12-19) |
| 7a | Terraform (bootstrap and environment), cloud Compose overlay with Caddy, secrets script, CI Terraform checks (013) | **Done** (2026-12-19); nothing applied |
| 7b | First `terraform apply` in me-central-1, first cloud run, then Milestone 1 sign-off | Cost approved 2026-12-19; waiting for the owner's run (runbook) |

When Milestone 1 is complete, a beginner-friendly guide goes into `docs/milestone1/` (see the working agreement).
