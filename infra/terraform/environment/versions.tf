# Environment stack (UC-0): everything a demo session needs, created before it and destroyed after.
#
#   terraform init -backend-config="bucket=<state bucket from the bootstrap stack>"
#   terraform apply -var="release=<git commit SHA>" -var="budget_email=<owner's address>"
#   terraform destroy
terraform {
  required_version = ">= 1.10.0" # S3-native state locking (ADR-0017)

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.74.0, < 7.0.0"
    }
  }

  backend "s3" {
    key          = "environment/terraform.tfstate"
    region       = "me-central-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project    = "ai-control-tower"
      stack      = "environment"
      managed-by = "terraform"
    }
  }
}
