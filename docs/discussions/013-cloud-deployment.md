# 013 — Cloud deployment: Terraform and the first run (step 7)

| | |
|---|---|
| Status | **7a done** (written and validated, nothing applied) 2026-12-19 (owner: "Write terraform first"). **7b cost approved** 2026-12-19 (owner: "Approve step 7b"); waiting for the owner to run it (runbook in `infra/terraform/README.md`). |
| Requirements | L5, L6, C8, N8, N16, N18 (UC-0); ADR-0013, ADR-0015, ADR-0016, ADR-0017, ADR-0019, ADR-0022 |
| Output | `infra/terraform/bootstrap`, `infra/terraform/environment`, `deploy/compose/docker-compose.cloud.yml`, `deploy/compose/caddy/Caddyfile`, `scripts/secrets.sh`, CI Terraform checks and a gated GHCR publish |

## 1. What step 7 adds

![Deployment](../diagrams/svg/hld-01-deployment.svg)

One `terraform apply` creates the whole environment in AWS me-central-1 (UAE); one `terraform destroy`
removes it. In order:

1. **Once per account:** `scripts/secrets.sh` generates every secret on the owner's machine and writes it
   to SSM Parameter Store. Terraform never sees a secret, so none reaches its state (ADR-0022).
2. **Once per account:** the `bootstrap` stack creates the encrypted, versioned S3 bucket for Terraform
   state, with S3-native locking (ADR-0017). It is kept between sessions, so apply and destroy work
   from any machine.
3. **Each session:** the `environment` stack creates a VPC with one public subnet (no NAT gateway, no
   load balancer), a security group that admits only 80 and 443 (no SSH), an instance role, one
   t3.large instance with an encrypted disk, an Elastic IP and an AWS Budgets alarm.
4. **First boot:** the instance installs Docker and a pinned, checksum-verified Compose plugin, takes
   the Compose files from the exact release commit, reads its secrets from SSM **into memory**
   (`/run`, a tmpfs) and starts the stack from the images CI built and scanned for that commit.
5. **Caddy** is the only public listener. It gets a Let's Encrypt certificate for
   `<ip>.sslip.io`, sends `/v1/*` to the gateway, `/grafana/` to Grafana and everything else to the UI.
   The Control Tower API, PostgreSQL and the observability back ends are not reachable from outside.
6. **Auto-stop:** the instance shuts itself down four hours after each boot, so a forgotten session
   stops costing compute.

## 2. Decisions taken in 7a (within the accepted ADRs)

| ID | Decision | Why |
|---|---|---|
| D1 | Instance **t3.large** (8 GiB, x86_64) | Matches the images CI builds today. t4g.large is 19% cheaper but needs arm64 images, a CI change that saves about USD 0.07 per four-hour session. |
| D2 | Images come from **GHCR**, tagged with the commit SHA, published by CI after the scan passes (ADR-0015). Publishing is **off** until the owner sets the repository variable `PUBLISH_IMAGES=true`. | What runs is exactly what was scanned. Publishing puts packages under the owner's GitHub account, so it is the owner's switch. |
| D3 | Two SSM paths: `/act/runtime/*` (the instance may read) and `/act/demo/*` (UI demo passwords, for people only) | Least privilege: the instance can't read the passwords; the UI receives only their hashes. |
| D4 | A boot script reads `/act/runtime/*` into `/run/act/env` (tmpfs, mode 0600) for Compose | The services read environment variables, as in development. Secrets never touch the disk, an image or Terraform state. This refines UC-0 step 4, which said "services read SSM". |
| D5 | **Elastic IP** | The sslip.io name, and so the certificate, survives auto-stop and restart. |
| D6 | Auto-stop by a systemd timer, 4 hours after boot (variable, 0 turns it off) | No extra AWS service or cost. |
| D7 | IMDSv2 only, hop limit 1 | Containers can't reach the instance's credentials. |
| D8 | An account-wide AWS Budgets alarm, USD 20 a month, at 50%, 80%, 100% and forecast 100%; the email is passed at apply time | Never committed (private). The first two budgets in an account are free. |
| D9 | Ports published in development are removed in the cloud (`!reset`), on top of the security group | Defence in depth; a policy test checks that only Caddy is public. |
| D10 | Test and demo profiles (real Anthropic calls) only in me-central-1 | A precondition in Terraform; data residency (N8). |

## 3. What the gates found in the Terraform

Trivy (step 6c) now scans the Terraform. Its first run reported two findings, recorded as exceptions in
`.trivyignore.yaml` with reasons and an expiry date, **pending the owner's decision**:

- **CRITICAL, unrestricted egress:** the instance may connect out to any address on port 443. It must
  reach GHCR, SSM, Let's Encrypt and (in test and demo) the Anthropic API, none with fixed addresses. The
  alternatives cost money: SSM interface endpoints are about USD 7 a month each, and a filtering proxy
  is another service to run.
- **HIGH, no customer-managed key:** the state bucket is encrypted with the AWS-managed KMS key. A
  customer-managed key costs about USD 1 a month plus a key policy to look after, for a single-owner
  bucket that holds no secrets.

## 4. Cost estimate (AWS public price list for me-central-1, 2026-12-19)

| Item | Price | Notes |
|---|---|---|
| t3.large on demand | USD 0.1003 per hour | While running |
| Public IPv4 (Elastic IP) | USD 0.005 per hour | Charged whenever it exists, running or stopped |
| gp3 disk, 30 GB | USD 0.0968 per GB-month (about USD 0.004 per hour) | While it exists |
| S3 state, SSM standard parameters, AWS Budgets (first two), AWS-managed KMS key | under USD 0.01 a month in total | |
| GHCR (public packages) | free | |
| Anthropic | USD 0 in the dev profile (mock) | test and demo are capped by the daily spend cap (L4, USD 5 a day by default), only if chosen |

| Scenario | Approximate cost |
|---|---|
| One four-hour session, then `terraform destroy` | **about USD 0.45** |
| Milestone 1 sign-off: about five sessions, including first-run fixes | **about USD 2–3** |
| Forgotten after a session: auto-stop stops compute; disk and IP keep costing | about USD 0.22 a day (USD 6.50 a month) until destroyed |
| Forgotten with auto-stop turned off | about USD 2.60 a day (USD 80 a month); the budget alarm emails at USD 10 |

## 5. Questions for the owner (before 7b)

Question 1 answered: **approved** (2026-12-19). Questions 2–5 are answered by carrying out the
runbook's preparation steps (region, images, budget email); the two exceptions stay recorded until the
owner decides otherwise.


1. **Cost:** approve step 7b, the first `terraform apply` in me-central-1, at about USD 0.45 per
   four-hour session and USD 2–3 for Milestone 1 sign-off, in the dev profile (mock, no Anthropic cost)?
2. **Account:** is me-central-1 enabled on the AWS account (it is an opt-in region)? The apply runs from
   your machine or AWS CloudShell, with your AWS credentials; this session has none.
3. **Images:** may CI publish the images to GHCR (`PUBLISH_IMAGES=true`), and will you make the four
   packages public after the first publish, so the instance needs no pull token?
4. **Exceptions:** accept the two Trivy exceptions in section 3, or pay for the alternatives?
5. **Budget:** USD 20 a month, and the email address to give at apply time?

## 6. Before handing over (7b preparation)

- A review of the boot path found a race: the Elastic IP is attached a few seconds after the instance
  starts, so the first package install could run with no internet route. The boot script now waits
  for internet access (up to 10 minutes).
- Added `act-compose` on the instance (seeding and operations), `scripts/leftovers.sh` (lists anything
  still tagged after `destroy`, L5), and a manual *Run workflow* trigger on CI for publishing images.
- The rendered boot script was checked with auto-stop on and off (bash syntax), and the secrets script
  runs its generators in an isolated environment, so it works in CloudShell and leaves a developer's
  environment untouched.
