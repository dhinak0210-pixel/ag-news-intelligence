# -----------------------------------------------------------------------------
# Dev Environment Input Variables (ap-southeast-2)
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
  default     = "dev"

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
  description = "CIDR block for the dev VPC."
  type        = string
  default     = "10.10.0.0/16"
}

variable "enable_nat_gateway" {
  description = "Provision a NAT Gateway (false by default to avoid NAT charges)."
  type        = bool
  default     = false
}

variable "enable_s3_gateway_endpoint" {
  description = "Attach a free S3 Gateway VPC endpoint to private subnets."
  type        = bool
  default     = true
}

variable "enable_interface_vpc_endpoints" {
  description = "Provision PrivateLink endpoints (ecr.api, ecr.dkr, logs, sqs) for private Fargate pulls."
  type        = bool
  default     = true
}

variable "vpc_endpoint_subnet_count" {
  description = "Number of private AZ subnets for interface VPC endpoints (1 in dev minimizes ENI cost)."
  type        = number
  default     = 1
}

variable "use_private_subnets" {
  description = "Place ECS tasks in private subnets without public IPs (set false only if disabling interface VPC endpoints)."
  type        = bool
  default     = true
}

variable "container_port" {
  description = "TCP port exposed by FastAPI/Uvicorn."
  type        = number
  default     = 8000
}

variable "cpu" {
  description = "Fargate API task CPU units."
  type        = number
  default     = 256
}

variable "memory" {
  description = "Fargate API task memory in MiB."
  type        = number
  default     = 512
}

variable "desired_count" {
  description = "Number of ECS API tasks in dev (0 pauses Fargate compute charges)."
  type        = number
  default     = 1
}

variable "image_tag" {
  description = "Docker image tag in ECR."
  type        = string
  default     = "latest"
}

variable "image_tag_mutability" {
  description = "ECR tag mutability (MUTABLE or IMMUTABLE)."
  type        = string
  default     = "IMMUTABLE"
}

variable "ecr_max_image_count" {
  description = "Maximum images retained in ECR."
  type        = number
  default     = 10
}

variable "allowed_origins" {
  description = "Comma-separated CORS origins (empty defaults to ALB HTTP URL)."
  type        = string
  default     = ""
}

variable "acm_certificate_arn" {
  description = "Optional ACM certificate ARN for ALB HTTPS listener."
  type        = string
  default     = ""
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention in days."
  type        = number
  default     = 7
}

variable "enable_container_insights" {
  description = "Enable ECS Container Insights."
  type        = bool
  default     = false
}

variable "enable_autoscaling" {
  description = "Enable ECS Application Auto Scaling on CPU."
  type        = bool
  default     = false
}

variable "github_repository" {
  description = "GitHub repository (owner/repo) allowed to assume OIDC deploy role."
  type        = string
  default     = "dhinak0210-pixel/ag-news-intelligence"
}

variable "create_oidc_provider" {
  description = "Create the GitHub OIDC IAM identity provider (one per project)."
  type        = bool
  default     = true
}

variable "oidc_provider_arn" {
  description = "Existing GitHub OIDC provider ARN when create_oidc_provider = false."
  type        = string
  default     = ""
}

variable "enable_waf" {
  description = "Attach a regional AWS WAFv2 Web ACL to the dev ALB (disabled by default in dev to avoid WAF monthly/LCU charges)."
  type        = bool
  default     = false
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
  description = "Docker image tag for the split frontend service."
  type        = string
  default     = "latest"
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
  description = "Docker image tag for the async batch worker container."
  type        = string
  default     = "latest"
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
  default     = false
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
  default     = "latest"
}
