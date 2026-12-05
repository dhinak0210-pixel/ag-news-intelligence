# -----------------------------------------------------------------------------
# Load Balancer Module Variables
# -----------------------------------------------------------------------------

variable "name_prefix" {
  description = "Resource naming prefix."
  type        = string
}

variable "vpc_id" {
  description = "VPC ID for the target group."
  type        = string
}

variable "public_subnet_ids" {
  description = "Public subnet IDs where the ALB is placed."
  type        = list(string)
}

variable "alb_security_group_id" {
  description = "Security group ID attached to the ALB."
  type        = string
}

variable "container_port" {
  description = "Target container port exposed by FastAPI."
  type        = number
  default     = 8000
}

variable "health_check_path" {
  description = "HTTP health check path for ALB target validation."
  type        = string
  default     = "/api/health"
}

variable "acm_certificate_arn" {
  description = "Optional ACM certificate ARN to enable HTTPS (443) and HTTP->HTTPS redirection."
  type        = string
  default     = ""
}

variable "enable_deletion_protection" {
  description = "Protect ALB from accidental deletion (false in dev for clean teardown, true in prod)."
  type        = bool
  default     = false
}

variable "enable_waf" {
  description = "Optional plan-time flag indicating whether a WAFv2 Web ACL should be associated with the ALB."
  type        = bool
  default     = null
}

variable "waf_web_acl_arn" {
  description = "Regional AWS WAFv2 Web ACL ARN to associate with the ALB when non-empty."
  type        = string
  default     = ""
}

variable "enable_split_frontend_service" {
  description = "Enable microservice path routing: /api/* -> API target group (8000), /* -> frontend target group (8080)."
  type        = bool
  default     = false
}

variable "frontend_port" {
  description = "Target container port exposed by the split frontend Nginx service."
  type        = number
  default     = 8080
}

variable "frontend_health_check_path" {
  description = "HTTP health check path for the split frontend target group."
  type        = string
  default     = "/healthz"
}
