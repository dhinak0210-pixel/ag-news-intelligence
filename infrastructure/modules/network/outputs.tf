# -----------------------------------------------------------------------------
# Network Module Outputs
# -----------------------------------------------------------------------------

output "vpc_id" {
  description = "ID of the VPC."
  value       = aws_vpc.main.id
}

output "vpc_cidr" {
  description = "CIDR block of the VPC."
  value       = aws_vpc.main.cidr_block
}

output "public_subnet_ids" {
  description = "IDs of the two public subnets across distinct Availability Zones."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "IDs of the two private subnets across distinct Availability Zones."
  value       = aws_subnet.private[*].id
}

output "availability_zones" {
  description = "Availability Zones used for the VPC subnets."
  value       = aws_subnet.public[*].availability_zone
}

output "s3_gateway_endpoint_id" {
  description = "ID of the S3 Gateway VPC endpoint (null if disabled)."
  value       = try(aws_vpc_endpoint.s3[0].id, null)
}

output "interface_endpoint_ids" {
  description = "Map of PrivateLink interface endpoint IDs keyed by service suffix."
  value       = { for k, v in aws_vpc_endpoint.interface : k => v.id }
}
