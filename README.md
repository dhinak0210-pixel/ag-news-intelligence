# AG News Intelligence Platform

Production-ready, lightweight news headline classifier categorizing headlines across **World**, **Sports**, **Business**, and **Sci/Tech** using a `float32` TF-IDF + Logistic Regression model served by FastAPI alongside a React + Tailwind CSS editorial dashboard in a single Docker container.

- **Live App (Render Free Tier):** https://ag-news-intelligence.onrender.com *(first request after 15 minutes of inactivity may take ~45–60s to cold-start)*
- **Live Health Check:** https://ag-news-intelligence.onrender.com/api/health
- **Full ML Experiments & Report:** [`reports/MODEL_REPORT.md`](reports/MODEL_REPORT.md) · [`notebooks/ag_news_experiments.ipynb`](notebooks/ag_news_experiments.ipynb)

---

## Live Demo & Architecture Overview

```mermaid
flowchart LR
    U["Browser / Client"] -->|"GET / (SPA) & /assets/*"| FA["FastAPI App (uvicorn)"]
    U -->|"GET /api/health & POST /api/predict"| FA
    FA -->|"slowapi (30/min per IP) + Pydantic v2"| MS["ModelService (lifespan)"]
    MS -->|"load once at startup"| ART["backend/models/ (0.38 MB .joblib + metrics.json)"]
    FA -.->|"serves compiled bundle"| DIST["frontend/dist (Vite + React + Tailwind v4)"]

    subgraph AWS["Optional AWS ECS Fargate IaC (infrastructure/ — Sydney ap-southeast-2)"]
        ALB["Application Load Balancer (/api/health)"] --> ECS["ECS Fargate Task (Private Subnets, 256 CPU / 512 MiB)"]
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

## Experimental Benchmarks, Learning Curves & Ablations

All neural benchmarks, learning curves, vocabulary/sequence-length ablations, and error analyses are fully reproducible under [`experiments/`](experiments/), executed in [`notebooks/ag_news_experiments.ipynb`](notebooks/ag_news_experiments.ipynb), logged in [`reports/results.json`](reports/results.json), and analyzed in detail in the [**Full Technical ML Report**](reports/MODEL_REPORT.md).

### 1. Model Comparison: Classical Linear vs. Embedding CNN & RNN (`7,600` Official Test Samples)

All controlled models used identical preprocessing (`preprocess_text`) and a deterministic `108,000` train / `12,000` validation split (`random_state=42`) evaluated against the strictly held-out `7,600`-sample AG News test split:

| Model | Train Split | Test Accuracy | Macro F1 | Parameters | Serialized Size | CPU Train Time | Mean CPU Latency (p95) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`TF-IDF + LogisticRegression` (Prod)** | `120,000` | **`91.33%`** (`0.913289`) | **`0.9131`** (`0.913144`) | `60,004` (`15k` features) | **`0.3780 MB`** | — | `0.4975 ms` (`0.5652 ms`) |
| **`TF-IDF + LogisticRegression` (Ctrl)** | `108,000` | **`91.30%`** (`0.913026`) | **`0.9129`** (`0.912891`) | `60,004` (`15k` features) | **`0.3782 MB`** | **`17.11s`** | `0.5165 ms` (`0.6110 ms`) |
| **Embedding + 1D-CNN (`TextCNN`, `6` ep)** | `108,000` | `90.51%` (`0.905132`) | `0.9050` (`0.904959`) | `997,828` | `3.8096 MB` (+vocab) | `185.12s` | **`0.2659 ms`** (`0.3190 ms`) |
| **Embedding + BiGRU RNN (`TextBiGRU`, `5` ep)** | `108,000` | `90.41%` (`0.904079`) | `0.9038` (`0.903788`) | `1,010,436` | `3.8582 MB` (+vocab) | `723.83s` | `1.5998 ms` (`2.4108 ms`) |

**Why `TF-IDF + LogisticRegression` was selected for production:** On short news headlines (`~38.5` tokens average), `15k` TF-IDF unigrams+bigrams capture discriminative entities without overfitting (`2.35 pp` train-to-test drop vs. `2.83 pp` for `TextCNN` and `4.40 pp` for `TextBiGRU`). It achieves the highest held-out accuracy (`91.33%`), avoids PyTorch's ~180+ MB runtime dependency weight, and keeps container RSS at **`~113.4 MiB`** inside Render's 512 MB Free Tier.

![Model Comparison](reports/figures/model_comparison.png)

### 2. Learning Curves (Neural Epochs & TF-IDF Data Scaling)

- **`TextCNN` (`6` epochs):** Validation Macro-F1 climbs monotonically `0.8829 → 0.9027 → 0.9083 → 0.9099 → 0.9121 → 0.9121` (best val acc `91.23%` at Epoch 6).
- **`TextBiGRU` (`5` epochs):** Learns faster at Epoch 1 (`89.25%` vs `88.34%` val acc), reaches minimum val loss at Epoch 3 (`0.2662`), and peaks val Macro-F1 at Epoch 4 (`0.9121`) before overfitting at Epoch 5 (`94.81%` train vs `91.18%` val).
- **`TF-IDF + LR` Sample Scaling (`2k → 108k`):** Test accuracy rises `+6.66 pp` (`84.64% → 87.08% → 88.67% → 89.62% → 90.33% → 91.30%`) while the train-validation gap shrinks `12.39 pp → 1.95 pp`.

![Neural Learning Curves](reports/figures/neural_learning_curves.png)

![TF-IDF Data Scaling Curve](reports/figures/tfidf_learning_curve.png)

### 3. Vocabulary Size & Sequence Length Study

- **AG News token-length distribution (`train_108k` / `test_7600`):** mean `38.63` / `38.49`, median `38.0` / `38.0`, p90 `49.0` / `49.0`, p95 `54.0` / `53.0`, p99 `72.0` / `71.0`, max `175` / `144` (`62,472` unique training tokens).
- **Vocabulary sweep (`2k → 30k`):** `TextCNN` slightly outperforms `TF-IDF + LR` only at `2k` (`88.55%` vs `88.03%`), while `TF-IDF + LR` overtakes from `5k` onward (`89.89% → 90.76% → 91.30% → 91.61%` at `0.76 MB`). `TextCNN` peaks at `15k` (`90.24%` test, `3.97%` OOV, `3.81 MB`) and dips slightly at `30k` (`90.09%`, `7.47 MB`).
- **Sequence length sweep (`TextCNN`, `15k` vocab, `4` epochs):** `max_len=16` truncates `99.58%` of test docs (`87.46%` acc); `max_len=64` cuts truncation to `1.66%` (`90.17%`); `max_len=128` covers `99.91%` (`90.24%` test, peak `90.88%` val acc); `max_len=256` gains only `+0.14 pp` on test (`90.38%`) while doubling training time (`293.55s` vs `149.12s`).

![Vocabulary Size and Sequence Length Study](reports/figures/vocab_seq_study.png)

### 4. Error Analysis & Real Misclassified Test Headlines

Across all models, **`Business ↔ Sci/Tech`** accounts for **`45.7%`** of `TF-IDF + LR (108k)` errors (`164 + 138 = 302 / 661`), **`42.9%`** of `TextCNN` errors (`309 / 721`), and `268 / 729` of `TextBiGRU` errors. Out of `7,600` test samples, all three 108k models agree correctly on `6,560` (`86.32%`), share `415` hard errors (`5.46%`), and disagree on key edge cases (`76` where both neural models fix TF-IDF errors vs. `71` where TF-IDF beats both neural models).

| Test Idx | Sample Headline (Truncated) | True | `TF-IDF + LR` | `TextCNN` | `TextBiGRU` | Root Cause |
| :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| `2591` | *Sports Court Hears Hamm Gold Medal Appeal* | `World` | `Sports` (`0.998`) | `Sports` (`0.995`) | `Sports` (`1.000`) | Wire-feed section tagging noise |
| `6592` | *Sony, IBM, Toshiba Give Details of 'Cell' Chip (Reuters)* | `Business` | `Sci/Tech` (`0.997`) | `Sci/Tech` (`0.998`) | `Sci/Tech` (`0.997`) | Intrinsic Business/Tech overlap |
| `3163` | *U.S. Seeks Reconciliation with Oil-Rich Venezuela* | `World` | `Business` (`0.762`) | **`World`** (`0.870`) | **`World`** (`0.745`) | TF-IDF `"oil"` keyword trap; neural context wins |
| `4782` | *Racing in an Evening Gown (Forbes.com)* | `Business` | `Sports` (`0.882`) | **`Business`** (`0.649`) | `Sports` (`0.945`) | Source + lifestyle phrase captured by CNN |
| `1835` | *Mexico Migrant Smugglers Turning to Sea (AP)* | `World` | `Sci/Tech` (`0.886`) | `Sci/Tech` (`0.948`) | **`World`** (`0.882`) | Recurrent context resolves border story |

![Confusion Matrices](reports/figures/confusion_matrices.png)

*(See [`reports/MODEL_REPORT.md`](reports/MODEL_REPORT.md) for all 12 inspected misclassifications, full epoch tables, and ablation data.)*

**Reproduce offline experiments & notebook:**

```bash
python3 -m venv experiments/.venv
experiments/.venv/bin/pip install -r experiments/requirements.txt
experiments/.venv/bin/python experiments/run_experiments.py
experiments/.venv/bin/python experiments/plot_results.py
```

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

# Optional: retrain via canonical MLOps module (backend/train.py is a deprecated shim)
PYTHONPATH=. ml/.venv/bin/python -m ml.training.train --val-size 0 --model-version 1.0.0 --allow-production-write --output-dir backend/models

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
4. Environment variables pre-configured in `render.yaml`: sets `ALLOWED_ORIGINS=https://ag-news-intelligence.onrender.com`, `BATCH_BACKEND=local`, and `ENABLE_EMBEDDED_WORKER=true` (while `Dockerfile` runs `uvicorn --proxy-headers --forwarded-allow-ips='*'`) so both single predictions and async batch jobs work out of the box on Render's single-container Free Tier.
5. **Free-tier cold starts:** Render Free Web Services sleep after 15 minutes of inactivity and take ~45–60 seconds on the first request to wake up. Open `/api/health` shortly before a live demo or monitor `/api/health` every 14 minutes.

---

## AWS ECS Fargate MLOps Infrastructure (`infrastructure/` — Sydney `ap-southeast-2`)

Modular Terraform configuration (`Terraform >= 1.10`) and a passwordless GitHub Actions **AWS OIDC** workflow are prepared for migrating the container to **AWS (`ap-southeast-2` Sydney)** with isolated `dev` and `prod` environments and remote S3 state locking (`use_lockfile = true`; **do not run `terraform apply` without reviewing AWS costs**):

- **Architecture Diagrams & Contracts:** [`docs/architecture/ARCHITECTURE.md`](docs/architecture/ARCHITECTURE.md)
- **Architecture Decision Records (ADRs):** [`docs/adr/`](docs/adr/ADR-001-ecs-over-eks.md)
- **Operational Runbooks (Deploy, Rollback, Troubleshoot):** [`docs/runbooks/`](docs/runbooks/DEPLOYMENT_RUNBOOK.md)
- **Cost & Spend Analysis (`ap-southeast-2`):** [`docs/cost-reports/COST_ESTIMATE_AP_SOUTHEAST_2.md`](docs/cost-reports/COST_ESTIMATE_AP_SOUTHEAST_2.md)
- **Test, Load, Security & MLOps Reports:** [`docs/test-reports/`](docs/test-reports/LOAD_AND_RELIABILITY_REPORT.md)
- **Phase 0 Inventory & Assessment Report:** [`docs/PHASE_0_REPORT.md`](docs/PHASE_0_REPORT.md)
- **Plain-English Step-by-Step Guide:** [`docs/AWS_MLOPS_GUIDE.md`](docs/AWS_MLOPS_GUIDE.md)
- **Terraform Architecture & Cost Details:** [`infrastructure/README.md`](infrastructure/README.md)
- **GitHub OIDC Deploy Workflow:** [`.github/workflows/deploy-aws.yml`](.github/workflows/deploy-aws.yml)

| Path | Resources |
| :--- | :--- |
| `bootstrap/terraform-state` | Versioned, encrypted S3 remote state bucket (native `use_lockfile = true`, optional DynamoDB lock table) |
| `modules/network` | VPC, restricted default SG, 2 public + 2 private subnets across 2 AZs in `ap-southeast-2`, IGW, opt-in NAT (`false`), free S3 Gateway endpoint + PrivateLink endpoints (`ecr.api`, `ecr.dkr`, `logs`, `sqs`) |
| `modules/security` | ALB/ECS/Worker security groups, least-privilege ECS IAM roles, GitHub OIDC provider & deploy role, opt-in WAFv2, Secrets Manager, single-Region CloudTrail, and GuardDuty toggle |
| `modules/storage` | Versioned/encrypted S3 model/data bucket (TLS-only policy, lifecycle rules) + SQS inference queue & 14-day DLQ |
| `modules/registry` | ECR repositories (API, optional worker/frontend, scan-on-push, `IMMUTABLE` tags, lifecycle policy) |
| `modules/load-balancer` | ALB, `/api/health` target group, `/api/*` split microservice routing option, HTTP (`80`) + optional ACM HTTPS (`443`) & WAFv2 association |
| `modules/compute` | ECS Fargate cluster, read-only root FS API/worker/frontend services, circuit breaker, CPU & SQS-backlog autoscaling |
| `modules/monitoring` | CloudWatch alarms (`ALB 5XX`, `p95 latency`, `ECS CPU`, `SQS DLQ`) & 4-widget observability dashboard |
| `modules/mlops` | AWS Step Functions retraining state machine (`Train -> Evaluate/Drift -> Promote`), Fargate retrain task & optional weekly EventBridge schedule |
| `environments/dev` & `prod` | Isolated `dev` (`10.10.0.0/16`, `256` CPU / `512` MiB, 1-AZ endpoints) and `prod` (`10.20.0.0/16`, `512` CPU / `1024` MiB, 2-AZ endpoints, WAF, Container Insights) |

**Cost controls (`ap-southeast-2`):** NAT Gateways are disabled (`$0`), S3 Gateway VPC endpoint is free (`$0`), and `dev` defaults to 1-AZ PrivateLink interface endpoints (or can toggle `use_private_subnets = false` / `enable_interface_vpc_endpoints = false` or `desired_count = 0` to pause compute charges). See [`docs/cost-reports/COST_ESTIMATE_AP_SOUTHEAST_2.md`](docs/cost-reports/COST_ESTIMATE_AP_SOUTHEAST_2.md).

---

## Project Structure

```text
.
├── .github/workflows/
│   ├── ci.yml                      # Backend/Worker/ML pytest, frontend lint/build, Docker, Checkov & Trivy CI
│   └── deploy-aws.yml              # Manual/env-gated ECS deployment via AWS OIDC (ap-southeast-2)
├── .gitignore
├── AGENTS.md                       # AWS Agent Toolkit starter rules for New AWS Experience projects
├── Dockerfile                      # Single-container Node 22 -> Python 3.11 runtime (Render Free Tier)
├── docker-compose.yml              # Single-container local preview & healthcheck
├── docker-compose.microservices.yml # Full 3-container local stack (frontend :3000 + api :8000 + worker)
├── render.yaml                     # Render Free Tier Docker web service blueprint
├── README.md
├── backend/
│   ├── Dockerfile                  # Standalone FastAPI inference & batch API container (:8000)
│   ├── app/
│   │   ├── main.py                 # FastAPI (/api/health, /api/predict, /api/batch, /api/metrics, OTel, SPA)
│   │   ├── batch_store.py          # Idempotent local file-queue / AWS SQS+S3 batch persistence
│   │   ├── telemetry.py            # OpenTelemetry TracerProvider, latency quantiles & JSON access logs
│   │   ├── model_service.py        # Preprocessing, artifact loading, prediction logic
│   │   └── schemas.py              # Pydantic v2 request/response models
│   ├── models/                     # Committed TF-IDF + LogisticRegression baseline artifacts (0.38 MB)
│   ├── tests/                      # 46 API, validation, proxy rate-limit, batch, embedded-worker & OTel tests
│   ├── requirements.txt            # Pinned Python dependencies
│   └── train.py                    # Deprecated shim delegating to ml.training.train
├── worker/
│   ├── Dockerfile                  # Standalone batch worker container (MODEL_DIR=/app/models)
│   ├── app/                        # BatchWorker polling local queue or AWS SQS+S3 with 3-retry & DLQ
│   ├── tests/                      # 8 worker retry, idempotency, chaos, readonly-container & SQS/S3 mock tests
│   └── requirements.txt
├── ml/
│   ├── data/                       # AG News split/digest loader & S3 sync
│   ├── training/                   # Canonical MLflow-tracked training (ml.training.train)
│   ├── evaluation/                 # Fixed holdout evaluation, p50/p95 latency & artifact size
│   ├── registry/                   # Candidate-vs-production non-regression promotion gate
│   ├── monitoring/                 # PSI / TVD category drift & OOV vocabulary monitor
│   └── tests/                      # 13 offline ML pipeline & deprecation-shim unit tests
├── frontend/
│   ├── Dockerfile                  # Multi-stage Node 22 -> unprivileged Nginx (:8080, API reverse proxy)
│   ├── nginx.conf.template         # /api/* proxy + SPA fallback + /healthz
│   ├── src/                        # React 19 + TS + Tailwind v4 UI (Single, Batch Queue & Observability)
│   └── vite.config.ts              # Dev proxy (/api -> 127.0.0.1:8000)
├── infrastructure/
│   ├── README.md                   # Terraform module & Sydney cost/validation guide
│   ├── bootstrap/terraform-state/  # S3 remote state bucket + native S3 lockfile / optional DynamoDB
│   ├── modules/                    # network, security, storage, registry, load-balancer, compute, monitoring, mlops
│   └── environments/               # Isolated dev/ and prod/ stacks in ap-southeast-2
├── helm/future-eks/                # Documented deferred Phase 10 EKS + Helm + Argo CD extension
├── scripts/
│   ├── k6/                         # Load, high-traffic, spike & soak test scripts
│   ├── security/                   # Local Terraform + Checkov + Trivy scan helper
│   └── reliability/                # End-to-end batch, worker crash/restart & DLQ verification script
├── docs/
│   ├── architecture/               # ARCHITECTURE.md (system, network, SQS, Step Functions diagrams)
│   ├── adr/                        # ADR-001 through ADR-004 architectural decisions
│   ├── runbooks/                   # Deployment, Rollback & Troubleshooting runbooks
│   ├── cost-reports/               # Sydney (ap-southeast-2) cost breakdown & $20/mo controls
│   ├── test-reports/               # Verified Checkov/Trivy, k6/Chaos & MLOps evaluation reports
│   ├── AWS_MLOPS_GUIDE.md          # Beginner-friendly AWS CLI, OIDC, Terraform & cost guide
│   └── PHASE_0_REPORT.md           # Phase 0 environment, compatibility & inventory report
├── experiments/                    # Offline PyTorch TextCNN/TextBiGRU comparison & ablations
├── notebooks/
│   └── ag_news_experiments.ipynb   # Executed Jupyter notebook reproducing tables & figures
└── reports/
    ├── MODEL_REPORT.md             # Full technical ML benchmark, ablation & error report
    ├── results.json                # Raw JSON metrics, epoch histories & misclassified samples
    └── figures/                    # model_comparison, learning_curves, vocab_seq_study, confusion_matrices
```
