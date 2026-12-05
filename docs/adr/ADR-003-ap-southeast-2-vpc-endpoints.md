# ADR-003: Single-Region `ap-southeast-2` Design & PrivateLink VPC Endpoints Without Default NAT Gateways

- **Status:** Accepted  
- **Date:** 2026-12-05

## Context
1. The user's AWS **`Next Big Thing`** project (`319698060219`) runs under AWS's **New AWS Experience**, which restricts all regional resources to the project's selected Region (**`ap-southeast-2`, Sydney**) and forbids multi-Region/cross-Region replication, IAM Identity Center, and GuardDuty unless advanced features are activated.
2. Standard private-subnet Fargate designs rely on NAT Gateways (`~\$32.85–\$43+/month` plus data processing fees).

## Decision
- Standardize all Terraform modules, backend configurations, Step Functions definitions, and CI/CD workflows exclusively in **`ap-southeast-2`** (with Terraform state locked natively in S3 via `use_lockfile = true`, avoiding DynamoDB cost).
- Place ECS Fargate workloads in **private subnets** (`use_private_subnets = true`) with **`enable_nat_gateway = false`**, pairing a **free S3 Gateway VPC Endpoint (`\$0.00/hr`)** with configurable **PrivateLink Interface Endpoints (`ecr.api`, `ecr.dkr`, `logs`, `sqs`)** (`1` AZ in `dev`, `2` AZs in `prod`), while retaining an explicit `dev` smoke-test toggle (`use_private_subnets = false`, `enable_interface_vpc_endpoints = false`) for minimum hourly cost.

## Consequences
- **Positive:** Compliant with AWS New Experience SCPs, eliminates NAT Gateway overhead, and enforces private workload isolation by default.
- **Negative:** Leaving 4 PrivateLink Interface endpoints provisioned in `dev` still accrues ENI hourly charges (`~\$0.013/hr` per ENI in Sydney), so `terraform.tfvars` should disable interface endpoints (or destroy `dev` immediately after tests) when staying strictly inside a `\$20/month` spend cap.
