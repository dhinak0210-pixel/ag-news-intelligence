# -----------------------------------------------------------------------------
# Terraform Outputs
# -----------------------------------------------------------------------------

output "alb_dns_name" {
  description = "Public DNS name of the Application Load Balancer."
  value       = aws_lb.app.dns_name
}

output "service_url" {
  description = "Base HTTP URL of the deployed AG News classifier service."
  value       = "http://${aws_lb.app.dns_name}"
}

output "health_check_url" {
  description = "Health check endpoint URL routed through the ALB."
  value       = "http://${aws_lb.app.dns_name}/api/health"
}

output "ecr_repository_url" {
  description = "ECR repository URL for pushing container images."
  value       = aws_ecr_repository.app.repository_url
}

output "s3_model_bucket_name" {
  description = "S3 bucket name for versioned model artifacts."
  value       = aws_s3_bucket.models.bucket
}

output "ecs_cluster_name" {
  description = "Name of the ECS Fargate cluster."
  value       = aws_ecs_cluster.main.name
}

output "ecs_service_name" {
  description = "Name of the ECS Fargate service."
  value       = aws_ecs_service.app.name
}

output "vpc_id" {
  description = "ID of the provisioned VPC."
  value       = aws_vpc.main.id
}
