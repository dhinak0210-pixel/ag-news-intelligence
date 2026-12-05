# -----------------------------------------------------------------------------
# Compute Module Variables
# -----------------------------------------------------------------------------

variable "name_prefix" {
  description = "Resource naming prefix."
  type        = string
}

variable "aws_region" {
  description = "AWS Region for CloudWatch log driver and SDK calls."
  type        = string
}

variable "public_subnet_ids" {
  description = "Public subnet IDs (used only when use_private_subnets = false)."
  type        = list(string)
}

variable "private_subnet_ids" {
  description = "Private subnet IDs for isolated Fargate workloads."
  type        = list(string)
}

variable "use_private_subnets" {
  description = "Run Fargate tasks in private subnets without public IPs (requires VPC endpoints or NAT Gateway)."
  type        = bool
  default     = true
}

variable "ecs_tasks_security_group_id" {
  description = "Security group ID for ECS API tasks."
  type        = string
}

variable "ecs_worker_security_group_id" {
  description = "Security group ID for ECS batch worker tasks."
  type        = string
}

variable "ecs_task_execution_role_arn" {
  description = "IAM role ARN for ECS agent execution."
  type        = string
}

variable "ecs_task_role_arn" {
  description = "IAM role ARN assumed by application containers."
  type        = string
}

variable "ecr_repository_url" {
  description = "ECR repository URL for the primary API/frontend image."
  type        = string
}

variable "image_tag" {
  description = "Docker image tag deployed for the API task."
  type        = string
  default     = "latest"
}

variable "s3_model_bucket_name" {
  description = "S3 bucket name for model artifacts and batch results."
  type        = string
}

variable "sqs_queue_url" {
  description = "SQS inference queue URL."
  type        = string
}

variable "sqs_queue_name" {
  description = "SQS inference queue name for backlog-driven worker autoscaling."
  type        = string
  default     = ""
}

variable "sqs_dlq_url" {
  description = "SQS dead-letter queue URL passed to API and worker containers."
  type        = string
  default     = ""
}

variable "batch_backend" {
  description = "Batch inference backend override ('aws' or 'local'; defaults to 'aws' when sqs_queue_url is non-empty)."
  type        = string
  default     = ""
}

variable "otel_service_name" {
  description = "Optional OpenTelemetry service name for API and worker containers."
  type        = string
  default     = ""
}

variable "otel_exporter_otlp_endpoint" {
  description = "Optional OpenTelemetry OTLP exporter endpoint URL for API and worker containers."
  type        = string
  default     = ""
}

variable "target_group_arn" {
  description = "ALB target group ARN for API tasks."
  type        = string
}

variable "listener_arns" {
  description = "ALB listener ARNs confirming listener readiness."
  type        = list(string)
}

variable "default_allowed_origin" {
  description = "Fallback HTTP origin derived from ALB DNS when allowed_origins is empty."
  type        = string
}

variable "allowed_origins" {
  description = "Explicit comma-separated CORS origins."
  type        = string
  default     = ""
}

variable "container_port" {
  description = "Container TCP port exposed by Uvicorn/FastAPI."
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
  description = "Desired count of API tasks (0 pauses Fargate compute charges)."
  type        = number
  default     = 1
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days."
  type        = number
  default     = 7
}

variable "enable_container_insights" {
  description = "Enable ECS Container Insights."
  type        = bool
  default     = false
}

variable "enable_autoscaling" {
  description = "Enable ECS Application Auto Scaling on average CPU."
  type        = bool
  default     = false
}

variable "min_capacity" {
  description = "Minimum ECS task count when autoscaling is enabled."
  type        = number
  default     = 1
}

variable "max_capacity" {
  description = "Maximum ECS task count when autoscaling is enabled."
  type        = number
  default     = 3
}

variable "autoscaling_cpu_target" {
  description = "Target average CPU percentage for autoscaling."
  type        = number
  default     = 70
}

variable "enable_worker_service" {
  description = "Enable dedicated async SQS worker ECS service (Phase 5)."
  type        = bool
  default     = false
}

variable "worker_ecr_repository_url" {
  description = "Optional dedicated ECR URL for batch worker image."
  type        = string
  default     = null
}

variable "worker_image_tag" {
  description = "Image tag for batch worker container."
  type        = string
  default     = "latest"
}

variable "worker_cpu" {
  description = "Fargate batch worker CPU units."
  type        = number
  default     = 256
}

variable "worker_memory" {
  description = "Fargate batch worker memory in MiB."
  type        = number
  default     = 512
}

variable "worker_desired_count" {
  description = "Desired count of batch worker tasks."
  type        = number
  default     = 0
}

variable "worker_min_capacity" {
  description = "Minimum batch worker task count for SQS-backlog Application Auto Scaling."
  type        = number
  default     = 0
}

variable "worker_max_capacity" {
  description = "Maximum batch worker task count for SQS-backlog Application Auto Scaling."
  type        = number
  default     = 4
}

variable "worker_sqs_target_messages" {
  description = "Target visible SQS messages per worker scaling policy before scaling out."
  type        = number
  default     = 5
}

variable "enable_split_frontend_service" {
  description = "Deploy a dedicated Nginx/React frontend ECS Fargate service (port 8080) behind the ALB."
  type        = bool
  default     = false
}

variable "frontend_ecr_repository_url" {
  description = "Dedicated ECR repository URL for the split frontend image."
  type        = string
  default     = null
}

variable "frontend_image_tag" {
  description = "Image tag for the split frontend container."
  type        = string
  default     = "latest"
}

variable "frontend_port" {
  description = "Container TCP port exposed by the split frontend service."
  type        = number
  default     = 8080
}

variable "frontend_cpu" {
  description = "Fargate split frontend task CPU units."
  type        = number
  default     = 256
}

variable "frontend_memory" {
  description = "Fargate split frontend task memory in MiB."
  type        = number
  default     = 512
}

variable "frontend_desired_count" {
  description = "Desired count of split frontend ECS tasks."
  type        = number
  default     = 1
}

variable "frontend_target_group_arn" {
  description = "ALB target group ARN for the split frontend service."
  type        = string
  default     = null
}

variable "frontend_health_check_path" {
  description = "HTTP health check path served by the split frontend Nginx container."
  type        = string
  default     = "/healthz"
}

variable "frontend_api_upstream" {
  description = "Optional API_UPSTREAM URL passed to the split frontend Nginx container."
  type        = string
  default     = ""
}
