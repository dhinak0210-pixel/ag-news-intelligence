# -----------------------------------------------------------------------------
# Security Module Variables
# -----------------------------------------------------------------------------

variable "name_prefix" {
  description = "Resource naming prefix."
  type        = string
}

variable "account_id" {
  description = "AWS project/account ID."
  type        = string
}

variable "aws_region" {
  description = "Selected AWS Region (must remain single-Region ap-southeast-2 in the New AWS Experience)."
  type        = string
  default     = "ap-southeast-2"
}

variable "vpc_id" {
  description = "VPC ID where security groups are created."
  type        = string
}

variable "vpc_cidr" {
  description = "VPC CIDR block for internal DNS egress rules."
  type        = string
}

variable "container_port" {
  description = "FastAPI application port exposed by ECS tasks."
  type        = number
  default     = 8000
}

variable "alb_ingress_cidrs" {
  description = "Allowed IPv4 CIDRs for ALB ingress."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "enable_https" {
  description = "Allow inbound HTTPS (443) on the ALB security group."
  type        = bool
  default     = false
}

variable "s3_bucket_arn" {
  description = "ARN of the S3 artifacts and data bucket."
  type        = string
}

variable "sqs_queue_arn" {
  description = "ARN of the SQS async inference queue."
  type        = string
}

variable "sqs_dlq_arn" {
  description = "ARN of the SQS dead-letter queue."
  type        = string
}

variable "ecr_repository_arns" {
  description = "List of ECR repository ARNs accessible to GitHub Actions OIDC deploy role."
  type        = list(string)
}

variable "cloudwatch_metric_namespace" {
  description = "CloudWatch custom metrics namespace permitted for ECS runtime tasks."
  type        = string
  default     = "AGNews/MLOps"
}

variable "github_repository" {
  description = "GitHub repository (owner/repo) trusted to assume the deploy role via OIDC."
  type        = string
}

variable "create_oidc_provider" {
  description = "Create the AWS IAM OIDC identity provider for GitHub Actions (one per project)."
  type        = bool
  default     = true
}

variable "oidc_provider_arn" {
  description = "Existing GitHub OIDC provider ARN when create_oidc_provider is false."
  type        = string
  default     = ""
}

variable "allowed_sub_patterns" {
  description = "Explicit GitHub OIDC subject claim patterns."
  type        = list(string)
  default     = []
}

variable "enable_split_frontend_service" {
  description = "Allow ALB to forward traffic to split frontend ECS tasks on frontend_port (8080)."
  type        = bool
  default     = false
}

variable "frontend_port" {
  description = "Container TCP port exposed by split frontend Nginx service."
  type        = number
  default     = 8080
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days for optional WAF logs."
  type        = number
  default     = 7
}

variable "enable_waf" {
  description = "Provision a regional AWS WAFv2 Web ACL protecting the ALB in ap-southeast-2."
  type        = bool
  default     = false
}

variable "waf_rate_limit" {
  description = "Maximum requests per 5-minute window allowed from a single IP before WAFv2 rate limiting triggers."
  type        = number
  default     = 2000

  validation {
    condition     = var.waf_rate_limit >= 100
    error_message = "AWS WAFv2 rate_based_statement limit must be at least 100."
  }
}

variable "enable_secrets_manager" {
  description = "Provision an opt-in AWS Secrets Manager secret and grant ecsTaskExecutionRole secretsmanager:GetSecretValue."
  type        = bool
  default     = false
}

variable "secrets_recovery_window_in_days" {
  description = "Recovery window in days before deleted Secrets Manager secret versions are permanently purged."
  type        = number
  default     = 7
}

variable "enable_cloudtrail" {
  description = "Provision a strictly single-Region AWS CloudTrail trail and encrypted S3 audit bucket (ap-southeast-2 only)."
  type        = bool
  default     = false
}

variable "cloudtrail_retention_days" {
  description = "Number of days to retain CloudTrail logs in S3 before lifecycle expiration."
  type        = number
  default     = 90
}

variable "cloudtrail_force_destroy" {
  description = "Allow destroying a non-empty CloudTrail S3 bucket during teardown."
  type        = bool
  default     = false
}

variable "enable_guardduty" {
  description = "Provision an Amazon GuardDuty detector (WARNING: unsupported in the New AWS Experience unless advanced AWS features are activated in AWS Settings)."
  type        = bool
  default     = false
}
