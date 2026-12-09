# Terraform

| Stack | Purpose | Lifecycle |
|---|---|---|
| `bootstrap/` | S3 bucket for Terraform state (versioned, encrypted, public access blocked) in me-central-1 | Created **once** per AWS account; kept between sessions (ADR-0017) |
| `environment/` | VPC, security group, IAM instance profile, EC2, AWS Budgets alarm | `apply` before a session, `destroy` after (UC-0) |

Implemented in the Milestone 1 build. **Nothing is provisioned without the owner's cost approval.**
