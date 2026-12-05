# -----------------------------------------------------------------------------
# Prod Environment Input Variables (ap-southeast-2)
# -----------------------------------------------------------------------------

variable "project_name" {
  description = "Project identifier prefix for AWS resources."
  type        = string
  default     = "ag-news-mlops"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,24}$", var.project_name))
    error_message = "project_name must be 3-24 lowercase alphanumeric characters or hyphens."
  }
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "prod"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be dev, staging, or prod."
  }
}

variable "aws_region" {
  description = "Selected AWS Region for the Next Big Thing project."
  type        = string
  default     = "ap-southeast-2"
}

variable "vpc_cidr" {
  description = "CIDR block for the prod VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "enable_nat_gateway" {
  description = "Provision a NAT Gateway (false by default; private tasks use VPC endpoints)."
  type        = bool
  default     = false
}

variable "enable_s3_gateway_endpoint" {
  description = "Attach a free S3 Gateway VPC endpoint to private subnets."
  type        = bool
  default     = true
}

variable "enable_interface_vpc_endpoints" {
  description = "Provision multi-AZ PrivateLink endpoints for private Fargate workloads."
  type        = bool
  default     = true
}

variable "vpc_endpoint_subnet_count" {
  description = "Number of private AZ subnets for interface VPC endpoints (2 for prod HA)."
  type        = number
  default     = 2
}

variable "use_private_subnets" {
  description = "Place ECS tasks in private subnets without public IPs."
  type        = bool
  default     = true
}

variable "container_port" {
  description = "TCP port exposed by FastAPI/Uvicorn."
  type        = number
  default     = 8000
}

variable "cpu" {
  description = "Fargate API task CPU units (512 = 0.5 vCPU)."
  type        = number
  default     = 512
}

variable "memory" {
  description = "Fargate API task memory in MiB."
  type        = number
  default     = 1024
}

variable "desired_count" {
  description = "Initial desired ECS API task count."
  type        = number
  default     = 1
}

variable "image_tag" {
  description = "Immutable release tag in ECR for production deployment."
  type        = string
  default     = "prod-initial"
}

variable "image_tag_mutability" {
  description = "ECR tag mutability (IMMUTABLE enforced in prod)."
  type        = string
  default     = "IMMUTABLE"
}

variable "ecr_max_image_count" {
  description = "Maximum images retained in prod ECR."
  type        = number
  default     = 25
}

variable "allowed_origins" {
  description = "Comma-separated CORS origins (empty defaults to ALB HTTP/HTTPS URL)."
  type        = string
  default     = ""
}

variable "acm_certificate_arn" {
  description = "ACM certificate ARN for ALB HTTPS listener (recommended before prod launch)."
  type        = string
  default     = ""
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention in days."
  type        = number
  default     = 30
}

variable "enable_container_insights" {
  description = "Enable ECS Container Insights metrics in prod."
  type        = bool
  default     = true
}

variable "enable_autoscaling" {
  description = "Enable ECS Application Auto Scaling on average CPU."
  type        = bool
  default     = true
}

variable "min_capacity" {
  description = "Minimum ECS task count in prod."
  type        = number
  default     = 1
}

variable "max_capacity" {
  description = "Maximum ECS task count in prod."
  type        = number
  default     = 3
}

variable "github_repository" {
  description = "GitHub repository (owner/repo) allowed to assume OIDC deploy role."
  type        = string
  default     = "dhinak0210-pixel/ag-news-intelligence"
}

variable "create_oidc_provider" {
  description = "Set false when sharing the GitHub OIDC provider created by dev in the same AWS project."
  type        = bool
  default     = false
}

variable "oidc_provider_arn" {
  description = "Existing GitHub OIDC provider ARN from dev when create_oidc_provider = false."
  type        = string
  default     = ""
}

variable "allowed_sub_patterns" {
  description = "Restrict prod OIDC assumption to main branch and GitHub prod environment."
  type        = list(string)
  default = [
    "repo:dhinak0210-pixel/ag-news-intelligence:ref:refs/heads/main",
    "repo:dhinak0210-pixel/ag-news-intelligence:environment:prod",
  ]
}

variable "enable_waf" {
  description = "Attach a regional AWS WAFv2 Web ACL (AWSManagedRules + IP rate limit) to the prod ALB in ap-southeast-2."
  type        = bool
  default     = true
}

variable "waf_rate_limit" {
  description = "Maximum requests per 5-minute window per IP when enable_waf = true."
  type        = number
  default     = 2000
}

variable "enable_secrets_manager" {
  description = "Provision an opt-in AWS Secrets Manager secret and execution role read permission."
  type        = bool
  default     = false
}

variable "enable_cloudtrail" {
  description = "Provision a strictly single-Region AWS CloudTrail trail in ap-southeast-2."
  type        = bool
  default     = false
}

variable "enable_guardduty" {
  description = "Provision Amazon GuardDuty detector (WARNING: unsupported in the New AWS Experience unless advanced AWS features are activated in AWS Settings)."
  type        = bool
  default     = false
}

variable "enable_split_frontend_service" {
  description = "Split frontend into a dedicated Nginx/React ECS service (port 8080) with ALB /api/* vs /* path routing."
  type        = bool
  default     = false
}

variable "create_frontend_repository" {
  description = "Create a dedicated ECR repository for the split frontend container (auto-enabled when enable_split_frontend_service = true)."
  type        = bool
  default     = false
}

variable "frontend_port" {
  description = "TCP port exposed by the split frontend Nginx container."
  type        = number
  default     = 8080
}

variable "frontend_image_tag" {
  description = "Immutable Docker image tag for the split frontend service."
  type        = string
  default     = "prod-initial"
}

variable "frontend_cpu" {
  description = "Fargate CPU units for the split frontend task."
  type        = number
  default     = 256
}

variable "frontend_memory" {
  description = "Fargate memory (MiB) for the split frontend task."
  type        = number
  default     = 512
}

variable "frontend_desired_count" {
  description = "Desired count of split frontend ECS tasks."
  type        = number
  default     = 1
}

variable "enable_worker_service" {
  description = "Enable the async SQS batch worker ECS service and backlog autoscaling."
  type        = bool
  default     = false
}

variable "create_worker_repository" {
  description = "Create a dedicated ECR repository for the batch worker container (auto-enabled when enable_worker_service = true)."
  type        = bool
  default     = false
}

variable "worker_image_tag" {
  description = "Immutable Docker image tag for the async batch worker container."
  type        = string
  default     = "prod-initial"
}

variable "worker_cpu" {
  description = "Fargate CPU units for the batch worker task."
  type        = number
  default     = 256
}

variable "worker_memory" {
  description = "Fargate memory (MiB) for the batch worker task."
  type        = number
  default     = 512
}

variable "worker_desired_count" {
  description = "Initial desired count of batch worker ECS tasks."
  type        = number
  default     = 0
}

variable "worker_min_capacity" {
  description = "Minimum batch worker count for SQS-backlog autoscaling."
  type        = number
  default     = 0
}

variable "worker_max_capacity" {
  description = "Maximum batch worker count for SQS-backlog autoscaling."
  type        = number
  default     = 4
}

variable "worker_sqs_target_messages" {
  description = "Target SQS visible messages threshold for worker autoscaling."
  type        = number
  default     = 5
}

variable "otel_service_name" {
  description = "Optional OpenTelemetry service name for API/worker telemetry."
  type        = string
  default     = ""
}

variable "otel_exporter_otlp_endpoint" {
  description = "Optional OpenTelemetry OTLP collector endpoint URL."
  type        = string
  default     = ""
}

variable "enable_mlops_pipeline" {
  description = "Provision the Step Functions retraining state machine and retraining task definition ($0/hr while idle)."
  type        = bool
  default     = true
}

variable "enable_scheduled_retraining" {
  description = "Enable optional weekly EventBridge schedule for the Step Functions retraining pipeline."
  type        = bool
  default     = false
}

variable "retraining_schedule_expression" {
  description = "EventBridge schedule expression for weekly retraining."
  type        = string
  default     = "cron(0 2 ? * SUN *)"
}

variable "retraining_image_tag" {
  description = "Docker image tag used by the MLOps retraining Fargate task definition."
  type        = string
  default     = "prod-initial"
}
