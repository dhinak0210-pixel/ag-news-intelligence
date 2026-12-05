# -----------------------------------------------------------------------------
# MLOps Orchestration Module Outputs
# -----------------------------------------------------------------------------

output "state_machine_arn" {
  description = "ARN of the AWS Step Functions retraining state machine."
  value       = aws_sfn_state_machine.retraining.arn
}

output "state_machine_name" {
  description = "Name of the AWS Step Functions retraining state machine."
  value       = aws_sfn_state_machine.retraining.name
}

output "retraining_task_definition_arn" {
  description = "ARN of the ECS Fargate retraining task definition."
  value       = aws_ecs_task_definition.retrain.arn
}

output "retraining_task_role_arn" {
  description = "IAM role ARN assumed by retraining ECS tasks."
  value       = aws_iam_role.retrain_task.arn
}

output "retraining_schedule_rule_arn" {
  description = "ARN of the weekly EventBridge retraining schedule rule (null when disabled)."
  value       = try(aws_cloudwatch_event_rule.weekly_retrain[0].arn, null)
}
