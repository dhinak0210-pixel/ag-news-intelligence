# -----------------------------------------------------------------------------
# Dev Environment Outputs
# -----------------------------------------------------------------------------

output "aws_region" {
  description = "Selected AWS Region for dev."
  value       = var.aws_region
}

output "vpc_id" {
  description = "ID of the dev VPC."
  value       = module.network.vpc_id
}

output "alb_url" {
  description = "Public HTTP/HTTPS URL of the dev Application Load Balancer."
  value       = var.acm_certificate_arn != "" ? "https://${module.load_balancer.alb_dns_name}" : "http://${module.load_balancer.alb_dns_name}"
}

output "ecr_repository_url" {
  description = "ECR repository URL (GitHub Environment variable ECR_REPOSITORY_URL)."
  value       = module.registry.ecr_repository_url
}

output "s3_model_bucket_name" {
  description = "S3 artifacts bucket name (GitHub Environment variable MODEL_S3_BUCKET)."
  value       = module.storage.s3_model_bucket_name
}

output "sqs_queue_url" {
  description = "SQS inference queue URL."
  value       = module.storage.sqs_queue_url
}

output "ecs_cluster_name" {
  description = "ECS cluster name (GitHub Environment variable ECS_CLUSTER_NAME)."
  value       = module.compute.ecs_cluster_name
}

output "ecs_service_name" {
  description = "ECS service name (GitHub Environment variable ECS_SERVICE_NAME)."
  value       = module.compute.ecs_service_name
}

output "ecs_task_definition_family" {
  description = "ECS task family (GitHub Environment variable ECS_TASK_FAMILY)."
  value       = module.compute.ecs_task_definition_family
}

output "github_oidc_provider_arn" {
  description = "GitHub OIDC provider ARN (reuse in prod if sharing the project)."
  value       = module.security.github_oidc_provider_arn
}

output "github_deploy_role_arn" {
  description = "IAM role ARN for GitHub Actions OIDC (GitHub Environment variable AWS_DEPLOY_ROLE_ARN)."
  value       = module.security.github_deploy_role_arn
}

output "cloudwatch_dashboard_name" {
  description = "CloudWatch observability dashboard name."
  value       = module.monitoring.cloudwatch_dashboard_name
}

output "sqs_dlq_url" {
  description = "SQS dead-letter queue URL."
  value       = module.storage.sqs_dlq_url
}

output "worker_repository_url" {
  description = "Dedicated worker ECR repository URL (null when disabled)."
  value       = module.registry.worker_repository_url
}

output "frontend_repository_url" {
  description = "Dedicated split frontend ECR repository URL (null when disabled)."
  value       = module.registry.frontend_repository_url
}

output "ecs_worker_service_name" {
  description = "ECS batch worker service name (null when disabled)."
  value       = module.compute.worker_service_name
}

output "ecs_frontend_service_name" {
  description = "ECS split frontend service name (null when disabled)."
  value       = module.compute.frontend_service_name
}

output "waf_web_acl_arn" {
  description = "Regional AWS WAFv2 Web ACL ARN (empty when disabled)."
  value       = module.security.waf_web_acl_arn
}

output "secrets_manager_secret_arn" {
  description = "Opt-in Secrets Manager secret ARN (empty when disabled)."
  value       = module.security.secrets_manager_secret_arn
}

output "cloudtrail_arn" {
  description = "Single-Region CloudTrail ARN (empty when disabled)."
  value       = module.security.cloudtrail_arn
}

output "retraining_state_machine_arn" {
  description = "Step Functions retraining state machine ARN (null when enable_mlops_pipeline = false)."
  value       = try(module.mlops[0].state_machine_arn, null)
}
