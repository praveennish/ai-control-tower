# Learning path and reading list

This is what to read, in order, to build and defend AI Control Tower. It is organised by **when you need
it**: before Milestone 1, while building Milestone 1, and before later milestones. Each item says
**why** it matters for this project and **what to focus on**, so you can skip the rest of the page.

Legend: ⭐ = essential, read fully · 🔎 = skim and keep as a reference · ⏱ = rough time

---

## 0. Our own documents first (⏱ 1 h)

Read these in order, because they hold the decisions you will be asked to defend:

1. [Working agreement](../discussions/000-working-agreement.md)
2. [Requirements v1.0](../requirements/requirements.md): especially section 2 (principles) and section 3 (regulatory context)
3. [Requirements discussion](../discussions/001-requirements.md): **D-001** and why we chose bounded staleness
4. [APIs](../discussions/002-apis.md)
5. [HLD](../hld/README.md) and the six use cases

---

## 1. Before Milestone 1: foundations

### 1.1 Go, for a Python developer (⏱ 15–20 h spread over 2 weeks)

You will **read and review** Go in the gateway more than write it from scratch at first. Aim for: syntax,
error handling, structs and interfaces, goroutines and channels, `context`, `net/http`, testing.

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [A Tour of Go](https://go.dev/tour/) | All of it. Interactive, about 4 h. |
| ⭐ | [Go by Example](https://gobyexample.com/) | Structs, interfaces, errors, goroutines, channels, select, context, JSON, HTTP server and client, testing |
| ⭐ | [Learn Go with Tests](https://quii.gitbook.io/learn-go-with-tests) | Chapters: Hello World → Structs → Pointers & errors → Maps → Dependency injection → Mocking → Concurrency → Select → Context → HTTP server. This is how we will build. |
| ⭐ | [Effective Go](https://go.dev/doc/effective_go) | Naming, errors, interfaces, concurrency. Read after the tour. |
| 🔎 | [Go blog: Context](https://go.dev/blog/context) | Request-scoped cancellation and timeouts, used on every gateway request |
| 🔎 | [Go blog: Pipelines and cancellation](https://go.dev/blog/pipelines) | Pattern behind the usage-event batcher |
| 🔎 | [net/http](https://pkg.go.dev/net/http) and [net/http/httputil](https://pkg.go.dev/net/http/httputil) | `Server`, `Client`, `Transport`, timeouts, `ReverseProxy` |
| 🔎 | [Data race detector](https://go.dev/doc/articles/race_detector) | Why we run `go test -race` in CI |
| 🔎 | [log/slog](https://pkg.go.dev/log/slog) | Standard-library structured logging (candidate for the gateway's JSON logs) |
| 🔎 | [crypto/ed25519](https://pkg.go.dev/crypto/ed25519) | Verifying the signed policy bundle (UC-3) |

**Python-to-Go mental model:** errors are values (no exceptions) → `if err != nil`; interfaces are
implicit (duck typing, checked at compile time); goroutines are much cheaper than threads; there are no
classes, only structs with methods; `context.Context` is passed explicitly everywhere.

### 1.2 Modern Python for the Control Tower service (⏱ 6–8 h, mostly refresh)

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [FastAPI tutorial](https://fastapi.tiangolo.com/tutorial/) | Path and body parameters, dependencies (auth), response models, errors, testing, settings |
| ⭐ | [Pydantic v2](https://docs.pydantic.dev/latest/) | Models, validation, settings |
| ⭐ | [SQLAlchemy 2.0 unified tutorial](https://docs.sqlalchemy.org/en/20/tutorial/) | 2.0-style ORM, sessions, transactions |
| 🔎 | [Alembic tutorial](https://alembic.sqlalchemy.org/en/latest/tutorial.html) | Database migrations |
| 🔎 | [httpx](https://www.python-httpx.org/) | Async HTTP client (mock provider, tests) |
| 🔎 | [pytest getting started](https://docs.pytest.org/en/stable/getting-started.html) | Fixtures, parametrize |
| 🔎 | [uv](https://docs.astral.sh/uv/) and [Ruff](https://docs.astral.sh/ruff/) | Packaging, linting and formatting |
| 🔎 | [mypy](https://mypy.readthedocs.io/en/stable/getting_started.html) | `--strict` typing (NFR N15) |
| 🔎 | [cryptography: Ed25519](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/) | Signing the policy bundle (UC-3) |

### 1.3 The two LLM APIs the gateway translates between (⏱ 3 h)

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [OpenAI Chat Completions API reference](https://platform.openai.com/docs/api-reference/chat) | Our **consumer contract**: `messages`, `tools`, `tool_choice`, `tool_calls`, `usage`, `finish_reason`, error shape |
| ⭐ | [Anthropic Messages API: create](https://platform.claude.com/docs/en/api/messages/create) | What the gateway calls: `system`, `messages`, content blocks, `max_tokens`, `stop_reason`, `usage` |
| ⭐ | [Anthropic tool use overview](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview) | `tool_use` and `tool_result` blocks: the hardest part of the translation |
| 🔎 | [Anthropic errors](https://platform.claude.com/docs/en/api/errors) | Mapping provider errors to our 502/504 |
| 🔎 | [Anthropic rate limits](https://platform.claude.com/docs/en/api/rate-limits) | 429 handling, `retry-after` |
| 🔎 | [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing) and [models overview](https://platform.claude.com/docs/en/about-claude/models/overview) | Price book for the spend cap (UC-4) |
| 🔎 | [Anthropic token counting](https://platform.claude.com/docs/en/build-with-claude/token-counting) | Better input estimates for spend reservation (later refinement) |
| 🔎 | [Anthropic Go SDK](https://github.com/anthropics/anthropic-sdk-go) and [Python SDK](https://github.com/anthropics/anthropic-sdk-python) | Reference when writing the provider adapter and tests |

### 1.4 HTTP, containers and the edge (⏱ 4 h)

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [Docker: get started](https://docs.docker.com/get-started/) | Images, containers, volumes, networks |
| ⭐ | [Docker Compose](https://docs.docker.com/compose/) | The whole demo runs as one compose file |
| 🔎 | [Multi-stage builds](https://docs.docker.com/build/building/multi-stage/) | Small, non-root images (ResilientGate lesson) |
| 🔎 | [Caddy: automatic HTTPS](https://caddyserver.com/docs/automatic-https) | How we get free TLS (H2) |
| 🔎 | [sslip.io](https://sslip.io/) | Hostname from an IP address, so no domain purchase |
| 🔎 | [RFC 9110: HTTP semantics, Retry-After](https://www.rfc-editor.org/rfc/rfc9110#name-retry-after) | Used by 429 and 503 |
| 🔎 | [W3C Trace Context](https://www.w3.org/TR/trace-context/) | The `traceparent` header |

---

## 2. While building Milestone 1

### 2.1 Observability: OpenTelemetry, Prometheus, Grafana (⏱ 6 h)

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [OpenTelemetry concepts](https://opentelemetry.io/docs/concepts/) | Traces, spans, context propagation, metrics, logs, Collector |
| ⭐ | [OTel semantic conventions for GenAI](https://opentelemetry.io/docs/specs/semconv/gen-ai/) | `gen_ai.*` attributes on our spans (E1). **Interview topic.** |
| ⭐ | [OTel Go getting started](https://opentelemetry.io/docs/languages/go/getting-started/) | Instrumenting the gateway |
| 🔎 | [OTel Python getting started](https://opentelemetry.io/docs/languages/python/getting-started/) | Instrumenting the Control Tower |
| 🔎 | [OTel Collector](https://opentelemetry.io/docs/collector/) | Receivers, processors, exporters; `filelog` for logs |
| ⭐ | [Prometheus overview](https://prometheus.io/docs/introduction/overview/) | Pull model, metric types |
| ⭐ | [Prometheus metric naming](https://prometheus.io/docs/practices/naming/) and [histograms](https://prometheus.io/docs/practices/histograms/) | Latency histograms, label cardinality |
| 🔎 | [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/) | Dashboards as code (M3) |
| 🔎 | [Grafana Tempo](https://grafana.com/docs/tempo/latest/) and [Loki](https://grafana.com/docs/loki/latest/) | Trace and log stores |
| 🔎 | [Anthropic: OpenTelemetry spans](https://platform.claude.com/docs/en/api/opentelemetry/spans) | How the provider side exposes spans (compare with ours) |

### 2.2 Distributed-systems patterns behind our decisions (⏱ 3 h, high interview value)

| ⭐ | Resource | Why |
|---|---|---|
| ⭐ | [AWS Builders' Library: Static stability using Availability Zones](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/) | The idea behind **D-001** (the data plane keeps working without its control plane; for us, the gateway keeps working without the Control Tower). Know it well enough to explain why we added *bounded* staleness for a bank. |
| ⭐ | [AWS Builders' Library: Avoiding fallback in distributed systems](https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/) | Why fail-closed is safer than a clever fallback |
| ⭐ | [AWS Builders' Library: Timeouts, retries and backoff with jitter](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/) | Provider calls, bundle polling |
| 🔎 | [AWS Builders' Library index](https://aws.amazon.com/builders-library/) | Browse "Fairness in multi-tenant systems" (quotas, Milestone 2) |
| 🔎 | [RFC 8785: JSON canonicalization scheme](https://www.rfc-editor.org/rfc/rfc8785) | Signing JSON deterministically (bundle signature) |

### 2.3 Cloud: AWS and Terraform (⏱ 8 h)

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [Terraform: get started on AWS](https://developer.hashicorp.com/terraform/tutorials/aws-get-started) | `init`, `plan`, `apply`, `destroy`, variables, outputs, state |
| 🔎 | [Terraform AWS provider](https://registry.terraform.io/providers/hashicorp/aws/latest/docs) | Resource reference |
| ⭐ | [Enable an opt-in AWS Region](https://docs.aws.amazon.com/accounts/latest/reference/manage-acct-regions.html) | Turning on **me-central-1 (UAE)** |
| 🔎 | [AWS Regions list](https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html) | Region codes |
| ⭐ | [SSM Parameter Store](https://docs.aws.amazon.com/systems-manager/latest/userguide/systems-manager-parameter-store.html) | SecureString secrets (C8) |
| ⭐ | [SSM Session Manager](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager.html) | Shell access with no SSH port (H8) |
| ⭐ | [AWS Budgets](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html) | Cost alarm (L6) |
| 🔎 | [EC2 on-demand pricing](https://aws.amazon.com/ec2/pricing/on-demand/) | Check me-central-1 prices before we provision |
| 🔎 | [cloud-init](https://cloudinit.readthedocs.io/en/latest/) | Instance bootstrap |
| 🔎 | [GitHub Actions](https://docs.github.com/en/actions) and [GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry) | CI and image delivery (H4) |

### 2.4 SRE foundations (⏱ 5 h; needed by Milestone 3 but shapes Milestone 1 metrics)

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [Google SRE book: Service Level Objectives](https://sre.google/sre-book/service-level-objectives/) | SLI, SLO, SLA, error budgets |
| ⭐ | [SRE workbook: Alerting on SLOs](https://sre.google/workbook/alerting-on-slos/) | **Multi-window burn-rate alerts** (D1). Interview topic. |
| 🔎 | [SRE book contents](https://sre.google/sre-book/table-of-contents/) | Chapters on monitoring, incidents, postmortems |

---

## 3. Before later milestones

### 3.1 Policy, security and AI guardrails (Milestone 2)

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [Open Policy Agent docs](https://www.openpolicyagent.org/docs/latest/) and [Rego policy language](https://www.openpolicyagent.org/docs/latest/policy-language/) | Policy-as-code (B4) |
| ⭐ | [OWASP Top 10 for LLM Applications](https://genai.owasp.org/llm-top-10/) | Our guardrail coverage matrix (N7). Interview topic. |
| 🔎 | [OWASP API Security Top 10](https://owasp.org/API-Security/) | Gateway and Control Tower API risks |
| 🔎 | [OWASP ASVS](https://owasp.org/www-project-application-security-verification-standard/) | Level 2 checklist (N7) |
| ⭐ | [Model Context Protocol](https://modelcontextprotocol.io/) and its [specification](https://modelcontextprotocol.io/specification) | MCP gateway (B8) |

### 3.2 AI governance frameworks (Milestone 4)

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [NIST AI Risk Management Framework](https://www.nist.gov/itl/ai-risk-management-framework) | Govern, Map, Measure, Manage: structure for principles and the control register |
| 🔎 | [ISO/IEC 42001 (AI management system)](https://www.iso.org/standard/81230.html) | Standard summary (the full text is paid); know what it covers |

### 3.3 UAE banking and regulatory context (⏱ 4–6 h, **essential for the panel**)

The exact page addresses on regulator sites change often, so the CBUAE items point to the rulebook and
give the document title to search for.

| ⭐ | Resource | Focus |
|---|---|---|
| ⭐ | [CBUAE Rulebook](https://rulebook.centralbank.ae/) | Search for: **"Outsourcing Regulation for Banks"** (cloud and AI providers, exit plans), **"Model Management Standards"** and **"Model Management Guidance"** (model inventory, validation, monitoring), **"Consumer Protection Regulation"** and **Standards** (data protection, fair treatment), **"Business Continuity"** |
| ⭐ | Search: *"Guidelines for Financial Institutions Adopting Enabling Technologies"* (joint CBUAE, SCA, DFSA, FSRA, 2021) | AI, cloud and API expectations for UAE financial institutions |
| ⭐ | [UAE data protection laws (u.ae)](https://u.ae/en/about-the-uae/digital-uae/data/data-protection-laws) | PDPL (Federal Decree-Law 45 of 2021). Note the carve-out for banking data governed by its own law. |
| 🔎 | Search: *"UAE Information Assurance Regulation" TDRA* | Security controls baseline for critical sectors (formerly the NESA standard) |
| 🔎 | Search: *CBUAE AI guidance* | Check for any newer AI-specific CBUAE guidance before the interview |
| 🔎 | [PCI DSS document library](https://www.pcisecuritystandards.org/document_library/) | Why card numbers are detected and masked |
| 🔎 | [BCBS: Principles for operational resilience](https://www.bis.org/bcbs/publ/d516.htm) | Language for reliability, recovery and third-party risk |

---

## 4. Suggested 3-week schedule (about 1.5 h per day)

| Week | Read | Then build |
|---|---|---|
| 1 | §0, §1.1 (Tour of Go, Go by Example), §1.3 (both LLM APIs) | Scaffold and ADRs together, then the mock provider (Python, familiar ground) |
| 2 | §1.1 (Learn Go with Tests: up to HTTP server), §1.2 refresh, §2.2 | Gateway core in Go, pair-built with tests: auth, routing, adapter |
| 3 | §2.1, §2.3, §1.4 | Control Tower, bundle signing, telemetry, Terraform, first cloud run (after cost approval) |

§2.4 and §3 run alongside Milestones 2–4.
