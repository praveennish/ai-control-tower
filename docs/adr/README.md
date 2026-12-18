# Architecture Decision Records

Format: Michael Nygard's ADR (context, decision, consequences, alternatives).
ADRs are immutable once **Accepted**. To change a decision, add a new ADR that supersedes the old one.
Editorial changes (terminology, file names) are allowed when they carry a dated note pointing to the ADR that caused them.
**Proposed** ADRs await the owner's review.

| ADR | Title | Area | Status |
|---|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | process | Accepted |
| [0002](0002-monorepo-with-a-go-gateway-and-python-services.md) | Monorepo with a Go gateway and Python services | structure | Accepted |
| [0003](0003-go-for-the-gateway-python-for-the-control-tower.md) | Go for the gateway, Python for the Control Tower | language | Accepted |
| [0004](0004-openai-compatible-consumer-api-only.md) | OpenAI-compatible consumer API only | api | Accepted |
| [0005](0005-typed-catalog-resources.md) | Typed catalog resources | api | Accepted |
| [0006](0006-pull-based-signed-policy-bundle.md) | Pull-based, signed policy bundle | governance | Accepted |
| [0007](0007-bounded-staleness-then-fail-closed-d-001.md) | Bounded staleness, then fail closed (D-001) | governance | Accepted |
| [0008](0008-service-token-for-gateway-to-control-tower-auth-mtls-deferred.md) | Service token for gateway-to-Control-Tower auth (mTLS deferred) | security | Accepted |
| [0009](0009-mock-provider-as-a-separate-service-speaking-the-anthropic-a.md) | Mock provider as a separate service speaking the Anthropic API | testing | Accepted |
| [0010](0010-ui-uses-the-control-tower-api-only.md) | UI uses the Control Tower API only | architecture | Accepted |
| [0011](0011-contract-first-public-api-code-first-internal-apis.md) | Contract-first public API, code-first internal APIs | api | Accepted |
| [0012](0012-ui-with-fastapi-jinja2-and-htmx.md) | UI with FastAPI, Jinja2 and HTMX | ui | Accepted |
| [0013](0013-caddy-with-an-sslip-io-hostname-for-tls.md) | Caddy with an sslip.io hostname for TLS | infrastructure | Accepted |
| [0014](0014-self-hosted-grafana-oss-observability-stack.md) | Self-hosted Grafana OSS observability stack | observability | Accepted |
| [0015](0015-container-images-built-by-github-actions-and-published-to-gh.md) | Container images built by GitHub Actions and published to GHCR | delivery | Accepted |
| [0016](0016-single-ec2-instance-with-docker-compose.md) | Single EC2 instance with Docker Compose | infrastructure | Accepted |
| [0017](0017-terraform-with-s3-state-and-native-locking.md) | Terraform with S3 state and native locking | infrastructure | Accepted |
| [0018](0018-hard-daily-spend-cap-through-cost-reservation.md) | Hard daily spend cap through cost reservation | cost | Accepted |
| [0019](0019-host-access-through-ssm-session-manager-no-ssh.md) | Host access through SSM Session Manager, no SSH | security | Accepted |
| [0020](0020-logs-as-json-on-stdout-collected-into-loki.md) | Logs as JSON on stdout, collected into Loki | observability | Accepted |
| [0021](0021-fail-closed-for-controls-fail-open-for-conveniences.md) | Fail closed for controls, fail open for conveniences | principle | Accepted |
| [0022](0022-secrets-in-ssm-parameter-store-never-in-terraform-state.md) | Secrets in SSM Parameter Store, never in Terraform state | security | Accepted |
| [0023](0023-python-tooling-uv-workspace-ruff-mypy-strict-pytest.md) | Python tooling: uv workspace, Ruff, mypy strict, pytest | tooling | Accepted |
| [0024](0024-go-tooling-standard-library-first-slog-go-vet-and-race-tests.md) | Go tooling: standard library first, slog, go vet and race tests | tooling | Accepted |
| [0025](0025-diagrams-as-code-mermaid-rendered-to-svg-and-png.md) | Diagrams as code: Mermaid rendered to SVG and PNG | documentation | Accepted |
| [0026](0026-adopt-ibm-four-layer-terminology.md) | Adopt IBM four-layer terminology (Control Tower vs runtime control plane) | architecture | Accepted |
| [0027](0027-reject-parameters-a-routes-model-cannot-honour.md) | Reject parameters a route's model cannot honour (per-route capability flags) | gateway, contract | Accepted |
| [0028](0028-integration-tests-on-the-compose-stack-and-k6-for-performance.md) | Integration tests on the Compose stack; k6 for performance | testing | Accepted |
| [0029](0029-telemetry-libraries-and-collection.md) | Telemetry libraries and collection (OpenTelemetry SDKs, Prometheus clients) | observability | Accepted |

Template: [0000-template.md](0000-template.md)
