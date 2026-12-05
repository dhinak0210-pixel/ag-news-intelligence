# -----------------------------------------------------------------------------
# Bootstrap: Remote Terraform S3 State Bucket (+ Optional DynamoDB Lock Table)
# -----------------------------------------------------------------------------
# Estimated Monthly Cost (ap-southeast-2):
#   - S3 Standard State Storage (~KB): <$0.01/month
#   - Native S3 Lockfiles (Terraform >= 1.10 `use_lockfile = true`): $0.00/month
#   - Optional DynamoDB Lock Table (only if create_dynamodb_lock_table = true):
#     PAY_PER_REQUEST (~$0.00/mo within free tier / low plan-apply volume)
# -----------------------------------------------------------------------------

terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = "shared-bootstrap"
      ManagedBy   = "Terraform"
    }
  }
}
