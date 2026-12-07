# -----------------------------------------------------------------------------
# Storage Module Variables
# -----------------------------------------------------------------------------

variable "name_prefix" {
  description = "Resource naming prefix."
  type        = string
}

variable "account_id" {
  description = "AWS project/account ID for globally unique S3 bucket naming."
  type        = string
}

variable "batch_results_retention_days" {
  description = "Days before async batch prediction results under batch-results/ expire."
  type        = number
  default     = 30
}
