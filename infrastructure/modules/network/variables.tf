# -----------------------------------------------------------------------------
# Network Module Variables
# -----------------------------------------------------------------------------

variable "name_prefix" {
  description = "Resource naming prefix (e.g., ag-news-mlops-dev)."
  type        = string
}

variable "aws_region" {
  description = "AWS Region for VPC endpoints."
  type        = string
}

variable "availability_zones" {
  description = "Explicit Availability Zones pinned in the selected Region."
  type        = list(string)
  default     = ["ap-southeast-2a", "ap-southeast-2b"]
}

variable "vpc_cidr" {
  description = "IPv4 CIDR block for the VPC."
  type        = string

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0))
    error_message = "vpc_cidr must be a valid IPv4 CIDR block."
  }
}

variable "enable_nat_gateway" {
  description = "Provision a NAT Gateway in public subnet 1 (disabled by default to minimize hourly charges)."
  type        = bool
  default     = false
}

variable "enable_s3_gateway_endpoint" {
  description = "Attach a free S3 Gateway VPC endpoint to the private route table."
  type        = bool
  default     = true
}

variable "enable_interface_vpc_endpoints" {
  description = "Provision PrivateLink interface endpoints (ecr.api, ecr.dkr, logs, sqs) for NAT-free private subnets."
  type        = bool
  default     = true
}

variable "interface_endpoint_services" {
  description = "AWS service suffixes for PrivateLink interface VPC endpoints."
  type        = list(string)
  default     = ["ecr.api", "ecr.dkr", "logs", "sqs"]
}

variable "vpc_endpoint_subnet_count" {
  description = "Number of private AZ subnets (1 or 2) to attach to interface VPC endpoints."
  type        = number
  default     = 2

  validation {
    condition     = var.vpc_endpoint_subnet_count >= 1 && var.vpc_endpoint_subnet_count <= 2
    error_message = "vpc_endpoint_subnet_count must be 1 or 2."
  }
}
