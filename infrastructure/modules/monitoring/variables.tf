# -----------------------------------------------------------------------------
# Monitoring Module Variables
# -----------------------------------------------------------------------------

variable "name_prefix" {
  description = "Resource naming prefix."
  type        = string
}

variable "aws_region" {
  description = "AWS Region for CloudWatch widgets."
  type        = string
}

variable "alb_arn_suffix" {
  description = "ALB ARN suffix."
  type        = string
}

variable "target_group_arn_suffix" {
  description = "ALB target group ARN suffix."
  type        = string
}

variable "ecs_cluster_name" {
  description = "ECS cluster name."
  type        = string
}

variable "ecs_service_name" {
  description = "ECS API service name."
  type        = string
}

variable "sqs_queue_name" {
  description = "SQS inference queue name."
  type        = string
}

variable "sqs_dlq_name" {
  description = "SQS dead-letter queue name."
  type        = string
}

variable "latency_p95_threshold_seconds" {
  description = "p95 ALB target latency alarm threshold in seconds."
  type        = number
  default     = 0.3
}
