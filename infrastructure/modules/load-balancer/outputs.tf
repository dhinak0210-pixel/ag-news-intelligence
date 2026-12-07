# -----------------------------------------------------------------------------
# Load Balancer Module Outputs
# -----------------------------------------------------------------------------

output "alb_id" {
  description = "Application Load Balancer ARN/ID."
  value       = aws_lb.app.id
}

output "alb_dns_name" {
  description = "Public DNS name of the Application Load Balancer."
  value       = aws_lb.app.dns_name
}

output "alb_arn_suffix" {
  description = "ALB ARN suffix for CloudWatch dimensions."
  value       = aws_lb.app.arn_suffix
}

output "target_group_arn" {
  description = "Target group ARN for the ECS API service."
  value       = aws_lb_target_group.app.arn
}

output "target_group_arn_suffix" {
  description = "Target group ARN suffix for CloudWatch dimensions."
  value       = aws_lb_target_group.app.arn_suffix
}

output "frontend_target_group_arn" {
  description = "Target group ARN for the optional split frontend service (null when monolithic)."
  value       = try(aws_lb_target_group.frontend[0].arn, null)
}

output "frontend_target_group_arn_suffix" {
  description = "Target group ARN suffix for the optional split frontend service (null when monolithic)."
  value       = try(aws_lb_target_group.frontend[0].arn_suffix, null)
}

output "listener_arns" {
  description = "Active ALB listener ARNs used for ECS service dependency ordering."
  value       = compact([aws_lb_listener.http.arn, try(aws_lb_listener.https[0].arn, "")])
}
