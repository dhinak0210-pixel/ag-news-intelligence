locals {
  resolved_public_url = var.enable_cloudfront ? "https://${aws_cloudfront_distribution.app[0].domain_name}" : trimsuffix(aws_lambda_function_url.api.function_url, "/")
}

output "cloudfront_distribution_id" {
  description = "CloudFront Distribution ID (empty when direct HTTPS Lambda Function URL mode is active)."
  value       = var.enable_cloudfront ? aws_cloudfront_distribution.app[0].id : ""
}

output "cloudfront_domain_name" {
  description = "CloudFront HTTPS domain name (empty when direct HTTPS Lambda Function URL mode is active)."
  value       = var.enable_cloudfront ? aws_cloudfront_distribution.app[0].domain_name : ""
}

output "public_url" {
  description = "Public HTTPS entrypoint serving the React SPA and /api/* endpoints."
  value       = local.resolved_public_url
}

output "api_health_url" {
  description = "Public HTTPS health check URL."
  value       = "${local.resolved_public_url}/api/health"
}

output "lambda_function_name" {
  description = "Deployed Lambda function name in the assigned project region."
  value       = aws_lambda_function.api.function_name
}

output "lambda_function_arn" {
  description = "Deployed Lambda function ARN."
  value       = aws_lambda_function.api.arn
}

output "lambda_function_url" {
  description = "Direct Lambda Function URL (protected against bypass by x-origin-verify)."
  value       = aws_lambda_function_url.api.function_url
}

output "web_s3_bucket" {
  description = "Private S3 bucket hosting compiled React static assets."
  value       = aws_s3_bucket.web.id
}

output "data_s3_bucket" {
  description = "Private S3 bucket storing the Lambda artifact ZIP and batch prediction jobs."
  value       = aws_s3_bucket.data.id
}

output "log_group_name" {
  description = "CloudWatch Log Group storing structured JSON access logs and model startup logs."
  value       = aws_cloudwatch_log_group.lambda.name
}

output "budget_name" {
  description = "AWS Budgets cost-guard name."
  value       = aws_budgets_budget.monthly_guard.name
}

output "origin_verify_token" {
  description = "Shared secret attached by CloudFront when forwarding /api/* requests to Lambda."
  value       = random_password.origin_verify_token.result
  sensitive   = true
}
