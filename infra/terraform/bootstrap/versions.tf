# Bootstrap stack (ADR-0017): the S3 bucket that holds the environment stack's Terraform state.
# Created once per AWS account and kept between sessions. Its own state is local: it manages one
# bucket, and if that state is lost the bucket can be imported again.
terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.74.0, < 7.0.0"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project    = "ai-control-tower"
      stack      = "bootstrap"
      managed-by = "terraform"
    }
  }
}
