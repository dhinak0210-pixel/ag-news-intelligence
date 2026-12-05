# -----------------------------------------------------------------------------
# Terraform & AWS Provider Configuration (prod - Sydney ap-southeast-2)
# -----------------------------------------------------------------------------

terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  # Remote S3 state backend with native Terraform >=1.10 lockfile (`use_lockfile = true`).
  # After applying infrastructure/bootstrap/terraform-state, uncomment the block below
  # and run: terraform init -migrate-state -backend-config=backend.hcl
  # backend "s3" {
  #   encrypt      = true
  #   use_lockfile = true
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "Terraform"
      Region      = var.aws_region
    }
  }
}
