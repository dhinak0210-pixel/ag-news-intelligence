# -----------------------------------------------------------------------------
# Compute Module Outputs
# -----------------------------------------------------------------------------

output "ecs_cluster_id" {
  description = "ID of the ECS cluster."
  value       = aws_ecs_cluster.main.id
}

output "ecs_cluster_arn" {
  description = "ARN of the ECS cluster."
  value       = aws_ecs_cluster.main.arn
}

output "ecs_cluster_name" {
  description = "Name of the ECS cluster."
  value       = aws_ecs_cluster.main.name
}

output "ecs_service_name" {
  description = "Name of the ECS API service."
  value       = aws_ecs_service.app.name
}

output "ecs_task_definition_family" {
  description = "Family name of the ECS API task definition."
  value       = aws_ecs_task_definition.app.family
}

output "worker_service_name" {
  description = "Name of the ECS batch worker service (null when disabled)."
  value       = try(aws_ecs_service.worker[0].name, null)
}

output "worker_task_definition_family" {
  description = "Family name of the ECS batch worker task definition (null when disabled)."
  value       = try(aws_ecs_task_definition.worker[0].family, null)
}

output "frontend_service_name" {
  description = "Name of the ECS split frontend service (null when disabled)."
  value       = try(aws_ecs_service.frontend[0].name, null)
}

output "frontend_task_definition_family" {
  description = "Family name of the ECS split frontend task definition (null when disabled)."
  value       = try(aws_ecs_task_definition.frontend[0].family, null)
}

output "cloudwatch_log_group_name" {
  description = "CloudWatch Log Group name for API containers."
  value       = aws_cloudwatch_log_group.app.name
}
