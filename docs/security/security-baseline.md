# Security baseline: OWASP coverage (requirement N7)

| | |
|---|---|
| Requirement | **N7 Security baseline** (Milestones 1–2): TLS everywhere; OWASP ASVS L2 for APIs; an OWASP LLM Top 10 coverage matrix; least privilege; non-root containers; SBOM |
| Status | Written 2026-12-19, at the end of Milestone 1. A **self-assessment** by the owner, not an independent verification. |
| Scope | The consumer API (AI Gateway), the Control Tower API and UI, the deployment (Compose, Terraform) and CI |

This document answers one question for a security reviewer: *for each well-known risk, what does the
platform do today, what is planned, and what is still a gap?* Every "Built" row names the code or test
that proves it.

Status words: **Built** (in the code and tested in CI) · **Partial** (part is built; the rest is named)
· **Planned** (with its milestone) · **Gap** (known, with no plan yet) · **N/A** (not applicable, with
the reason).

## 1. What the platform is defending

A bank's applications send prompts, which can contain customer data, to model providers through one
gateway. The things worth protecting, and where they live:

| Asset | Where | Protection in one line |
|---|---|---|
| Provider API keys (Anthropic) | Gateway environment; SSM in the cloud | Never in git, images, Terraform state, the bundle, logs or the UI |
| Consumer API keys | Shown once; stored as SHA-256 hashes | A hash can't be used to call the gateway |
| Bundle-signing private key | Control Tower memory; SSM in the cloud | Gateways hold only the public key |
| Policy (catalog, entitlements, suspensions, caps) | PostgreSQL; signed bundle in gateway memory | Signed, versioned, audited, fail closed when stale |
| Prompts and replies | In flight only | Never stored, logged, traced or put in metrics |
| Budget | Provider accounts | Hard daily cap by reservation |
| Audit trail | PostgreSQL `audit_events` | Written in the same transaction as each change |

## 2. OWASP Top 10 for LLM Applications (2025 edition)

The gateway is a **control point**, not the model or the application. Some risks are the gateway's job
(cost, access, data leaving the bank); others belong to the application or the model, and the gateway
can only add a layer. The "Owner" column says which.

| Risk | Owner | What the platform does today | Status | Next |
|---|---|---|---|---|
| **LLM01 Prompt injection** | Application, with the platform as a layer | The gateway limits what an injected prompt can *reach*: an application gets only its entitled models; requests are strictly validated; forced tool calls are refused where a model can't honour them (ADR-0027). The gateway does not yet inspect prompt content. | Partial | Input and tool-output injection detection is backlog (C5). The MCP Gateway (M2, B8) adds per-agent tool allow-lists, and human approval for high-impact calls (B14), which limit what a successful injection can do. |
| **LLM02 Sensitive information disclosure** | Platform | No prompt or reply is stored, logged, traced or put in metrics (C7; tests send a card number and check that it appears on no span and in no log line). Logs record only well-formed header values. Errors never echo request content. Provider details stay in logs, not in caller errors. | Partial | UAE PII detection (Emirates ID, UAE IBAN, card PAN, +971 numbers), redaction before non-resident endpoints, and residency enforcement are Milestone 2 (C1–C4). |
| **LLM03 Supply chain** | Platform | Trivy on every push: dependency CVEs, committed secrets, Dockerfile and Terraform misconfiguration, and every image (fails on fixable HIGH or CRITICAL). A CycloneDX SBOM per image. Tools pinned by checksum; images by version or digest; dependency releases at least two weeks old; Go on a supported release. Only approved models and providers are routable (A2). | Built | Scan third-party images (open owner decision); provenance attestations for published images. |
| **LLM04 Data and model poisoning** | Model provider; platform for approval | No training or fine-tuning in scope. Only catalogued, owner-approved models can be routed to; a route serves only if every model behind it is approved. | Partial | Eval gates before a model or route change goes live (M4, G4). |
| **LLM05 Improper output handling** | Application | The gateway returns model output as data in a fixed JSON contract and never executes it; tool calls are passed back as structured `tool_calls` for the application to validate. The UI never renders model output. | Partial | Output guardrails (C6) are backlog; the MCP Gateway (M2) validates tool-call arguments against schemas. |
| **LLM06 Excessive agency** | Platform and application | Per-application entitlements; the kill switch stops a consumer, model, route or all traffic within one poll; agents are catalogued with owner, purpose and allowed tools (A1). | Partial | Agent identity from credentials (B13), per-agent tool allow-lists (B8), human approval with timeout = deny (B14), agent-level kill switch: all Milestone 2. |
| **LLM07 System prompt leakage** | Application | The gateway forwards system prompts as given and never logs them. Applications should not put secrets in prompts; provider keys never travel in prompts. | N/A at the gateway | Output guardrails (backlog C6) could flag leaks. |
| **LLM08 Vector and embedding weaknesses** | Application | No retrieval, vector store or embeddings in scope for Milestone 1. | N/A | Revisit if an embeddings route or RAG service is added. |
| **LLM09 Misinformation** | Application and model | Not a gateway control. Model versions are pinned per route and changes are versioned (`X-ACT-Route: alias@vN`), so an answer can be traced to the model that produced it. | Partial | Quality signals and eval scores (M3, E4); eval-gated releases (M4). |
| **LLM10 Unbounded consumption** | Platform | Hard daily spend cap by worst-case reservation (proven under 200 concurrent requests); `max_tokens` capped per route; 1 MiB request body limit; provider timeout (60 s); server timeouts against slow clients; usage metered per call. | Built | Per-consumer quotas and rate limits with `Retry-After` (M2, B5). |

## 3. OWASP ASVS 5.0, level 2, for the APIs and UI (chapter level)

This maps each ASVS chapter to what exists. It is a chapter-level self-assessment to show coverage and
gaps, not a requirement-by-requirement verification; a formal L2 verification is a task for an
independent reviewer.

| ASVS chapter | What the platform does | Status |
|---|---|---|
| **V1 Encoding and sanitization** | JSON in and out with standard encoders; Jinja2 auto-escaping in the UI; no SQL built from strings (SQLAlchemy); structured logs, and only well-formed header values reach them. | Built |
| **V2 Validation and business logic** | Strict request validation against the OpenAPI contract (unknown fields refused, types, ranges, message roles and fields, tool rules), fuzzed in CI; Pydantic models with `extra="forbid"` on the Control Tower; business rules (approval chain, one active suspension per asset, cap required for priced models) enforced in the database transaction. | Built |
| **V3 Web frontend security** | Strict Content-Security-Policy with no inline script or style; `X-Frame-Options: DENY`; `nosniff`; `Referrer-Policy: no-referrer`; `no-store` on every page; htmx vendored after an integrity check. | Built |
| **V4 API and web service** | Consistent error envelope with a request ID and no internal details; correct status codes per the contract; HTTP methods fixed per route; the Control Tower API is internal only; request size limits. | Built |
| **V5 File handling** | No file uploads anywhere. | N/A |
| **V6 Authentication** | Consumer API: 256-bit random keys, shown once, stored as SHA-256. UI: scrypt-hashed passwords (the UI holds only hashes), one generic message and equal timing for unknown users. Service tokens compared in constant time. **Gaps:** no login rate limiting or lockout in the UI; no multi-factor authentication; demo accounts only. | Partial (SSO/OIDC is backlog B3b) |
| **V7 Session management** | Signed cookie, HttpOnly, SameSite=Strict, Secure in the cloud, 8-hour lifetime; the session is cleared and the CSRF token reissued at login; logout clears it. **Gap:** no idle timeout or server-side revocation (cookie sessions). | Partial |
| **V8 Authorization** | Consumers: entitlements checked on every request, unknown and unentitled models indistinguishable (`404`). UI: three roles checked on the server for every action. Control Tower: admin and gateway tokens with different powers; every change names the acting person. | Built |
| **V9 Self-contained tokens** | The signed policy bundle is the platform's self-contained token: Ed25519, key ID checked, `kind` checked, issue time strictly increasing, strict decoding. No JWTs are used. | Built |
| **V10 OAuth and OIDC** | Not used yet. | Planned (backlog B3b) |
| **V11 Cryptography** | Ed25519 (standard libraries) for policy; SHA-256 for API keys (high-entropy secrets); scrypt for passwords; secrets from the OS CSPRNG; integer money, no floats. | Built |
| **V12 Secure communication** | TLS at the edge with automatic certificates (Caddy) and HSTS; outbound HTTPS to providers. **Gap:** inside the instance, service-to-service traffic is plain HTTP on the private Docker network (the bundle's signature protects integrity, not confidentiality). | Partial (mTLS planned, ADR-0008) |
| **V13 Configuration** | Secrets only from SSM or a git-ignored file; fail-fast settings validation; non-root containers on minimal images; no SSH; IMDSv2 with hop limit 1; policy tests on Compose; Trivy misconfiguration scan of Dockerfiles and Terraform. **Gap:** capabilities not yet dropped; root filesystems not read-only. | Partial |
| **V14 Data protection** | No prompt persistence; encrypted disk and state bucket; synthetic data only; key page and all UI pages `no-store`. | Built for Milestone 1 (residency and PII are M2) |
| **V15 Secure coding and architecture** | Minimal dependencies (Go standard library first); dependency scanning; race detector, fuzzing and concurrency tests; fail-closed design (ADR-0021); a documented threat surface (this file). | Built |
| **V16 Security logging and error handling** | JSON logs with request and trace IDs; security events named (`security.bundle_signature_invalid`); every change audited with who, what and why in the same transaction; errors never leak internals. **Gap:** audit log is not yet tamper-evident; no SIEM forwarding. | Partial (hash chain F1 and SIEM F5 are M2) |
| **V17 WebRTC** | Not used. | N/A |

## 4. The rest of N7

| N7 item | Status | Evidence |
|---|---|---|
| TLS everywhere | **Partial.** Public edge: TLS with automatic certificates and HSTS (Caddy, written; first used in the cloud run). Outbound: HTTPS. Internal: plain HTTP on a private network. | `deploy/compose/caddy/Caddyfile`, ADR-0013; mTLS ADR-0008 |
| Least privilege | **Built.** Instance role reads only `/act/runtime/*` in SSM; demo passwords under `/act/demo/*` are unreadable by it; gateway token can only fetch bundles and send usage; UI roles; security group admits only 80 and 443. | `infra/terraform/environment/iam.tf`, `security.py`, `auth.py` |
| Non-root containers | **Built.** Every image runs as a non-root user; the one exception (the log collector, read-only mount) is documented and enforced by a policy test. | `tests/policy/test_deployment_policy.py`, ADR-0029 |
| SBOM | **Built.** CycloneDX SBOM per image on every push, kept 90 days. | `tools/ci/scan.sh`, CI `images` job |

## 5. Known gaps, in priority order

1. **Internal traffic is not encrypted** (V12). Fix: mTLS between gateway and Control Tower, per-gateway
   credentials (ADR-0008). Until then the bundle's signature protects its integrity.
2. **Shared gateway token** can send usage events; fake usage could fill a spend cap and block paid
   models. Fix: per-gateway credentials and plausibility checks on reported usage.
3. **UI login has no rate limiting, lockout or MFA** (V6). Fix: SSO with the bank's identity provider
   (B3b); a login rate limit meanwhile.
4. **Container hardening** (V13): drop capabilities, read-only root filesystems, `no-new-privileges`.
   A few lines in Compose.
5. **Audit log not tamper-evident, no SIEM** (V16). Milestone 2 (F1, F5).
6. **Signing key in process memory.** Fix: sign through an HSM or cloud KMS so the private key never
   leaves the hardware; support two trusted keys during rotation.

## 6. Records

[ADR-0006 signed bundle](../adr/0006-pull-based-signed-policy-bundle.md) ·
[ADR-0007 fail closed](../adr/0007-bounded-staleness-then-fail-closed-d-001.md) ·
[ADR-0008 service tokens](../adr/0008-service-token-for-gateway-to-control-tower-auth-mtls-deferred.md) ·
[ADR-0021 fail closed for controls](../adr/0021-fail-closed-for-controls-fail-open-for-conveniences.md) ·
[ADR-0022 secrets](../adr/0022-secrets-in-ssm-parameter-store-never-in-terraform-state.md) ·
[012 supply chain and UI](../discussions/012-m1-remaining-scope.md) ·
[013 cloud deployment](../discussions/013-cloud-deployment.md) ·
[test strategy](../testing/test-strategy.md)
