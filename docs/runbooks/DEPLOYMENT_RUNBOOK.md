# Production AWS MLOps Deployment Runbook (`ap-southeast-2`)

## 1. Local Development & Pre-Flight Verification (`$0` AWS Spend)

```bash
# 1. Verify tests across backend, ML lifecycle, and worker
backend/.venv/bin/pytest -v backend/tests worker/tests
PYTHONPATH=. ml/.venv/bin/pytest -v ml/tests

# 2. Verify frontend lint & build
npm --prefix frontend run lint && npm --prefix frontend run build

# 3. Verify Terraform formatting, validation, and Checkov security scan
./scripts/security/scan_local.sh

# 4. Run full 3-container local stack (API :8000, Worker, Nginx Frontend :3000)
docker compose -f docker-compose.microservices.yml up -d --build --wait
./scripts/reliability/test_failure_recovery.sh
```

---

## 2. Authenticate Temporarily to `Next Big Thing` (`ap-southeast-2`)

```bash
aws login --region ap-southeast-2 --profile next-big-thing
aws sts get-caller-identity --profile next-big-thing
aws freetier get-account-plan-state --profile next-big-thing --region us-east-1
```

Confirm project spend limit & billing alerts in [AWS Settings → Billing](https://settings.aws.com/).

---

## 3. Bootstrap Remote State & Deploy `dev` Stack (Approval Required)

> **STOP:** Do not run `terraform apply` unless you explicitly intend to create AWS resources and accept estimated hourly charges (see [`COST_ESTIMATE_AP_SOUTHEAST_2.md`](../cost-reports/COST_ESTIMATE_AP_SOUTHEAST_2.md)).

```bash
# Export short-lived session env vars into memory only for Docker Terraform runs
eval "$(aws configure export-credentials --profile next-big-thing --format env)"

# Step A: Bootstrap S3 Remote State Bucket
cd infrastructure/bootstrap/terraform-state
cp terraform.tfvars.example terraform.tfvars
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
  -e AWS_DEFAULT_REGION=ap-southeast-2 \
  -v "$PWD/../..:/tf" -w /tf/bootstrap/terraform-state \
  hashicorp/terraform:1.11 init && \
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
  -e AWS_DEFAULT_REGION=ap-southeast-2 \
  -v "$PWD/../..:/tf" -w /tf/bootstrap/terraform-state \
  hashicorp/terraform:1.11 apply -out=bootstrap.tfplan

# Step B: Configure Remote S3 Lockfile Backend for dev
cd ../../environments/dev
cp backend.hcl.example backend.hcl
cp terraform.tfvars.example terraform.tfvars
# Edit backend.hcl with exact bucket `ag-news-mlops-tfstate-319698060219`
# Uncomment `backend "s3"` in providers.tf, then run:
#   terraform init -migrate-state -backend-config=backend.hcl
#   terraform plan -out=dev.tfplan
#   terraform apply dev.tfplan
```

---

## 4. Configure GitHub Actions OIDC Deployment

1. Create GitHub Environments **`dev`** and **`prod`** (add **Required reviewers** + `main` branch rule on **`prod`**).
2. Add the Terraform outputs (`github_deploy_role_arn`, `ecr_repository_url`, `ecs_cluster_name`, `ecs_service_name`, `ecs_task_definition_family`, `s3_model_bucket_name`) as GitHub Environment **Variables** (`AWS_DEPLOY_ROLE_ARN`, etc.).
3. Trigger **Actions → Deploy to AWS ECS → Run workflow** (`environment: dev`) — `deploy-aws.yml` builds `linux/amd64`, scans via Trivy, pushes to ECR, syncs `backend/models/` to S3, updates ECS with circuit breaker rollback enabled, and runs live `/api/health` + `/api/predict` smoke tests.

---

## 5. Teardown / Clean-Up Procedure (Return Ongoing Spend to `$0/month`)

```bash
# Option A: Pause Fargate task compute while keeping ALB/VPC wired
terraform apply -var="desired_count=0"

# Option B: Full teardown of dev/prod environment when experiments end
terraform destroy
```
