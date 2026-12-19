# UC-0 — Environment lifecycle (setup and teardown)

**Goal:** a clean, cheap, repeatable cloud environment for each build or demo session.
**Actors:** Engineer (Praveen). **Requirements:** L5, L6, C8, N8, N16, N17, N18.

![Deployment](../diagrams/svg/hld-01-deployment.svg)

## Flow

| Step | From → To | What happens |
|---|---|---|
| 1 | Engineer → SSM | `scripts/secrets.sh` generates the signing key, service tokens, database, Grafana and UI secrets (and takes the optional Anthropic key) and writes them as SecureString under `/act/runtime/*`; the UI demo passwords go under `/act/demo/*`, which the instance can't read. Done **once per account**, and kept outside Terraform state. |
| 1b | Engineer → S3 (once) | `infra/bootstrap` creates the encrypted, versioned **Terraform state bucket** in me-central-1. It is kept between sessions so apply and destroy work from any machine. |
| 2 | Engineer → AWS (Terraform) | `terraform apply` (state in S3, native lock) creates the VPC, public subnet, internet gateway, security group (443 and 80 in, no 22), IAM instance profile (read `/act/*`, SSM Session Manager), EC2 with encrypted gp3 EBS, and an AWS Budgets alarm |
| 3 | EC2 → GHCR | cloud-init installs Docker and pulls the pinned image versions built by CI |
| 4 | Instance → SSM | At each boot the instance reads `/act/runtime/*` with its role into a memory-only file (tmpfs) that Compose passes to the services. No secrets on disk, in images or in Terraform state ([013](../discussions/013-cloud-deployment.md) D4). |
| 5 | Engineer → Control Tower | The seed script registers the demo catalog (teams, providers, models, routes, consumers) **through the API**, so even seeding is audited. Terraform outputs `https://<ip>.sslip.io`. |
| 6 | Engineer → AWS (Terraform) | `terraform destroy` removes every billable resource. A post-destroy check lists any remaining tagged resources. |

## Failure and edge cases

| Case | Behaviour |
|---|---|
| me-central-1 not enabled on the account | `terraform apply` fails fast with a clear message (precondition check) |
| Let's Encrypt rate limit on sslip.io | Fallback to Caddy's internal CA (browser warning) for that session |
| Budget threshold crossed | Email alarm to the owner. Optional auto-stop of the instance (L6). |
| Forgotten instance | Optional scheduled auto-stop after N hours idle (L6) |

## Decisions in this use case

- **H2** sslip.io hostname, **H4** GHCR images, **H5** instance type, **H6** Terraform state, **H8** no
  SSH (see [003-hld](../discussions/003-hld.md)).
