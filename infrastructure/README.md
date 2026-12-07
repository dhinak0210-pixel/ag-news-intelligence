# AG News MLOps AWS Infrastructure (`ap-southeast-2` Sydney)

Modular Terraform infrastructure-as-code (`Terraform >= 1.10`) for deploying the **AG News Intelligence Platform** onto **AWS ECS Fargate** in **`ap-southeast-2` (Sydney)** — matching the **`Next Big Thing`** AWS project's selected Region — with isolated `dev` and `prod` environments and remote S3 state locking (`use_lockfile = true`).

> **Important Cost Safety Notice:** Nothing in this directory creates AWS resources automatically. Run `terraform plan` first and do **not** run `terraform apply` without reviewing resource costs and spend limits in AWS Settings.

---

## Directory Structure

```text
infrastructure/
├── README.md
├── bootstrap/
│   └── terraform-state/     # S3 remote state bucket + optional DynamoDB lock table
├── modules/
│   ├── network/             # VPC, 2 public + 2 private subnets, IGW, opt-in NAT, S3 Gateway & PrivateLink VPC endpoints
│   ├── security/            # ALB/ECS/Worker SGs, IAM & OIDC roles, opt-in WAFv2, Secrets Manager, single-Region CloudTrail & GuardDuty
│   ├── storage/             # Versioned encrypted S3 model/data bucket + SQS inference queue & 14-day DLQ
│   ├── registry/            # ECR repository (+ optional worker & frontend repos), scan-on-push, immutability & lifecycle rules
│   ├── load-balancer/       # ALB, /api/health target group, optional /api/* vs /* split routing, WAFv2 association & ACM HTTPS
│   ├── compute/             # ECS Fargate cluster, API/split-frontend/SQS-autoscaled worker services, circuit breaker & OTEL env vars
│   ├── monitoring/          # CloudWatch alarms (ALB 5XX, p95 latency, ECS CPU, SQS DLQ) & observability dashboard
│   └── mlops/               # AWS Step Functions retraining state machine (Train -> Evaluate/Drift -> PromotionGate) & weekly EventBridge trigger
└── environments/
    ├── dev/                 # Isolated dev environment (10.10.0.0/16, ap-southeast-2)
    └── prod/                # Isolated prod environment (10.20.0.0/16, ap-southeast-2)
```

---

## Security & Phase 2–7 Feature Flags (`ap-southeast-2`)

- **AWS WAFv2 (`enable_waf`):** `false` in `dev`, `true` in `prod`. Creates a `REGIONAL` Web ACL in `ap-southeast-2` with `AWSManagedRulesCommonRuleSet`, `AWSManagedRulesKnownBadInputsRuleSet`, and IP rate limiting (`2,000` req/5min), associated with the ALB.
- **AWS Secrets Manager (`enable_secrets_manager = false`):** Opt-in secret + `secretsmanager:GetSecretValue` execution-role policy.
- **Single-Region CloudTrail (`enable_cloudtrail = false`):** Strictly `is_multi_region_trail = false` and `include_global_service_events = false` with an encrypted S3 bucket (TLS-only policy + lifecycle) to satisfy the AWS New Experience single-Region constraint.
- **Amazon GuardDuty (`enable_guardduty = false`):** Disabled by default — **unsupported in the New AWS Experience unless advanced AWS features are activated in AWS Settings**.
- **Microservice Split & SQS Worker (`enable_split_frontend_service`, `enable_worker_service`):** Toggles dedicated frontend (`8080`, `/healthz`, ALB `/*` default vs `/api/*` rule) and SQS-backlog-autoscaled worker (`ApproximateNumberOfMessagesVisible`) ECS Fargate services with `BATCH_BACKEND="aws"`, `SQS_DLQ_URL`, and optional `OTEL_*` environment variables.
- **MLOps Step Functions (`enable_mlops_pipeline`):** `false` in `dev`, `true` in `prod` (`$0.00/hr` while idle; optional `enable_scheduled_retraining = false` weekly EventBridge cron).

---

## Networking & Cost Control Options (`ap-southeast-2`)

- **NAT Gateways disabled by default (`enable_nat_gateway = false`):** Avoids baseline NAT Gateway charges (`~$32.85–$43+/month` plus data fees).
- **S3 Gateway VPC Endpoint (`enable_s3_gateway_endpoint = true`):** **`\$0.00/hour`** — routes private-subnet S3 model/data traffic privately with zero hourly fee.
- **Private Workloads + PrivateLink Endpoints (`use_private_subnets = true`, `enable_interface_vpc_endpoints = true`):** Runs Fargate tasks in private subnets (`assign_public_ip = false`) using Interface endpoints (`ecr.api`, `ecr.dkr`, `logs`, `sqs`).
  - `dev` defaults to `vpc_endpoint_subnet_count = 1` (single-AZ ENIs) to cut endpoint costs in half while preserving full private-subnet testing.
  - For short-lived `$20/mo`-budget `dev` smoke tests, you may optionally set `enable_interface_vpc_endpoints = false` and `use_private_subnets = false` (relying strictly on ALB-to-ECS security groups instead of interface ENI hourly charges).
- **Zero-compute pause:** Set `desired_count = 0` in `dev` when idle to stop Fargate compute billing while keeping Terraform wiring intact.

---

## Formatting, Validation & Plan Commands

Using Terraform `1.11` via Docker (no host install needed):

```bash
# 1. Check formatting across all modules and environments
docker run --rm -v "$PWD/infrastructure:/tf" -w /tf hashicorp/terraform:1.11 fmt -check -recursive

# 2. Validate & plan remote-state bootstrap (reads AWS caller identity; creates 0 resources)
docker run --rm -v "$PWD/infrastructure:/tf" -v "$HOME/.aws:/root/.aws:ro" \
  -e AWS_PROFILE=next-big-thing -w /tf/bootstrap/terraform-state \
  hashicorp/terraform:1.11 init -no-color && \
docker run --rm -v "$PWD/infrastructure:/tf" -v "$HOME/.aws:/root/.aws:ro" \
  -e AWS_PROFILE=next-big-thing -w /tf/bootstrap/terraform-state \
  hashicorp/terraform:1.11 plan -no-color

# 3. Validate & plan isolated dev / prod environments (read-only plan; 0 resources created)
for env in dev prod; do
  docker run --rm -v "$PWD/infrastructure:/tf" -v "$HOME/.aws:/root/.aws:ro" \
    -e AWS_PROFILE=next-big-thing -w "/tf/environments/$env" \
    hashicorp/terraform:1.11 validate
done
```

> **Remote S3 Backend Activation:** Once `bootstrap/terraform-state` is approved and applied, copy `environments/<env>/backend.hcl.example` to `backend.hcl`, uncomment `backend "s3"` in `environments/<env>/providers.tf`, and run `terraform init -migrate-state -backend-config=backend.hcl` so `dev` and `prod` store isolated remote state using native S3 lockfiles (`use_lockfile = true`).
