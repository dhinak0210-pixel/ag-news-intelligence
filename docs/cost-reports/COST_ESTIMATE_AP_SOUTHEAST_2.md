# AWS Cost Estimation & Budget Control Report (`ap-southeast-2` Sydney)

**Target AWS Project:** `Next Big Thing` (`319698060219`) · **Plan State (`2026-12-05`):** `PAID` / `ACTIVE`, `\$120.00 USD` remaining credits  
**Project Budget Guardrail:** Target `\$20/month` spend limit during development & short-lived experiments.

---

## 1. Cost Breakdown by Component & Configuration Mode

> **Important:** Pricing below reflects standard AWS `ap-southeast-2` (Sydney) on-demand estimates (`~730 hrs/month`) for capacity planning before running `terraform apply`. Actual billed amounts must always be reviewed in **AWS Billing and Cost Management** / **AWS Settings → Billing** after deployment. Zero AWS resources are currently provisioned (`\$0.00` spent).

| AWS Resource | Always-On `dev` (Private Subnets + 1-AZ VPC Endpoints) | Minimal Smoke-Test `dev` (`use_private_subnets=false`, `enable_interface_vpc_endpoints=false`) | Always-On `prod` (HA 2-AZ Endpoints + WAF) |
| :--- | :---: | :---: | :---: |
| **Application Load Balancer** (`~730h` fixed + minimal LCUs) | `~\$18–\$21/mo` | `~\$18–\$21/mo` | `~\$18–\$22/mo` |
| **ECS Fargate API Task** (`dev`: 0.25 vCPU/512 MiB, `prod`: 0.5 vCPU/1 GiB) | `~\$11/mo` (`\$0` if `desired_count=0`) | `~\$11/mo` (`\$0` if `desired_count=0`) | `~\$22/mo` |
| **PrivateLink Interface Endpoints** (`ecr.api`, `ecr.dkr`, `logs`, `sqs` × `~\$0.013/hr/ENI`) | `~\$38/mo` (4 ENIs in 1 AZ) | **`\$0.00/mo`** (disabled) | `~\$76/mo` (8 ENIs across 2 AZs) |
| **S3 Gateway VPC Endpoint** | **`\$0.00/mo`** (free) | **`\$0.00/mo`** (free) | **`\$0.00/mo`** (free) |
| **NAT Gateway** (`enable_nat_gateway = false`) | **`\$0.00/mo`** *(avoids `~\$43+/mo`)* | **`\$0.00/mo`** | **`\$0.00/mo`** |
| **Step Functions / Retrain Task** (idle) | `\$0.00/mo` | `\$0.00/mo` | `\$0.00/mo` |
| **S3 (`tfstate` + models) + ECR + SQS (<1M req) + CW Logs** | `< \$1.50/mo` | `< \$1.50/mo` | `~\$2–\$4/mo` |
| **AWS WAFv2** (`enable_waf`: `false` dev / `true` prod) | `\$0.00/mo` | `\$0.00/mo` | `~\$8–\$10/mo` + request fees |
| **Estimated 24×7 Monthly Total** | **`~\$68–\$72/mo`** | **`~\$30–\$33/mo`** | **`~\$126–\$134/mo`** |
| **Short-Lived 4-Hour Test & `terraform destroy`** | **`< \$0.45`** | **`< \$0.20`** | N/A |

---

## 2. Staying Within the `\$20/Month` Budget & Preserving `\$120` Credits

1. **Keep Local Docker as Default Dev Environment (`\$0.00/mo`):** Run full-stack UI, batch worker, MLflow training, and `k6` load testing via `docker-compose.microservices.yml`.
2. **Use `minimal smoke-test` variables for `dev` demos:** Set `use_private_subnets = false` and `enable_interface_vpc_endpoints = false` in `dev/terraform.tfvars` during short tests to avoid `~\$38/mo` Interface VPC Endpoint ENI fees while keeping strict ALB→ECS security group isolation.
3. **Run `terraform destroy` immediately after verification:** Leaving an ALB + 4 interface endpoints running 24×7 would exceed a `\$20/month` spend limit within ~9 days, whereas running a 4-hour live validation and calling `terraform destroy` keeps actual cloud cost under **`\$0.50`**.
4. **Never leave NAT Gateways, GuardDuty, or EKS clusters active** during learning phases.
