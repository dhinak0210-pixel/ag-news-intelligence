# AWS Zero-Cost Deployment Guide (Ubuntu Linux)

This guide explains in plain language how **AG News Intelligence Platform** was deployed to AWS on a **$0 / ₹0 extra-spend setup**, and gives you the exact Ubuntu commands to update, monitor, or redeploy it safely.

---

## 1. Live Production Endpoints & Deployed AWS Project

- **Live Web UI + API (HTTPS):** `https://plwqa44szdeugppkjy62abk75q0jihsp.lambda-url.ap-southeast-2.on.aws`
- **Live Health Check (`GET`):** `https://plwqa44szdeugppkjy62abk75q0jihsp.lambda-url.ap-southeast-2.on.aws/api/health`
- **AWS Project (Account ID):** `319698060219` (`Next Big Thing`)
- **AWS Region:** `ap-southeast-2` (Sydney) — enforced by your AWS Organization Service Control Policy (`p-1gyd30e0` denies `ap-south-1`).

### Why Lambda Function URL Serves Both the Website & API
1. Normally, an S3 + CloudFront architecture places CloudFront in front of an S3 bucket (frontend) and Lambda Function URL (`/api/*`).
2. When Terraform tried to create the CloudFront distribution on project `319698060219`, AWS returned:
   > `AccessDenied: Your account must be verified before you can add new CloudFront resources.`
3. So we configured `enable_cloudfront = false` as the default in [`infrastructure/serverless/variables.tf`](infrastructure/serverless/variables.tf):
   - Your compiled React UI (`frontend/dist`, ~`356 KB`) is bundled inside the Python 3.12 Lambda ZIP package (`188.9 MB` unzipped < `262.1 MB` AWS Lambda limit).
   - AWS Lambda Function URL provides **free managed HTTPS TLS** and routes `/` + `/assets/*` to your React SPA and `/api/*` to FastAPI + your trained TF-IDF / Logistic Regression model (`91.33%` accuracy).
   - **Amazon S3** (`ag-news-classifier-prod-data-319698060219`) stores your ZIP deploy package and persists `/api/batch` jobs & results cleanly across Lambda restarts (auto-expired after 7 days).
4. Once AWS Support verifies your project for CloudFront, you can flip `enable_cloudfront = true` in `terraform.tfvars` and run the same deploy script without destroying existing resources.

---

## 2. Prerequisites on Ubuntu

Make sure the following tools are installed:
- AWS CLI v2 (`aws-cli/2.43.3` or newer)
- Docker (`docker` daemon running — used for `hashicorp/terraform:1.11` & Checkov scans)
- Node.js `v22+` + `npm`
- Python + `uv` (`~/.local/bin/uv`)
- `zip` and `openssl` (`sudo apt-get update && sudo apt-get install -y zip openssl`)

---

## 3. Step-by-Step Deployment Commands (Ubuntu)

### Step 1: Sign in to AWS without hardcoded keys
Never store access keys or secrets in code or GitHub. Always use AWS CLI session sign-in:

```bash
aws login --region ap-southeast-2 --profile next-big-thing
aws sts get-caller-identity --profile next-big-thing
```

Confirm `"Account": "319698060219"` appears cleanly.

### Step 2: Run Local Verification Tests Before Deploying

```bash
# 1. Backend & worker tests (60 tests)
backend/.venv/bin/pytest -v backend/tests worker/tests

# 2. ML pipeline tests (13 tests)
PYTHONPATH=. ml/.venv/bin/pytest -v ml/tests

# 3. Frontend lint & build
npm --prefix frontend run lint && npm --prefix frontend run build
```

### Step 3: Build & Verify the Lambda ZIP Package (`< 250 MB` limit)

```bash
./scripts/aws/build_lambda_zip.sh build/ag-news-lambda.zip
```

What this script does:
1. Installs runtime-only Python 3.12 (`x86_64` `manylinux`) wheels from `backend/requirements-lambda.txt` (excluding `boto3`/`botocore` because Lambda provides them, plus excluding test/training packages like `pandas`/`pytest`).
2. Strips `__pycache__`, package test folders, and `.dist-info` metadata.
3. Bundles `backend/app/`, `backend/models/` (`model.joblib`, `vectorizer.joblib`, `metrics.json`), and `frontend/dist/`.
4. Verifies unzipped size is safely below `250 MB` (`~188.9 MB`), producing `build/ag-news-lambda.zip` (`~58.0 MB`).

### Step 4: Security & Terraform Plan Checks

```bash
# Check formatting and syntax
docker run --rm -v "$(pwd):$(pwd)" -w "$(pwd)/infrastructure/serverless" \
  -e CHECKPOINT_DISABLE=1 hashicorp/terraform:1.11 fmt -check

docker run --rm -v "$(pwd):$(pwd)" -w "$(pwd)/infrastructure/serverless" \
  -e CHECKPOINT_DISABLE=1 hashicorp/terraform:1.11 validate

# Check security rules (Checkov: 93 passed, 0 failed)
docker run --rm -v "$(pwd)/infrastructure/serverless:/tf:ro" \
  bridgecrew/checkov:3 -d /tf --framework terraform --quiet --compact --skip-download
```

### Step 5: Deploy or Update with One Script

```bash
AWS_PROFILE=next-big-thing \
AWS_REGION=ap-southeast-2 \
TF_AUTO_APPROVE=true \
SKIP_NPM_INSTALL=true \
./scripts/aws/deploy_serverless.sh
```

What `deploy_serverless.sh` executes:
1. Verifies AWS login credentials for `next-big-thing`.
2. Compiles `frontend/dist` (`npm run build`).
3. Packages `build/ag-news-lambda.zip`.
4. Uploads the ZIP to `s3://ag-news-classifier-prod-data-319698060219/deploy/ag-news-lambda.zip` **only when its SHA-256 hash changes** (so re-running config updates takes ~10 seconds).
5. Runs `terraform apply` for [`infrastructure/serverless`](infrastructure/serverless).
6. Ensures the required `lambda:InvokeFunction` (`lambda:InvokedViaFunctionUrl=true`) permission is attached alongside `lambda:InvokeFunctionUrl`.
7. Locks `ALLOWED_ORIGINS` strictly to your live HTTPS origin.

---

## 4. Recommended Post-Deployment Console Actions (2 Minutes)

Because your project SCP (`p-1gyd30e0`) blocks `sns:ListTopics` and CLI credit-expiration reads:
1. Open **[AWS Settings → Billing](https://settings.aws.com/)** (`View all projects → Billing`).
2. Confirm your credit expiry date (~`2027-06-05`, 6 months after project creation `2026-12-05`) and set a **monthly Spend Limit** (for example `$1` or `$5`) so AWS pauses non-free spend automatically.
3. Open **AWS Budgets** (`ag-news-classifier-prod-monthly-zero-spend-guard`, `$1.00/month`) in `us-east-1` (or set `TF_VAR_budget_alert_emails='["your@email.com"]'`) to attach your email alert directly without SNS.
4. *(Optional, to enable CloudFront later)*: Open [AWS Support Center](https://console.aws.amazon.com/support/home#/) to complete account verification for CloudFront, then set `enable_cloudfront = true` in `infrastructure/serverless/terraform.tfvars` and re-run `./scripts/aws/deploy_serverless.sh`.

---

## 5. Useful Monitoring Commands (Ubuntu)

```bash
# Watch live structured JSON API logs and cold-start metrics
aws logs tail /aws/lambda/ag-news-classifier-prod-api --follow \
  --region ap-southeast-2 --profile next-big-thing

# Check deployed alarms (all should show OK)
aws cloudwatch describe-alarms --alarm-name-prefix ag-news-classifier \
  --region ap-southeast-2 --profile next-big-thing \
  --query 'MetricAlarms[].{Name:AlarmName,State:StateValue,Threshold:Threshold}'

# Check current month AWS spend & remaining credits
aws ce get-cost-and-usage \
  --time-period Start=$(date +%Y-%m-01),End=$(date -d tomorrow +%Y-%m-%d) \
  --granularity MONTHLY --metrics UnblendedCost NetUnblendedCost \
  --region us-east-1 --profile next-big-thing

aws freetier get-account-plan-state --region us-east-1 --profile next-big-thing
```
