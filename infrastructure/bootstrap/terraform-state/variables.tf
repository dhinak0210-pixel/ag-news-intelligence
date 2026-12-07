# -----------------------------------------------------------------------------
# Bootstrap Input Variables
# -----------------------------------------------------------------------------

variable "project_name" {
  description = "Project identifier prefix for shared Terraform state resources."
  type        = string
  default     = "ag-news-mlops"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,24}$", var.project_name))
    error_message = "project_name must be 3-24 lowercase alphanumeric characters or hyphens."
  }
}

variable "aws_region" {
  description = "Selected AWS Region for the Next Big Thing project."
  type        = string
  default     = "ap-southeast-2"
}

variable "create_dynamodb_lock_table" {
  description = "Set true only if legacy Terraform (<1.10) DynamoDB locking is required; Terraform >=1.10 uses native S3 lockfiles at $0 cost."
  type        = bool
  default     = false
}

variable "force_destroy" {
  description = "Allow destroying non-empty Terraform state bucket during teardown exercises (keep false in real production)."
  type        = bool
  default     = false
}
