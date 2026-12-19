# Terraform

| Stack | Purpose | Lifecycle |
|---|---|---|
| `bootstrap/` | S3 bucket for Terraform state (versioned, KMS-encrypted, TLS only, public access blocked) in me-central-1 | Created **once** per AWS account; kept between sessions (ADR-0017) |
| `environment/` | VPC, security group (80 and 443 in, no SSH), instance role, one EC2 instance with an encrypted disk and an Elastic IP, auto-stop, AWS Budgets alarm | `apply` before a session, `destroy` after (UC-0) |

Design, decisions and the cost estimate: [discussion 013](../../docs/discussions/013-cloud-deployment.md).
**Nothing is provisioned without the owner's cost approval.**

## First cloud run: the runbook (owner)

Everything below runs with **your** AWS credentials. AWS CloudShell in me-central-1 is the simplest
place: it already has the AWS CLI, git and Python. Time: about 30 minutes, most of it waiting.

**A. One-time preparation**

1. In the AWS console: *Account → AWS Regions → Middle East (UAE) → Enable* (free; can take minutes).
2. In GitHub: *Settings → Secrets and variables → Actions → Variables → New repository variable*,
   name `PUBLISH_IMAGES`, value `true`. Then *Actions → ci → Run workflow* on the branch
   `claude/tender-turing-1amkjh`. When it is green, the four images are published.
3. In GitHub: *your profile → Packages*, open each of `act-gateway`, `act-control-tower`, `act-ui` and
   `act-mock-provider`, then *Package settings → Change visibility → Public*. Note the commit SHA of
   the run in step 2: that is the **release**.

**B. In CloudShell (region me-central-1)**

CloudShell keeps only 1 GB in your home folder, and the AWS provider alone unpacks to about 800 MB, so
work in `/tmp` (larger, but cleared when the session ends) with one shared provider copy:

```bash
export TF_PLUGIN_CACHE_DIR=/tmp/tf-plugins UV_CACHE_DIR=/tmp/uv-cache PATH="/tmp/bin:$HOME/.local/bin:$PATH" && mkdir -p /tmp/tf-plugins
```

```bash
cd /tmp && git clone https://github.com/praveennish/ai-control-tower.git && cd ai-control-tower
```

```bash
tools/ci/install-terraform.sh /tmp/bin && curl -LsSf https://astral.sh/uv/install.sh | sh
```

```bash
scripts/secrets.sh
```

```bash
terraform -chdir=infra/terraform/bootstrap init && terraform -chdir=infra/terraform/bootstrap apply
```

Keep the bootstrap stack's small local state outside `/tmp` (the bucket itself is protected from
deletion, and could be imported again if this copy were lost):

```bash
cp infra/terraform/bootstrap/terraform.tfstate "$HOME/act-bootstrap.tfstate"
```

```bash
terraform -chdir=infra/terraform/environment init -backend-config="bucket=<state_bucket from the previous step>"
```

```bash
terraform -chdir=infra/terraform/environment apply -var="release=<release SHA>" -var="budget_email=<your address>"
```

**C. Use it**

- Wait about five minutes, then open the `url` output. Follow the boot with the `boot_log` output.
- UI passwords:

```bash
aws ssm get-parameters-by-path --path /act/demo/ --with-decryption --query 'Parameters[].[Name,Value]' --output text
```

- Load the demo catalog (prints one key per demo consumer): open the `shell` output, then

```bash
sudo act-compose exec control-tower python -m act_control_tower seed-demo
```

- A governed call through the public URL, with a key from the seed output:

```bash
curl -s https://<host>/v1/chat/completions -H "Authorization: Bearer <key>" -H "Content-Type: application/json" -d '{"model":"bank-chat-standard","messages":[{"role":"user","content":"Hello"}]}'
```

**D. Tear down (always)**

```bash
terraform -chdir=infra/terraform/environment destroy -var="release=<release SHA>" -var="budget_email=<your address>"
```

```bash
scripts/leftovers.sh
```

Only the state bucket should remain. The instance also stops itself four hours after each boot, but
the disk and IP keep costing until `destroy`.

CI checks formatting and runs `terraform validate` on every push; Trivy scans the configuration.
The provider lock file (`.terraform.lock.hcl`) is created by the first `init` on the owner's machine,
with checksums for every platform, and committed then (step 7b).
