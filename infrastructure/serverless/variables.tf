variable "aws_region" {
  description = "Primary AWS Region assigned to this project (ap-southeast-2 Sydney per project SCP)."
  type        = string
  default     = "ap-southeast-2"
}

variable "project_name" {
  description = "Short lowercase project identifier used in resource names and tags."
  type        = string
  default     = "ag-news-classifier"
}

variable "environment" {
  description = "Deployment environment label."
  type        = string
  default     = "prod"
}

variable "lambda_zip_path" {
  description = "Relative path to the built Python 3.12 x86_64 Lambda ZIP artifact."
  type        = string
  default     = "../../build/ag-news-lambda.zip"
}

variable "lambda_memory_mb" {
  description = "Lambda memory allocation in MB (1024 MB yields fast cold start within 400k GB-s free tier)."
  type        = number
  default     = 1024

  validation {
    condition     = var.lambda_memory_mb >= 512 && var.lambda_memory_mb <= 3008
    error_message = "lambda_memory_mb must be between 512 and 3008 MB."
  }
}

variable "lambda_timeout_seconds" {
  description = "Maximum Lambda execution duration in seconds."
  type        = number
  default     = 30

  validation {
    condition     = var.lambda_timeout_seconds >= 10 && var.lambda_timeout_seconds <= 60
    error_message = "lambda_timeout_seconds must be between 10 and 60 seconds."
  }
}

variable "lambda_reserved_concurrency" {
  description = "Optional reserved concurrency cap; leave null when project Lambda quota is at the 10-execution starter floor."
  type        = number
  default     = null
}

variable "predict_rate_limit" {
  description = "Per-client SlowAPI rate limit on POST /api/predict."
  type        = string
  default     = "30/minute"
}

variable "allowed_origins" {
  description = "Comma-separated strict CORS origins allowed by FastAPI (set to the CloudFront HTTPS URL)."
  type        = string
  default     = "http://localhost:5173"
}

variable "git_commit" {
  description = "Git commit SHA exposed in GET /api/health."
  type        = string
  default     = ""
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days (keeps logs well below 5 GB Always Free cap)."
  type        = number
  default     = 7
}

variable "cloudfront_price_class" {
  description = "CloudFront price class (PriceClass_All included in 1 TB/month Always Free tier)."
  type        = string
  default     = "PriceClass_All"
}

variable "enable_cloudfront" {
  description = "Enable CloudFront CDN frontend distribution (requires AWS Support CloudFront verification on brand-new accounts; when false, Lambda Function URL serves both SPA + /api/* over native HTTPS)."
  type        = bool
  default     = false
}

variable "budget_limit_usd" {
  description = "Monthly AWS Budgets alert threshold in USD ($1.00 early-warning guard for a $0 target)."
  type        = string
  default     = "1.00"
}

variable "budget_alert_emails" {
  description = "Optional email addresses subscribed to AWS Budgets alerts without requiring SNS."
  type        = list(string)
  default     = []
}
