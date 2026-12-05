# -----------------------------------------------------------------------------
# Bootstrap Outputs
# -----------------------------------------------------------------------------

output "state_bucket_name" {
  description = "S3 bucket name for isolated dev and prod remote Terraform state."
  value       = aws_s3_bucket.tfstate.id
}

output "state_bucket_arn" {
  description = "ARN of the remote Terraform state S3 bucket."
  value       = aws_s3_bucket.tfstate.arn
}

output "dynamodb_lock_table_name" {
  description = "Optional DynamoDB state lock table name (null when using native S3 lockfiles)."
  value       = try(aws_dynamodb_table.tflock[0].name, null)
}

output "aws_region" {
  description = "AWS Region where remote state resources reside."
  value       = var.aws_region
}
