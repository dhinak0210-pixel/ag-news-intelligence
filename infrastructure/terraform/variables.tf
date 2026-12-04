# -----------------------------------------------------------------------------
# Input Variables
# -----------------------------------------------------------------------------

variable "project_name" {
  description = "Project identifier used as a prefix for AWS resources."
  type        = string
  default     = "ag-news-classifier"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,24}$", var.project_name))
    error_message = "project_name must be 3-24 lowercase alphanumeric characters or hyphens so ALB/S3 name limits are respected."
  }
}

variable "environment" {
  description = "Deployment environment name (dev, staging, or prod)."
  type        = string
  default     = "prod"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "aws_region" {
  description = "AWS region for all provisioned infrastructure."
  type        = string
  default     = "us-east-1"
}

variable "vpc_cidr" {
  description = "CIDR block for the dedicated VPC."
  type        = string
  default     = "10.0.0.0/16"
}

variable "container_port" {
  description = "TCP port exposed by the FastAPI/Uvicorn container."
  type        = number
  default     = 8000

  validation {
    condition     = var.container_port >= 1 && var.container_port <= 65535
    error_message = "container_port must be a valid TCP port between 1 and 65535."
  }
}

variable "cpu" {
  description = "Fargate task CPU units (256 = 0.25 vCPU, lowest-cost tier)."
  type        = number
  default     = 256
}

variable "memory" {
  description = "Fargate task memory in MiB (512 MiB pairs with 256 CPU units)."
  type        = number
  default     = 512
}

variable "desired_count" {
  description = "Number of ECS Fargate tasks to maintain in the service."
  type        = number
  default     = 1

  validation {
    condition     = var.desired_count >= 0
    error_message = "desired_count must be 0 or greater."
  }
}

variable "allowed_origins" {
  description = "Comma-separated CORS origins for FastAPI ALLOWED_ORIGINS. Leave empty to default to the ALB HTTP origin."
  type        = string
  default     = ""
}

variable "image_tag" {
  description = "Docker image tag in ECR to deploy to ECS Fargate."
  type        = string
  default     = "latest"
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days."
  type        = number
  default     = 14
}
