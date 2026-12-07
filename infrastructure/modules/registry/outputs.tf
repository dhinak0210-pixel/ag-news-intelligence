# -----------------------------------------------------------------------------
# Registry Module Outputs
# -----------------------------------------------------------------------------

output "ecr_repository_url" {
  description = "Primary application ECR repository URL."
  value       = aws_ecr_repository.app.repository_url
}

output "ecr_repository_arn" {
  description = "Primary application ECR repository ARN."
  value       = aws_ecr_repository.app.arn
}

output "worker_repository_url" {
  description = "Batch worker ECR repository URL (null if disabled)."
  value       = try(aws_ecr_repository.worker[0].repository_url, null)
}

output "frontend_repository_url" {
  description = "Split frontend ECR repository URL (null if disabled)."
  value       = try(aws_ecr_repository.frontend[0].repository_url, null)
}

output "ecr_repository_arns" {
  description = "List of all created ECR repository ARNs."
  value = compact([
    aws_ecr_repository.app.arn,
    try(aws_ecr_repository.worker[0].arn, ""),
    try(aws_ecr_repository.frontend[0].arn, ""),
  ])
}
