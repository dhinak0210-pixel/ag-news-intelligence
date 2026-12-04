# -----------------------------------------------------------------------------
# Terraform & AWS Provider Configuration
# -----------------------------------------------------------------------------
# Estimated Monthly AWS Cost Summary (us-east-1, 1 task running 24x7):
#   - Application Load Balancer: ~$16.20/mo base ($0.0225/hr * 720h) + LCU (~$1-$3/mo)
#   - ECS Fargate (0.25 vCPU, 0.5 GB): ~$8.89/mo ($7.29 vCPU + $1.60 memory)
#   - CloudWatch Logs / Container Insights / ECR / S3: ~$0.50-$2.00/mo
#   - NAT Gateway avoided (public subnets + assign_public_ip = true): saves ~$32.85/mo
#   Total estimated baseline: ~$26-$28/month
# -----------------------------------------------------------------------------

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  # Optional remote state backend (uncomment after bootstrapping state bucket/table):
  # backend "s3" {
  #   bucket         = "ag-news-classifier-terraform-state"
  #   key            = "prod/terraform.tfstate"
  #   region         = "us-east-1"
  #   dynamodb_table = "ag-news-classifier-terraform-locks"
  #   encrypt        = true
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  name_prefix = "${var.project_name}-${var.environment}"
}
