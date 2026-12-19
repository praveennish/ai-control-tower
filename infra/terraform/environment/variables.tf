variable "region" {
  description = "AWS region. me-central-1 (UAE) for data residency (N8); the region must be enabled on the account."
  type        = string
  default     = "me-central-1"
}

variable "release" {
  description = "Git commit SHA to deploy: the compose files are taken from it, and the images CI built and scanned for it (ADR-0015)."
  type        = string
  validation {
    condition     = can(regex("^[0-9a-f]{40}$", var.release))
    error_message = "release must be a full 40-character git commit SHA."
  }
}

variable "budget_email" {
  description = "Where AWS Budgets alarms go. Passed at apply time, never committed."
  type        = string
  sensitive   = true
  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.budget_email))
    error_message = "budget_email must be an email address."
  }
}

variable "instance_type" {
  description = "One instance runs the whole stack (ADR-0016). t3.large: 8 GiB, x86_64, matching the images CI builds."
  type        = string
  default     = "t3.large"
  validation {
    condition     = contains(["t3.medium", "t3.large", "t3.xlarge"], var.instance_type)
    error_message = "instance_type must be t3.medium, t3.large or t3.xlarge (x86_64 images)."
  }
}

variable "root_volume_gb" {
  description = "Encrypted gp3 root volume size."
  type        = number
  default     = 30
  validation {
    condition     = var.root_volume_gb >= 20 && var.root_volume_gb <= 100
    error_message = "root_volume_gb must be from 20 to 100."
  }
}

variable "profile" {
  description = "Run profile (L1): dev (mock provider), test (Anthropic) or demo (Anthropic and fault injection)."
  type        = string
  default     = "dev"
  validation {
    condition     = contains(["dev", "test", "demo"], var.profile)
    error_message = "profile must be dev, test or demo."
  }
}

variable "auto_stop_hours" {
  description = "Stop the instance this many hours after each boot, so a forgotten session stops costing compute (L6). 0 turns it off."
  type        = number
  default     = 4
  validation {
    condition     = var.auto_stop_hours >= 0 && var.auto_stop_hours <= 24
    error_message = "auto_stop_hours must be from 0 to 24."
  }
}

variable "budget_monthly_usd" {
  description = "AWS Budgets monthly limit for the account; alarms at 50%, 80% and 100% (actual) and 100% (forecast)."
  type        = number
  default     = 20
}

variable "public_cidrs" {
  description = "Who may reach the demo URL on 80 and 443. The demo is public by design (N18); narrow it for private sessions."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "image_registry" {
  description = "Where CI publishes the scanned images (ADR-0015)."
  type        = string
  default     = "ghcr.io/praveennish"
}

variable "repository_url" {
  description = "Public repository the instance takes the compose files from."
  type        = string
  default     = "https://github.com/praveennish/ai-control-tower.git"
}
