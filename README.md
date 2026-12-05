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
├── experiments/
│   ├── data_utils.py               # AG News loader, preprocessing parity, vocab & length stats
│   ├── models.py                   # PyTorch TextCNN & TextBiGRU neural baselines
│   ├── plot_results.py             # Generates high-DPI charts under reports/figures/
│   ├── requirements.txt            # Offline experiment dependencies (PyTorch, plotting, Jupyter)
│   └── run_experiments.py          # Runs model comparison, learning curves, ablations & error analysis
├── frontend/
│   ├── src/                        # React 19 + TypeScript + Tailwind CSS v4 dashboard
│   ├── index.html
│   ├── package.json
│   └── vite.config.ts              # Dev proxy (/api -> 127.0.0.1:8000)
├── infrastructure/terraform/       # Modular AWS ECS Fargate Terraform IaC
├── notebooks/
│   └── ag_news_experiments.ipynb   # Executed Jupyter notebook reproducing tables & figures
└── reports/
    ├── MODEL_REPORT.md             # Full technical ML benchmark, ablation & error report
    ├── results.json                # Raw JSON metrics, epoch histories & misclassified samples
    └── figures/                    # model_comparison, learning_curves, vocab_seq_study, confusion_matrices
```
