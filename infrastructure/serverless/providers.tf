terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project        = var.project_name
      Environment    = var.environment
      ManagedBy      = "Terraform"
      DeploymentMode = "ZeroCostServerless"
    }
  }
}

# CloudFront and AWS Budgets operate via the global us-east-1 control plane.
provider "aws" {
  alias  = "us_east_1"
  region = "us-east-1"

  default_tags {
    tags = {
      Project        = var.project_name
      Environment    = var.environment
      ManagedBy      = "Terraform"
      DeploymentMode = "ZeroCostServerless"
    }
  }
}
