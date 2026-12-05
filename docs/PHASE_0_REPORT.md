# Phase 0 — Environment, AWS Security & Project Inventory Report

**Date:** `2026-12-05`  
**Phase Status:** Phase 0 Complete — Pending Review & Approval Before Phase 1  
**Workspace:** `/home/dhina/Deploy the AG News classifier to AWS`  
**AWS Cloud Resource Status:** Zero AWS infrastructure provisioned (`terraform apply` has **not** been executed).

---

## 1. Environment & Toolchain Verification

| Component | Verified Status / Version | Binary / Source |
| :--- | :--- | :--- |
| **Operating System** | `Ubuntu 26.04.1 LTS (Resolute Raccoon)` (`Linux 7.0.0-44-generic x86_64`) | `/etc/os-release`, `uname -rsm` |
| **Git** | `git version 2.53.0` | Remote `origin`: `https://github.com/dhinak0210-pixel/ag-news-intelligence.git` |
| **Docker & Compose** | `Docker 29.1.3` (`build 29.1.3-0ubuntu4.1`), `Docker Compose 2.40.3+ds1-0ubuntu1` | Container `deploytheagnewsclassifiertoaws-ag-news-app-1` `Up 3 hours (healthy)` on `0.0.0.0:8000->8000/tcp` |
| **AWS CLI v2** | `aws-cli/2.43.3 Python/3.14.10 Linux/7.0.0-44-generic exe/x86_64.ubuntu.26` | `/home/dhina/.local/bin/aws` |
| **Node.js & npm** | `v22.23.5` / `10.9.9` | `/home/dhina/.local/bin/node`, `/home/dhina/.local/bin/npm` |
| **Python / uv** | Host `Python 3.14.4`; backend venv `Python 3.11.17`; `uv 0.13.5` / `uvx 0.13.5` | `/usr/bin/python3`, `backend/.venv/bin/python`, `/home/dhina/.local/bin/uv{,x}` |
| **Terraform / Security / Load Tools** | `terraform`, `trivy`, `checkov`, `k6`, `gh` **not installed natively on host** | Terraform validated via Docker image `hashicorp/terraform:1.9` (`fmt` + `validate` pass) |

---

## 2. AWS Authentication, Project Settings & Compatibility Findings

### 2.1 Verified Identity & Configuration
- **AWS Experience Type:** New AWS experience (**Project:** `Next Big Thing`, **Project ID:** `319698060219`)
- **CLI Profile (`--profile next-big-thing`) in `~/.aws/config`:**
  - `region = ap-southeast-2` (Sydney)
  - `output = json`
  - `login_session = arn:aws:sts::319698060219:assumed-role/AccountFullAccessRole/84c85418-3061-70a9-b2ed-944ec66f630b`
- **`aws sts get-caller-identity --profile next-big-thing`:** Succeeded (`Account`: `319698060219`, `UserId`: `AROAUU335IO5SX44B6FUT:84c85418-3061-70a9-b2ed-944ec66f630b`).
- **`[default]` profile note:** Currently configured with `region = ap-south-1` and **no credentials** (`Unable to locate credentials`); always use `--profile next-big-thing` or `export AWS_PROFILE=next-big-thing`.
- **Plan & Credits (`aws freetier get-account-plan-state --profile next-big-thing --region us-east-1`):**
  - `accountPlanType`: `PAID`
  - `accountPlanStatus`: `ACTIVE`
  - `accountPlanRemainingCredits`: `120.0 USD`
- **Regional API Verification:** `aws ec2 describe-availability-zones --region ap-southeast-2 --profile next-big-thing` returned `["ap-southeast-2a", "ap-southeast-2b", "ap-southeast-2c"]`.
- **Agent Toolkit for AWS Setup:** Installed **28** AWS skills into `/home/dhina/.agents/skills/`, verified remote catalog (**136** skills), enabled `aws-mcp` (`uvx mcp-proxy-for-aws-cli@latest`) with `AWS_MCP_PROXY_PROFILES=next-big-thing`, and added project guidance rules to [AGENTS.md](../AGENTS.md).

### 2.2 Critical Roadmap Mismatches Identified During Phase 0
1. **Region Conflict (`ap-south-1` in roadmap vs. `ap-southeast-2` in AWS project):**
   - The roadmap's Phase 0 instructs selecting `ap-south-1` (Mumbai), and existing uncommitted Terraform & GitHub Actions files also default to `ap-south-1`.
   - Under the new AWS experience, your **`Next Big Thing`** project can **only** create regional AWS resources in **`ap-southeast-2` (Sydney)** (`us-east-1` is permitted only for specific global services such as CloudFront / global WAF / billing APIs). Attempting `aws login --region ap-south-1` failed until switched to `ap-southeast-2`.
   - **Action before Phase 1:** Align all Terraform variables, backend/workflow configs, and docs from `ap-south-1` to `ap-southeast-2` (unless you switch to a different AWS setup).
2. **Unsupported Services in the New AWS Experience (Unless Advanced Features Are Activated):**
   - Verified against AWS documentation (`Supported AWS services for Sign up for AWS (new)`):
     - **Supported for Phases 1–7:** `Amazon VPC`, `AWS PrivateLink` (VPC endpoints), `Elastic Load Balancing`, `Amazon ECS`, `Amazon ECR`, `Amazon S3`, `Amazon SQS`, `Amazon CloudWatch` / `CloudWatch Logs`, `Application Auto Scaling`, `AWS IAM`, `AWS Secrets Manager`, `AWS KMS`, `AWS Step Functions`, `AWS WAF`, `AWS Certificate Manager` (non-exportable public certs), `Amazon Route 53`, `AWS CloudTrail`, `AWS X-Ray`.
     - **Not supported without activating advanced features:** **`AWS IAM Identity Center`** (Phase 0), **`Amazon GuardDuty`** (Phase 7), `AWS Shield` (Phase 7), and multi-Region / cross-Region replication or routing features.
   - **Root MFA, Spend Limits & Billing:** Managed via [settings.aws.com](https://settings.aws.com/) (`Billing` and profile/social login settings) rather than legacy IAM user federation.

---

## 3. AG News Repository Inventory & Architecture Gap Analysis

### 3.1 Existing Committed Application (`main` @ `b02abcf`)
- **Backend (`backend/`):**
  - `backend/app/main.py`: FastAPI `1.0.0` application (`create_app`), lifespan model loader, CORS (`ALLOWED_ORIGINS`), `slowapi` rate limiting (`30/minute` on `/api/predict`), SPA static mounting from `frontend/dist`.
  - Endpoints: `GET /api/health` (`HealthResponse`) and `POST /api/predict` (`PredictRequest` → `PredictResponse` across `World`, `Sports`, `Business`, `Sci/Tech`).
  - `backend/app/model_service.py`: `ModelService`, `ModelNotLoadedError`, `preprocess_text`, `resolve_model_dir`.
  - `backend/train.py` & `backend/models/`: Pre-trained `TfidfVectorizer + LogisticRegression` (`120,000` train / `7,600` test samples, **`91.33%` test accuracy**, **`0.9131` Macro-F1**, `396,412 B` across `model.joblib` and `vectorizer.joblib`).
  - `backend/tests/test_api.py`: `24` automated API and model unit tests.
- **Frontend (`frontend/`):**
  - React `19.3.1`, TypeScript `~6.0.3`, Tailwind CSS `^4.3.5`, Vite `^8.4.0`, ESLint `^10.15.0`.
  - Components: `Header.tsx`, `HeadlineForm.tsx`, `ResultCard.tsx`, `CategoryBadge.tsx`, `HistoryPanel.tsx`; API client in `frontend/src/api/client.ts`.
- **ML Benchmarking & Research (`experiments/`, `notebooks/`, `reports/`):**
  - Reproducible comparison of `TF-IDF + LR` (`91.30%` on 108k / `91.33%` on 120k) vs. `TextCNN` (`90.51%`) vs. `TextBiGRU` (`90.41%`) documented in [MODEL_REPORT.md](../reports/MODEL_REPORT.md) with `reports/results.json`, `notebooks/ag_news_experiments.ipynb`, and 5 PNG figures under `reports/figures/`.
- **Containers & Existing CI (`Dockerfile`, `docker-compose.yml`, `render.yaml`, `.github/workflows/ci.yml`):**
  - Multi-stage build (`node:22-slim` → `python:3.11-slim` non-root `appuser` serving FastAPI + built SPA on port `8000`).
  - GitHub Actions CI (`ci.yml`): `backend-test` (`pytest -v` + model artifact prediction check), `frontend-build` (`npm run lint && npm run build`), and `docker-build`.

### 3.2 Existing Uncommitted Local Additions on `main`
- Modified: `.dockerignore`, `README.md`.
- Deleted (refactored into modular directories): legacy flat `infrastructure/terraform/{ecr_s3,ecs,iam,network,outputs,providers,variables}.tf`.
- Added (untracked):
  - `AGENTS.md` (AWS starter guidance rules for the new AWS experience).
  - `docs/AWS_MLOPS_GUIDE.md` & `docs/PHASE_0_REPORT.md`.
  - `.github/workflows/deploy-aws.yml` (OIDC ECS deployment workflow — currently set to `ap-south-1`).
  - `infrastructure/terraform/modules/{network,storage_queue,iam,ecs_service,github_oidc}` and `infrastructure/terraform/environments/{dev,prod}` (`hashicorp/terraform:1.9` valid, currently defaulting to `ap-south-1`).

### 3.3 Gap Summary Against Phases 1–9 Target Architecture
| Target Phase | Existing Coverage in Workspace | Remaining Work Starting Phase 1+ |
| :--- | :--- | :--- |
| **Phase 1 — Terraform Foundation** | Modular `network`, `storage_queue`, `iam`, `ecs_service`, `github_oidc` with `dev`/`prod` environments (public-subnet cost-saving layout, local state, `ap-south-1` default) | Realign region to `ap-southeast-2`; add `bootstrap/` remote S3 state + locking; optionally split into `network`, `security`, `storage`, `registry`, `compute`, `load-balancer`, `monitoring`; add private subnets + S3/ECR VPC endpoints if chosen over public-subnet layout |
| **Phase 2 — Container Platform** | Combined single-container `Dockerfile` (`frontend` + FastAPI), ALB/ECS module drafted | Add separate frontend/worker container targets if splitting services, HTTPS/ACM (+ WAF/Route 53 if domain available), autoscaling, `dev` deploy only after approval |
| **Phase 3 — CI/CD** | `ci.yml` + draft OIDC `deploy-aws.yml` | Add Checkov + Trivy scans, branch protection & GitHub Environments, rollback runbook |
| **Phase 4 — MLOps Lifecycle** | Offline `backend/train.py` + `experiments/` benchmarks | S3 dataset/model sync, MLflow experiment tracking, promotion gates, Step Functions retraining |
| **Phase 5 — Async Batch** | SQS + DLQ Terraform resources drafted | Add `worker/` service, FastAPI batch/status endpoints, queue-depth autoscaling, S3 output storage |
| **Phase 6 — Monitoring** | CloudWatch log group, 3 alarms & 4-widget dashboard drafted | OpenTelemetry tracing, prediction latency histograms, category drift metrics |
| **Phase 7 — Security** | S3 SSE/public-block, non-root Docker, OIDC, least-privilege IAM drafts | Checkov/Trivy CI enforcement, Secrets Manager/CloudTrail; GuardDuty/Shield require activating advanced AWS features |
| **Phase 8 — Reliability Testing** | None yet (`k6` not installed) | Install `k6`, build load/spike/soak & chaos/DLQ recovery test suite |
| **Phase 9 — Portfolio & Docs** | `README.md`, `MODEL_REPORT.md`, `AWS_MLOPS_GUIDE.md` | Architecture diagrams, ADRs, runbooks, actual cost/load/security/recovery reports |

---

## 4. Verification Summary (Observed Outputs)

- **Backend Tests (`backend/.venv/bin/pytest -v`):** **`24 passed, 1 warning in 3.13s`** (`test_api.py`: health, 4 category predictions, boundary/whitespace checks, validation errors, malformed JSON, missing artifacts 503 handling, 30/min rate limit, CORS, SPA fallback).
- **Frontend Lint & Build (`npm --prefix frontend run lint && npm --prefix frontend run build`):** Exit **`0`** (`eslint` clean; `tsc -b && vite build` produced `dist/index.html` `1.20 kB`, CSS `38.82 kB`, JS `262.62 kB`).
- **Terraform Format & Validation (via `docker run ... hashicorp/terraform:1.9`):**
  - `fmt -check -recursive`: exit **`0`**
  - `environments/dev` `validate -json`: `valid: true, error_count: 0, warning_count: 0`
  - `environments/prod` `validate -json`: `valid: true, error_count: 0, warning_count: 0`
  - Temporary `.terraform/` and `.terraform.lock.hcl` validation directories were removed cleanly afterwards.
- **Docker Container (`deploytheagnewsclassifiertoaws-ag-news-app-1`):** `Up 3 hours (healthy)` (`FailingStreak: 0` via `docker inspect`). *(Note: direct `curl` from the agent shell to `127.0.0.1:8000` / `localhost:8000` was blocked by the local command sandbox network restriction, not by the container.)*
- **Git Branch Status:** Still on `main` (`b02abcf`) with the uncommitted changes listed in Section 3.2; **no feature branch created yet** pending approval.

---

## 5. Actions Requiring Your Approval Before Phase 1

1. **AWS Region Decision:** Approve updating the project defaults (`infrastructure/terraform/` and `.github/workflows/deploy-aws.yml`) from `ap-south-1` to **`ap-southeast-2`** to match your **`Next Big Thing`** project.
2. **Git Branch & Uncommitted Changes:** Approve creating a dedicated feature branch (e.g., `git checkout -b feat/aws-mlops-production`) from `main` carrying the existing uncommitted MLOps files cleanly so `main` stays untouched until tested.
3. **Host Tools for Upcoming Phases:** Approve installing `terraform` (or keeping containerized `hashicorp/terraform:1.9`), plus `trivy`, `checkov`, and `k6` when reaching Phases 1, 3, and 8.
4. **AWS Settings Confirmation (`https://settings.aws.com/`):** Confirm your billing/spend limit settings (`$20/month` budget alert / limit) and login MFA/2FA on your AWS login provider.
5. **Guidance Preference (`help_level`):** Confirm **Low**, **Medium**, or **High** guidance per [AGENTS.md](../AGENTS.md).
6. **Phase 1 Go-Ahead:** Explicitly approve starting **Phase 1 (Terraform foundation)** — still zero `terraform apply` until you review the `terraform plan`.
