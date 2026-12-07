# AWS MLOps Deployment Guide (Plain-English Walkthrough)

Welcome! This guide explains how the **AG News Intelligence Platform** runs in production, why our **Render Free Tier** deployment stays at **`₹0/month`**, how the optional **AWS ECS Fargate** architecture in Sydney (`ap-southeast-2`) works, and how to connect **GitHub Actions** to AWS using **zero permanent access keys**.

> **Important Cost Safety Notice:** Nothing in this repository creates AWS resources or spends money automatically. All AWS infrastructure lives as code under `infrastructure/`, and AWS billing only begins if you sign in and explicitly run `terraform apply`.

---

## 1. What We Built & Cost Safety First

### What the App Actually Is (512 MB Lean Container)

The entire AG News classifier runs inside **one small Docker container** (`Dockerfile`):

- **ML Model (`backend/models/`):** A lightweight `float32` TF-IDF (`15,000` unigrams + bigrams) + Logistic Regression classifier trained on `120,000` AG News headlines (`91.33%` accuracy on `7,600` test headlines across **World**, **Sports**, **Business**, and **Sci/Tech**).
- **Tiny Model Footprint:** `vectorizer.joblib` (`171,991` bytes) + `model.joblib` (`224,421` bytes) = **`0.38 MB`** total (`metrics.json` is `936` bytes).
- **Single-Process Server (`backend/app/main.py`):** FastAPI serves both the API (`/api/health` and rate-limited `/api/predict`) and the compiled React + Vite + Tailwind frontend (`frontend/dist`) on port `8000`.
- **Small Runtime Weight:** The multi-stage `Dockerfile` (`node:22-slim` → `python:3.11-slim`) strips test/build-only Python packages (like `pandas` and `pytest`) and runs as a non-root user (`appuser`). The container uses **`~113.4 MiB` of live RAM** and `~361.3 MB` unpacked image size—so it fits comfortably inside a **`512 MiB`** container limit.

### Render Free Tier (`₹0/month`) vs. AWS ECS Fargate (`ap-southeast-2`)

| Hosting Option | Monthly Cost | Trade-offs & When to Use It |
| :--- | :--- | :--- |
| **Render Free Tier** (`render.yaml`, `plan: free`) | **`₹0/month`** | Live at `https://ag-news-intelligence.onrender.com`. Sleeps after 15 minutes of inactivity (~45–60s cold start on first request). Best for demos, portfolios, and always-free hosting. |
| **AWS ECS Fargate — `dev`** (`ap-southeast-2`, 1 task 24/7) | **ALB + Fargate (+ optional PrivateLink ENIs)** | Dedicated ALB, private-subnet Fargate (`0.25 vCPU / 512 MiB`), ECR registry, S3 versioned model bucket, SQS queue + DLQ, S3 Gateway endpoint (`$0`), and CloudWatch alarms/dashboard. Toggle `use_private_subnets = false` / `enable_interface_vpc_endpoints = false` for short tests or `desired_count = 0` when paused. |
| **AWS ECS Fargate — `prod`** (`ap-southeast-2`, 1 task 24/7) | **Higher HA profile** | Larger `0.5 vCPU / 1024 MiB` task, multi-AZ PrivateLink endpoints, 30-day CloudWatch log retention, ECS Container Insights enabled, autoscaling, and manual approval gate in GitHub Environments. |

### How to Keep AWS Costs Near `$0` When Experimenting

1. **Pause the container between tests (`desired_count = 0`):**
   Setting `desired_count = 0` stops the ECS Fargate task immediately, cutting Fargate compute to **`$0.00/mo`** (note: the ALB itself still charges `~$17–$19/mo` while provisioned).
2. **Destroy the stack right after your experiment (`terraform destroy`):**
   Running `terraform destroy` deletes the ALB, ECS service, VPC, queues, and alarms cleanly so ongoing AWS charges drop back to **`$0/month`**.
3. **Never leave `dev` or `prod` running unattended** unless you intentionally want a 24/7 cloud deployment.

---

## 2. AWS CLI v2 & Temporary Credentials (No Permanent Keys)

AWS CLI v2 (`aws-cli/2.43.3`) is installed at `~/.local/bin/aws`. Verify it in your terminal:

```bash
# If `aws` is not found in a new shell, add ~/.local/bin to PATH:
export PATH="$HOME/.local/bin:$PATH"
aws --version
```

Instead of creating long-lived IAM user keys (`AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`), use **short-lived temporary credentials** via `aws login` in **`ap-southeast-2` (Sydney)** (the selected Region for the `Next Big Thing` AWS project):

| Method | Best For | Setup Effort | How Credentials Work |
| :--- | :--- | :--- | :--- |
| **`aws login`** | Solo developers & personal AWS accounts | **Fastest** (1 command, no SSO setup) | Opens AWS Console in your browser and caches auto-refreshing temporary tokens. *(If using an IAM user instead of root, attach the `SignInLocalDevelopmentAccess` policy.)* |
| **IAM Identity Center (`aws configure sso` + `aws sso login`)** | Teams, multiple AWS accounts, or organizations | Medium (one-time SSO URL + role setup) | Authenticates via your organization's SSO portal and issues short-lived role credentials per session. |

### Option A: Quick Browser Sign-In (`aws login`)

> **Prerequisite for IAM Users:** Root accounts work immediately, while IAM users need the AWS-managed **`SignInLocalDevelopmentAccess`** policy (or equivalent `signin:*` permissions) attached in IAM before calling `aws login`.

```bash
# 1. Sign in via your browser (targets Sydney ap-southeast-2)
aws login --region ap-southeast-2 --profile next-big-thing

# (Use --remote if you are on SSH without a local browser)
# aws login --region ap-southeast-2 --profile next-big-thing --remote

# 2. Confirm your temporary AWS identity
aws sts get-caller-identity --profile next-big-thing
```

### Option B: IAM Identity Center (`aws configure sso` + `aws sso login`)

```bash
# 1. One-time interactive profile setup:
#    - Enter your AWS IAM Identity Center start URL
#    - SSO region: ap-southeast-2 (selected Region for Next Big Thing)
#    - CLI default region: ap-southeast-2
#    - Profile name: ag-news-dev
aws configure sso --profile ag-news-dev

# 2. Refresh temporary credentials whenever a session expires:
aws sso login --profile ag-news-dev
export AWS_PROFILE=ag-news-dev

# 3. Verify active session
aws sts get-caller-identity
```

### Why We Never Create Permanent `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` Secrets

- **Static keys don't expire automatically:** If an `AKIA...` access key ever leaks into git history, terminal logs, or a shared laptop, attackers can spin up expensive GPU instances within minutes.
- **Local sessions expire cleanly:** `aws login` and `aws sso login` issue temporary session credentials that rotate and expire automatically.
- **GitHub Actions uses OIDC instead of secrets:** When GitHub Actions deploys to AWS, it requests a short-lived signed OIDC token for that exact job and swaps it with AWS STS for a temporary role session—meaning **zero AWS secrets are stored in GitHub**.

---

## 3. Understanding the AWS Architecture (`ap-southeast-2` Sydney)

Here is how requests, containers, model artifacts, monitoring, and CI/CD deployments fit together in `ap-southeast-2`:

```mermaid
flowchart LR
    U["User / Browser"] -->|"HTTP :80"| ALB["Application Load Balancer (/api/health)"]
    ALB -->|"Port 8000 (ALB SG only)"| ECS["ECS Fargate Task (app: 256 CPU / 512 MiB in Public Subnets, No NAT GW)"]

    ECR["Amazon ECR (Docker Images)"] -->|"Pull image"| ECS
    S3["Amazon S3 (Versioned Model Bucket)"] -->|"Read artifacts"| ECS
    ECS <-->|"Async inference jobs"| SQS["SQS Inference Queue"]
    SQS -->|"After 3 failed attempts"| DLQ["SQS Dead-Letter Queue (14d)"]
    ECS -->|"Container logs & AGNews/MLOps metrics"| CW["CloudWatch (Logs, 3 Alarms & Dashboard)"]

    GH["GitHub Actions (.github/workflows/deploy-aws.yml)"] -->|"1. Short-lived OIDC JWT (no keys)"| IAM["IAM Deploy Role (AWS_DEPLOY_ROLE_ARN)"]
    IAM -->|"2. Push tagged image"| ECR
    IAM -->|"3. Sync backend/models/"| S3
    IAM -->|"4. Register & rollout task def"| ECS
```

### Plain-English Guide to Each AWS Service

1. **VPC, Public/Private Subnets & VPC Endpoints (Avoiding NAT Gateway Fees):**
   - Terraform creates an isolated VPC (`10.10.0.0/16` for `dev`, `10.20.0.0/16` for `prod`) across 2 Availability Zones in `ap-southeast-2`, with public subnets for the ALB and private subnets for ECS workloads (`enable_nat_gateway = false`).
   - Instead of a costly NAT Gateway (`~$32.85–$43+/mo`), private subnets route S3 calls through a **free S3 Gateway VPC endpoint (`$0.00/hr`)** and ECR/CloudWatch/SQS traffic through configurable PrivateLink interface endpoints (or optionally toggle `use_private_subnets = false` / `enable_interface_vpc_endpoints = false` for minimal-cost `dev` tests).
2. **Application Load Balancer (ALB) & `/api/health`:**
   - Gives your app a stable public URL (`http://<alb_dns_name>`), drops malformed HTTP headers, and checks `GET /api/health` every 30 seconds before sending user traffic to a container.
3. **ECS Fargate:**
   - Runs your Docker container without EC2 servers to patch or maintain. In `dev`, it uses `0.25 vCPU` + `512 MiB` RAM (our FastAPI container uses `~113 MiB` RSS).
4. **Amazon ECR (Elastic Container Registry):**
   - Stores encrypted (`AES256`) Docker images, automatically scans images on push (`scan_on_push = true`), expires untagged layers after 7 days, and keeps only the latest 10 images so storage stays under `~$0.30/mo`.
5. **Amazon S3 (Model Artifacts Bucket):**
   - Private, encrypted (`AES256`), versioned bucket (`<name_prefix>-models-<account_id>`) with all public access blocked. CI/CD syncs `backend/models/` to `s3://<bucket>/releases/<git-sha>/` for traceable model releases (`<$0.05/mo`).
6. **Amazon SQS + Dead-Letter Queue (DLQ):**
   - Provides a decoupling queue (`-inference-queue`, 10s long-polling) for future async batch headline jobs, plus a Dead-Letter Queue (`-inference-dlq`, 14-day retention) that catches any message failing 3 times (`maxReceiveCount = 3`) so errors are never silently dropped (`$0.00/mo` within 1M free requests).
7. **CloudWatch (Logs, Alarms & Dashboard):**
   - **Logs:** Streams container stdout/stderr to `/ecs/<name_prefix>` (7-day retention in `dev`, 30-day in `prod`).
   - **3 Alarms:** Triggers on ALB target `5XX > 5`, ECS average `CPU > 80%`, or any message landing in the SQS DLQ (`> 0`).
   - **Dashboard (`<name_prefix>-observability`):** 4-panel chart tracking ECS CPU/Memory, ALB Request Count & 5XX errors, ALB Average/p95 Latency, and SQS Queue + DLQ depth.
8. **IAM & GitHub OIDC:**
   - **ECS Execution Role:** Lets the ECS agent pull images from ECR and write logs to CloudWatch.
   - **ECS Runtime Task Role:** Gives the FastAPI container least-privilege access only to S3 model reads, SQS queue operations, and `cloudwatch:PutMetricData` scoped to the `AGNews/MLOps` namespace.
   - **GitHub OIDC Deploy Role:** Lets GitHub Actions authenticate without static passwords/keys, scoped strictly to your repository (`owner/repo`), ECR repo, S3 model bucket, and ECS task/service updates.

---

## 4. How Reusable Terraform Modules & `dev` / `prod` Work

Instead of duplicating AWS code for every environment, `infrastructure/` separates **remote state bootstrap (`bootstrap/`)**, **reusable building blocks (`modules/`)**, and **isolated environments (`environments/`)**:

```text
infrastructure/
├── bootstrap/terraform-state/  # S3 state bucket + native S3 lockfile (optional DynamoDB table)
├── modules/
│   ├── network/                # VPC, public & private subnets, opt-in NAT, S3 Gateway & PrivateLink endpoints
│   ├── security/               # ALB/ECS/Worker SGs, ECS execution & task roles, GitHub OIDC provider & deploy role
│   ├── storage/                # S3 model/data bucket + SQS inference queue & DLQ
│   ├── registry/               # ECR repository (+ optional worker repo) & lifecycle policy
│   ├── load-balancer/          # ALB, /api/health target group, HTTP + optional ACM HTTPS listener
│   ├── compute/                # ECS cluster, API task/service, circuit breaker, autoscaling & worker scaffold
│   └── monitoring/             # CloudWatch log alarms (ALB 5XX, p95 latency, ECS CPU, SQS DLQ) & dashboard
└── environments/
    ├── dev/                    # Isolated dev stack (10.10.0.0/16, ap-southeast-2, create_oidc_provider=true)
    └── prod/                   # Production stack (10.20.0.0/16, ap-southeast-2, create_oidc_provider=false)
```

> **Important AWS Project Rule (`create_oidc_provider`):** AWS allows only **one** IAM OIDC provider for `https://token.actions.githubusercontent.com` per project. That is why `environments/dev/terraform.tfvars.example` sets `create_oidc_provider = true` and `environments/prod/terraform.tfvars.example` sets `create_oidc_provider = false` (reusing the provider ARN created by `dev` when both share one AWS project). In addition, `environments/prod` restricts OIDC role assumption to the `main` branch and the `prod` GitHub environment. (For module-by-module HCL details and `hashicorp/terraform:1.11` validation commands, see [`infrastructure/README.md`](../infrastructure/README.md).)

### Safe Terraform Workflow (`init` → `plan` → Review → `apply` → `destroy`)

> **State & Variable Safety:** Never commit `terraform.tfvars`, `backend.hcl`, `*.tfstate`, or `*.tfplan` to git (they are already ignored in `.gitignore`).

```bash
# 1. Enter the environment directory and create your local tfvars file
cd infrastructure/environments/dev
cp terraform.tfvars.example terraform.tfvars
# Edit github_repository in terraform.tfvars if you forked this repo

# 2. Download provider plugins and initialize modules (creates nothing in AWS)
terraform init

# 3. Preview every resource Terraform would create (still $0 cost)
terraform plan -out=dev.tfplan

# 4. ONLY after inspecting the plan and confirming monthly cost impact:
terraform apply dev.tfplan
```

**Saving money or cleaning up afterward:**

```bash
# Option 1: Pause Fargate task compute (stops ~$9.47/mo task cost; ALB still bills)
terraform apply -var="desired_count=0"

# Option 2: Destroy all dev AWS resources so monthly cost returns to $0/month
terraform destroy
```

---

## 5. Connecting GitHub Actions with AWS OIDC

The deployment workflow lives in [`.github/workflows/deploy-aws.yml`](../.github/workflows/deploy-aws.yml).

### How the Workflow Runs Safely

1. **Manual trigger (`workflow_dispatch`):** Choose `environment` (`dev` or `prod`) and whether `deploy_models_to_s3` is `true` or `false`. *(Inline comments inside `deploy-aws.yml` show how to uncomment `push: branches: [main]` later if you ever want automatic `dev` deploys.)*
2. **Pre-flight validation (`validate` job):** Before touching AWS, GitHub runs `pytest -v` (Python `3.11`), verifies `ModelService` loads `backend/models/` and classifies a test headline, and runs `npm ci && npm run lint && npm run build` (Node `22`).
3. **Configuration guard:** If AWS variables are not added to the target GitHub Environment yet, `deploy-ecs` stops cleanly with clear setup instructions instead of failing mysteriously mid-deploy.
4. **OIDC credential exchange:** Uses `permissions: id-token: write` + `aws-actions/configure-aws-credentials@v4` to assume `vars.AWS_DEPLOY_ROLE_ARN` in `ap-southeast-2`—**zero permanent AWS access keys**.
5. **Build, push & rollout:** Builds `./Dockerfile` (`linux/amd64`), pushes `<env>-<sha>` and `<env>-latest` to ECR, uploads `backend/models/` to `s3://<MODEL_S3_BUCKET>/releases/<sha>/` (if enabled), updates container `"app"` in the ECS task definition, and waits for ECS service stability.

### Step 1: Export Values from Terraform

After `terraform apply` succeeds in `environments/dev` (or `environments/prod`), print the outputs:

```bash
cd infrastructure/environments/dev
terraform output
```

### Step 2: Add GitHub Environment Variables (`dev` and `prod`)

In your GitHub repository, go to **Settings → Environments**, create **`dev`** and **`prod`**, and add these **Environment variables** (not Secrets—none of these contain passwords or keys):

| GitHub Environment Variable | Terraform Output Name (`terraform output`) | Example Value / Purpose |
| :--- | :--- | :--- |
| `AWS_DEPLOY_ROLE_ARN` | `github_deploy_role_arn` | IAM role ARN assumed by GitHub OIDC |
| `ECR_REPOSITORY_URL` | `ecr_repository_url` | Full ECR repo URL for Docker pushes |
| `ECS_CLUSTER_NAME` | `ecs_cluster_name` | ECS Fargate cluster name |
| `ECS_SERVICE_NAME` | `ecs_service_name` | ECS Fargate service name |
| `ECS_TASK_FAMILY` | `ecs_task_family` | ECS task definition family (`ag-news-mlops-dev`) |
| `MODEL_S3_BUCKET` | `s3_model_bucket_name` | S3 bucket for versioned model releases (`backend/models/`) |

### Step 3: Add a Manual Approval Gate on `prod`

1. Open **Settings → Environments → `prod`**.
2. Check **Required reviewers**, add yourself (or a teammate), and click **Save protection rules**.
3. Under **Deployment branches and tags**, choose **Selected branches and tags** → add `main` so feature branches cannot deploy to `prod`.
4. Whenever you run **Actions → Deploy to AWS ECS → Run workflow** with `environment: prod`, the `validate` job runs automatically and GitHub pauses `deploy-ecs` until a reviewer clicks **Review deployments → Approve and deploy**.

---

## 6. Ready-to-Build Checklist

### Already Verified Locally (`$0` AWS Spend)

- [x] **Model & App:** Lightweight `float32` TF-IDF + Logistic Regression (`0.38 MB` artifacts, `91.33%` test accuracy) served by FastAPI + React SPA in a single container (`~113.4 MiB` RSS).
- [x] **Container & Compose:** Multi-stage `Dockerfile` (`node:22-slim` → `python:3.11-slim`, non-root `appuser`, port `8000`) and `docker-compose.yml` with `/api/health` check.
- [x] **Free Production Hosting:** `render.yaml` (`plan: free`, `₹0/month`) live at `https://ag-news-intelligence.onrender.com`.
- [x] **CI Pipeline:** `.github/workflows/ci.yml` validates backend `pytest -v`, `ModelService` load/predict, frontend lint/build, and Docker image build on pushes/PRs to `main`.
- [x] **AWS OIDC CD Workflow:** `.github/workflows/deploy-aws.yml` configured with `id-token: write`, `ap-southeast-2`, `validate` gate, pre-flight variable check, ECR build/push, optional S3 model upload, and ECS deployment.
- [x] **Modular Terraform IaC:** `infrastructure/bootstrap/terraform-state`, `infrastructure/modules/*`, and `environments/{dev,prod}` prepared for `ap-southeast-2` with zero AWS resources provisioned yet.
- [x] **AWS CLI v2:** `aws-cli/2.43.3` installed locally at `~/.local/bin/aws` with `--profile next-big-thing`.

### Your Explicit Approval Before Provisioning AWS

- [ ] **Confirm budget:** Review monthly cost trade-offs (Interface endpoints / ALB / Fargate) and confirm whether you want a short-lived smoke test followed by `terraform destroy` (`$0/mo` once destroyed).
- [ ] **Authenticate temporarily:** `aws login --region ap-southeast-2 --profile next-big-thing` and confirm `aws sts get-caller-identity --profile next-big-thing`.
- [ ] **Review Terraform plan (`dev` & `bootstrap`):** Inside `infrastructure/bootstrap/terraform-state` and `infrastructure/environments/dev`, review `terraform plan` output before approving `terraform apply`.
- [ ] **Configure GitHub `dev` Environment:** Copy the 6 Terraform outputs (`github_deploy_role_arn`, `ecr_repository_url`, `ecs_cluster_name`, `ecs_service_name`, `ecs_task_family`, `s3_model_bucket_name`) into GitHub **Settings → Environments → `dev`**.
- [ ] **Protect `prod` Environment:** Enable **Required reviewers** on GitHub Environment `prod` (and set `create_oidc_provider = false` in `prod/terraform.tfvars` if reusing the `dev` AWS account).
- [ ] **Run first OIDC deploy:** Trigger **Actions → Deploy to AWS ECS → Run workflow** (`environment: dev`) and test `http://<alb_dns_name>/api/health`.
- [ ] **Clean up when done:** Scale `desired_count = 0` to pause Fargate tasks, or run `terraform destroy` to stop all recurring AWS charges.
