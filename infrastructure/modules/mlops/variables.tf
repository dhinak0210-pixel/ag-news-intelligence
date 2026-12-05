# -----------------------------------------------------------------------------
# MLOps Orchestration Module Variables (Step Functions Retraining Pipeline)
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
  description = "Selected AWS Region (single-Region ap-southeast-2 in the New AWS Experience)."
  type        = string
  default     = "ap-southeast-2"
}

variable "ecs_cluster_arn" {
  description = "ARN of the ECS cluster running retraining Fargate tasks."
  type        = string
}

variable "ecs_cluster_name" {
  description = "Name of the ECS cluster running retraining Fargate tasks."
  type        = string
}

variable "ecs_task_execution_role_arn" {
  description = "IAM execution role ARN used by ECS to pull retraining images and emit logs."
  type        = string
}

variable "ecr_repository_url" {
  description = "ECR repository URL containing the retraining-capable ML/backend image."
  type        = string
}

variable "retrain_image_tag" {
  description = "Docker image tag used by the retraining Fargate task definition."
  type        = string
  default     = "latest"
}

variable "retrain_cpu" {
  description = "Fargate CPU units for retraining tasks."
  type        = number
  default     = 512
}

variable "retrain_memory" {
  description = "Fargate memory (MiB) for retraining tasks."
  type        = number
  default     = 1024
}

variable "retrain_command" {
  description = "Default container command for the retraining ECS task."
  type        = list(string)
  default     = ["python", "-m", "ml.training.train"]
}

variable "subnet_ids" {
  description = "VPC subnet IDs for Fargate retraining task networking."
  type        = list(string)
}

variable "use_private_subnets" {
  description = "Whether retraining Fargate tasks run in private subnets without public IPs."
  type        = bool
  default     = true
}

variable "ecs_worker_security_group_id" {
  description = "Security group ID attached to retraining Fargate tasks (HTTPS/DNS egress only)."
  type        = string
}

variable "s3_model_bucket_name" {
  description = "S3 bucket name for datasets, candidate models, drift reports, and promoted models."
  type        = string
}

variable "s3_model_bucket_arn" {
  description = "S3 bucket ARN for least-privilege retraining IAM access."
  type        = string
}

variable "cloudwatch_metric_namespace" {
  description = "CloudWatch custom metrics namespace for retraining/drift metrics."
  type        = string
  default     = "AGNews/MLOps"
}

variable "drift_threshold" {
  description = "Maximum allowed distribution drift score before triggering retraining promotion safeguards."
  type        = number
  default     = 0.15
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days for Step Functions and retraining tasks."
  type        = number
  default     = 14
}

variable "enable_xray_tracing" {
  description = "Enable AWS X-Ray active tracing on the Step Functions state machine ($0/mo when idle)."
  type        = bool
  default     = true
}

variable "enable_scheduled_retraining" {
  description = "Enable an optional weekly EventBridge schedule triggering the Step Functions retraining state machine."
  type        = bool
  default     = false
}

variable "retraining_schedule_expression" {
  description = "EventBridge schedule expression when enable_scheduled_retraining = true (default: weekly Sunday 02:00 UTC)."
  type        = string
  default     = "cron(0 2 ? * SUN *)"
}
