# -----------------------------------------------------------------------------
# Registry Module Variables
# -----------------------------------------------------------------------------

variable "name_prefix" {
  description = "Resource naming prefix."
  type        = string
}

variable "image_tag_mutability" {
  description = "ECR tag mutability setting (IMMUTABLE recommended for production)."
  type        = string
  default     = "IMMUTABLE"

  validation {
    condition     = contains(["MUTABLE", "IMMUTABLE"], var.image_tag_mutability)
    error_message = "image_tag_mutability must be MUTABLE or IMMUTABLE."
  }
}

variable "ecr_max_image_count" {
  description = "Maximum number of container images retained per repository."
  type        = number
  default     = 10
}

variable "create_worker_repository" {
  description = "Provision a separate ECR repository for the async batch worker container."
  type        = bool
  default     = false
}

variable "create_frontend_repository" {
  description = "Provision a separate ECR repository for the split Nginx/React frontend container."
  type        = bool
  default     = false
}
