# -----------------------------------------------------------------------------
# Storage Module Outputs
# -----------------------------------------------------------------------------

output "s3_model_bucket_name" {
  description = "Name of the S3 bucket for models, datasets, and batch results."
  value       = aws_s3_bucket.artifacts.id
}

output "s3_model_bucket_arn" {
  description = "ARN of the S3 artifacts bucket."
  value       = aws_s3_bucket.artifacts.arn
}

output "sqs_queue_url" {
  description = "URL of the SQS inference queue."
  value       = aws_sqs_queue.inference.url
}

output "sqs_queue_arn" {
  description = "ARN of the SQS inference queue."
  value       = aws_sqs_queue.inference.arn
}

output "sqs_queue_name" {
  description = "Name of the SQS inference queue."
  value       = aws_sqs_queue.inference.name
}

output "sqs_dlq_arn" {
  description = "ARN of the SQS dead-letter queue."
  value       = aws_sqs_queue.dlq.arn
}

output "sqs_dlq_url" {
  description = "URL of the SQS dead-letter queue."
  value       = aws_sqs_queue.dlq.url
}

output "sqs_dlq_name" {
  description = "Name of the SQS dead-letter queue."
  value       = aws_sqs_queue.dlq.name
}
