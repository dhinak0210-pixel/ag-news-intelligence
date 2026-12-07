# -----------------------------------------------------------------------------
# Security Module Outputs
# -----------------------------------------------------------------------------

output "alb_security_group_id" {
  description = "Security group ID for the Application Load Balancer."
  value       = aws_security_group.alb.id
}

output "ecs_tasks_security_group_id" {
  description = "Security group ID for ECS API Fargate tasks."
  value       = aws_security_group.ecs_tasks.id
}

output "ecs_worker_security_group_id" {
  description = "Security group ID for ECS SQS batch worker tasks."
  value       = aws_security_group.ecs_worker.id
}

output "ecs_task_execution_role_arn" {
  description = "IAM role ARN used by ECS agent for image pulls and logs."
  value       = aws_iam_role.ecs_task_execution.arn
}

output "ecs_task_role_arn" {
  description = "IAM role ARN assumed at runtime by application tasks."
  value       = aws_iam_role.ecs_task.arn
}

output "github_oidc_provider_arn" {
  description = "GitHub OIDC identity provider ARN."
  value       = local.resolved_oidc_provider_arn
}

output "github_deploy_role_arn" {
  description = "IAM role ARN assumed by GitHub Actions workflows."
  value       = aws_iam_role.github_deploy.arn
}

output "waf_web_acl_arn" {
  description = "Regional AWS WAFv2 Web ACL ARN (empty string when enable_waf = false)."
  value       = try(aws_wafv2_web_acl.alb[0].arn, "")
}

output "secrets_manager_secret_arn" {
  description = "Opt-in AWS Secrets Manager secret ARN (empty string when disabled)."
  value       = try(aws_secretsmanager_secret.app[0].arn, "")
}

output "cloudtrail_arn" {
  description = "Single-Region AWS CloudTrail ARN (empty string when disabled)."
  value       = try(aws_cloudtrail.main[0].arn, "")
}

output "cloudtrail_bucket_name" {
  description = "Encrypted S3 bucket name storing single-Region CloudTrail logs (empty string when disabled)."
  value       = try(aws_s3_bucket.cloudtrail[0].id, "")
}

output "guardduty_detector_id" {
  description = "Amazon GuardDuty detector ID (null when disabled)."
  value       = try(aws_guardduty_detector.main[0].id, null)
}
