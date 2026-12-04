# AG News Intelligence Platform

Production-ready, lightweight news headline classifier categorizing headlines across **World**, **Sports**, **Business**, and **Sci/Tech** using a `float32` TF-IDF + Logistic Regression model served by FastAPI alongside a React + Tailwind CSS editorial dashboard in a single Docker container.

---

## Architecture Overview

```mermaid
flowchart LR
    U["Browser / Client"] -->|"GET / (SPA) & /assets/*"| FA["FastAPI App (uvicorn)"]
    U -->|"GET /api/health & POST /api/predict"| FA
    FA -->|"slowapi (30/min per IP) + Pydantic v2"| MS["ModelService (lifespan)"]
    MS -->|"load once at startup"| ART["backend/models/ (0.38 MB .joblib + metrics.json)"]
    FA -.->|"serves compiled bundle"| DIST["frontend/dist (Vite + React + Tailwind v4)"]

    subgraph AWS["Optional AWS ECS Fargate IaC (infrastructure/terraform/)"]
        ALB["Application Load Balancer (/api/health)"] --> ECS["ECS Fargate Task (256 CPU / 512 MiB)"]
        ECR["Amazon ECR"] --> ECS
        S3["Amazon S3 (Model Artifacts)"] --> ECS
        ECS --> CW["CloudWatch Logs"]
    end
```

- **Single-container design:** FastAPI serves `/api/*` endpoints and the compiled `frontend/dist` bundle from one process, fitting easily inside Render's 512 MB Free Tier (`113.4 MiB` live container RSS measured via `docker stats`).
- **Relative API calls:** The React frontend calls `/api/health` and `/api/predict` directly via relative paths in production and proxies `/api` to `http://127.0.0.1:8000` in local Vite dev mode.

---

## Model Evaluation Metrics

Measured from executing [`backend/train.py`](backend/train.py) on the official **AG News** dataset (`120,000` training samples / `7,600` test samples) and stored in [`backend/models/metrics.json`](backend/models/metrics.json):

| Metric | Score |
| :--- | :--- |
| **Model Type** | `TfidfVectorizer` (`max_features=15000`, `ngram_range=(1, 2)`, `float32`) + `LogisticRegression` (`C=1.0`, `max_iter=1000`) |
| **Model Version** | `1.0.0` (trained `2026-12-04T12:31:06Z`) |
| **Test Accuracy** | `0.913289` (`91.33%`) |
| **Macro Precision** | `0.913202` (`91.32%`) |
| **Macro Recall** | `0.913289` (`91.33%`) |
| **Macro F1-Score** | `0.913144` (`91.31%`) |

### Test Confusion Matrix (`7,600` samples)

| Actual \ Predicted | World | Sports | Business | Sci/Tech |
| :--- | ---: | ---: | ---: | ---: |
| **World** | 1719 | 57 | 78 | 46 |
| **Sports** | 23 | 1855 | 10 | 12 |
| **Business** | 56 | 17 | 1665 | 162 |
| **Sci/Tech** | 46 | 20 | 132 | 1702 |

### Artifact Footprint

| File | Size (Bytes) |
| :--- | ---: |
| `backend/models/vectorizer.joblib` | `171,991` |
| `backend/models/model.joblib` | `224,421` |
| **Total `.joblib` artifacts** | **`396,412` (`0.38 MB`)** |
| `backend/models/metrics.json` | `936` |

---

## API Documentation

### `GET /api/health`

Returns service health, model load state, and evaluation metrics loaded from `metrics.json`.

```bash
curl -s http://localhost:8000/api/health
```

Example response (`200 OK`):

```json
{
  "status": "healthy",
  "model_loaded": true,
  "model_version": "1.0.0",
  "model_type": "TfidfVectorizer + LogisticRegression",
  "classes": ["World", "Sports", "Business", "Sci/Tech"],
  "metrics": {
    "accuracy": 0.913289,
    "macro_precision": 0.913202,
    "macro_recall": 0.913289,
    "macro_f1": 0.913144,
    "confusion_matrix": [[1719, 57, 78, 46], [23, 1855, 10, 12], [56, 17, 1665, 162], [46, 20, 132, 1702]]
  }
}
```

### `POST /api/predict`

Classifies a headline (stripped of leading/trailing whitespace, `5–500` characters). Rate-limited to **30 requests/minute per IP** via `slowapi` (returns `429 Too Many Requests` when exceeded, `422 Unprocessable Entity` on invalid payloads, and `503 Service Unavailable` if artifacts are missing).

```bash
curl -s -X POST http://localhost:8000/api/predict \
  -H "Content-Type: application/json" \
  -d '{"headline": "SpaceX Falcon 9 launches Starlink satellites into low Earth orbit"}'
```

Example response (`200 OK`):

```json
{
  "headline": "SpaceX Falcon 9 launches Starlink satellites into low Earth orbit",
  "predicted_category": "Sci/Tech",
  "confidence": 0.861194,
  "probabilities": {
    "World": 0.051993,
    "Sports": 0.012044,
    "Business": 0.074769,
    "Sci/Tech": 0.861194
  },
  "model_version": "1.0.0"
}
```

---

## Local Development

### Option 1: Docker Compose (Single-Container Production Parity)

```bash
docker compose up --build
```

- App & UI: `http://localhost:8000`
- Health check: `http://localhost:8000/api/health`
- Built image size: ~`361.3 MB` unpacked layers (`110.8 MB` compressed OCI content), running as non-root `appuser`.

### Option 2: Local Python + Vite Dev Servers

**Backend (Python 3.11):**

```bash
python3.11 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt

# Optional: retrain and regenerate backend/models/*
backend/.venv/bin/python backend/train.py

# Run FastAPI server
cd backend
.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Frontend (Node.js 22+):**

```bash
cd frontend
npm ci
npm run dev
```

Vite serves the dashboard at `http://localhost:5173` and proxies `/api/*` requests to `http://127.0.0.1:8000`. Set `ALLOWED_ORIGINS` on the backend if serving from additional origins (defaults to `http://localhost:5173`).

**Run tests and build checks:**

```bash
cd backend && .venv/bin/pytest -v
cd frontend && npm run lint && npm run build
```

---

## Deploying to Render (Free Tier / ₹0)

1. Push this repository to GitHub. Keep `backend/models/*.joblib` and `backend/models/metrics.json` committed (they are under 0.4 MB total and explicitly unignored in `.gitignore`, so Render boots directly without running training during build).
2. In the Render dashboard, select **New + → Blueprint** (or **Web Service**) and connect the repository.
3. Render reads [`render.yaml`](render.yaml) automatically:
   - **Runtime:** `docker` (`./Dockerfile`)
   - **Plan:** `free` (512 MB RAM)
   - **Health Check:** `/api/health`
4. Optional environment variable: set `ALLOWED_ORIGINS` only if a separate frontend domain will call the API (not required for the single-container deployment because FastAPI serves `frontend/dist` on the same origin).
5. **Free-tier cold starts:** Render Free Web Services sleep after 15 minutes of inactivity and take ~45–60 seconds on the first request to wake up. Open `/api/health` shortly before a live demo or monitor `/api/health` every 14 minutes.

---

## AWS ECS Fargate Migration (`infrastructure/terraform/`)

Modular Terraform configuration is included for migrating the container to AWS when ready (validated via `terraform fmt -check` and `terraform validate`; **do not apply without reviewing AWS costs**):

| File | Provisioned Resources |
| :--- | :--- |
| `providers.tf` | Terraform `>= 1.5.0`, `hashicorp/aws ~> 5.0`, default tags |
| `variables.tf` | Configurable region, CIDR, `container_port` (`8000`), `cpu` (`256`), `memory` (`512`), `desired_count` (`1`), `allowed_origins` |
| `network.tf` | VPC (`10.0.0.0/16`), 2 public subnets across 2 AZs, Internet Gateway, ALB + ECS task security groups |
| `iam.tf` | Least-privilege ECS task execution role + S3 read-only ECS task role |
| `ecr_s3.tf` | ECR repository (scan-on-push + lifecycle retention) and private encrypted/versioned S3 model bucket |
| `ecs.tf` | ECS Fargate cluster, CloudWatch log group (`14`-day retention), Application Load Balancer + `/api/health` target group, task definition, and service |
| `outputs.tf` | Public ALB DNS name, `service_url`, `health_check_url`, ECR URL, S3 bucket, cluster/service names |

**Estimated baseline AWS cost (`us-east-1`, 1 task 24/7):** ~\$26–\$28/month (ALB ~\$16.20/mo base + LCU, Fargate 0.25 vCPU / 0.5 GB ~\$8.89/mo, CloudWatch/ECR/S3 ~\$0.50–\$2/mo; public subnets with `assign_public_ip = true` avoid ~\$32.85/mo NAT Gateway costs).

---

## Project Structure

```text
.
├── .github/workflows/ci.yml        # Backend pytest, frontend lint/build, Docker build CI
├── .gitignore
├── Dockerfile                      # Multi-stage Node 22 build -> Python 3.11 slim runtime
├── docker-compose.yml              # Local full-stack container & healthcheck
├── render.yaml                     # Render Free Tier Docker web service blueprint
├── README.md
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app, lifespan, slowapi, CORS, SPA serving
│   │   ├── model_service.py        # Preprocessing, artifact loading, prediction logic
│   │   └── schemas.py              # Pydantic v2 request/response models
│   ├── models/
│   │   ├── metrics.json            # Exact test evaluation metrics & metadata
│   │   ├── model.joblib            # Trained LogisticRegression classifier
│   │   └── vectorizer.joblib       # Fitted float32 TfidfVectorizer (15k features)
│   ├── tests/
│   │   └── test_api.py             # 24 API, validation, rate-limit & SPA tests
│   ├── requirements.txt            # Pinned Python dependencies
│   └── train.py                    # Reproducible AG News training & evaluation script
├── frontend/
│   ├── src/                        # React 19 + TypeScript + Tailwind CSS v4 dashboard
│   ├── index.html
│   ├── package.json
│   └── vite.config.ts              # Dev proxy (/api -> 127.0.0.1:8000)
└── infrastructure/terraform/       # Modular AWS ECS Fargate Terraform IaC
```
