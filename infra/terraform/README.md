# Terraform

| Stack | Purpose | Lifecycle |
|---|---|---|
| `bootstrap/` | S3 bucket for Terraform state (versioned, KMS-encrypted, TLS only, public access blocked) in me-central-1 | Created **once** per AWS account; kept between sessions (ADR-0017) |
| `environment/` | VPC, security group (80 and 443 in, no SSH), instance role, one EC2 instance with an encrypted disk and an Elastic IP, auto-stop, AWS Budgets alarm | `apply` before a session, `destroy` after (UC-0) |

Design, decisions and the cost estimate: [discussion 013](../../docs/discussions/013-cloud-deployment.md).
**Nothing is provisioned without the owner's cost approval.**

## Running it (owner, with AWS credentials)

Install the pinned Terraform with `tools/ci/install-terraform.sh`, then:

```bash
scripts/secrets.sh
```

```bash
terraform -chdir=infra/terraform/bootstrap init && terraform -chdir=infra/terraform/bootstrap apply
```

```bash
terraform -chdir=infra/terraform/environment init -backend-config="bucket=<state_bucket output>"
```

```bash
terraform -chdir=infra/terraform/environment apply -var="release=<commit SHA with published images>" -var="budget_email=<your address>"
```

The `url` output is the demo; the first boot takes a few minutes (`boot_log` output shows it). Afterwards:

```bash
terraform -chdir=infra/terraform/environment destroy -var="release=<same SHA>" -var="budget_email=<your address>"
```

CI checks formatting and runs `terraform validate` on every push; Trivy scans the configuration.
The provider lock file (`.terraform.lock.hcl`) is created by the first `init` on the owner's machine,
with checksums for every platform, and committed then (step 7b).
