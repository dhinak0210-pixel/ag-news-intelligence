# AG News Intelligence Platform — Production AWS MLOps Architecture

**Target AWS Project:** `Next Big Thing` (`319698060219`) · **Selected AWS Region:** `ap-southeast-2` (Sydney)  
**Provisioning Status:** Infrastructure-as-Code validated & planned locally (`Plan: 6` bootstrap / `61` dev / `75` prod); zero AWS resources provisioned pending explicit approval.

---

## 1. End-to-End Platform Architecture (`ap-southeast-2`)

```mermaid
flowchart TB
    User["Browser / Client"] -->|"HTTP :80 / HTTPS :443 (ACM TLS 1.3)"| WAF["Optional AWS WAFv2 (REGIONAL, ap-southeast-2)"]
    WAF --> ALB["Application Load Balancer (Public Subnets, 2 AZs)"]

    subgraph VPC["VPC (10.10.0.0/16 dev | 10.20.0.0/16 prod) — Private Subnets for Compute"]
        ALB -->|"/* (split mode)"| FE["ECS Fargate: Frontend Nginx (:8080, non-root)"]
        ALB -->|"/api/* or monolith default (:8000)"| API["ECS Fargate: FastAPI Inference & Batch API (:8000, OTel)"]
        API -->|"SendMessage (job_id, headlines)"| SQS["Amazon SQS Inference Queue"]
        SQS -->|"Long-poll (maxReceiveCount=3)"| WRK["ECS Fargate: Batch Worker (SQS Autoscaled)"]
        SQS -->|"After 3 failures"| DLQ["Amazon SQS Dead-Letter Queue (14d)"]
        API -->|"GetObject / PutObject"| S3GW["S3 Gateway VPC Endpoint ($0.00/hr)"]
        WRK -->|"GetObject / PutObject"| S3GW
        API -->|"ECR Pull / CloudWatch Logs / SQS"| VPCE["PrivateLink Endpoints (ecr.api, ecr.dkr, logs, sqs)"]
        WRK -->|"ECR Pull / CloudWatch Logs / SQS"| VPCE
    end

    S3GW --> S3["Amazon S3 Bucket (models/, releases/, datasets/, batch-results/)"]
    API --> CW["CloudWatch Logs, Alarms & 4-Widget Dashboard"]
    WRK --> CW

    subgraph MLOps["Phase 4 Automated Retraining (Step Functions)"]
        EB["Optional Weekly EventBridge Schedule"] --> SFN["AWS Step Functions State Machine"]
        SFN -->|"ecs:RunTask.sync"| RT1["Train Candidate + MLflow (ml.training.train)"]
        RT1 --> RT2["Holdout Eval & Drift Check (ml.evaluation.evaluate)"]
        RT2 -->|"Passes >= 0.90 & No Prod Regression"| RT3["Promote to Registry & S3 (ml.registry.promote)"]
    end

    GH["GitHub Actions (CI + OIDC CD)"] -->|"Short-lived OIDC JWT (Zero Keys)"| IAM["IAM Deploy Role"]
    IAM -->|"Trivy-scanned Linux/amd64 images"| ECR["Amazon ECR (scan_on_push, IMMUTABLE)"]
    IAM -->|"Sync model artifacts"| S3
    IAM -->|"Register Task Def & Rollout"| API
```

---

## 2. Asynchronous Batch Prediction & Reliability Flow

```mermaid
sequenceDiagram
    participant C as Client / React Batch UI
    participant A as FastAPI API (/api/batch)
    participant Q as SQS Queue (or Local Queue)
    participant W as ECS Worker Service
    participant S as S3 Bucket (batch-results/)
    participant D as Dead-Letter Queue (DLQ)

    C->>A: POST /api/batch {headlines, optional job_id}
    alt Duplicate job_id exists
        A-->>C: 200 OK (idempotent_replay=true)
    else New batch job
        A->>S: Persist batch-jobs/{job_id}.json (status=queued)
        A->>Q: Enqueue {job_id, attempt=1, headlines}
        A-->>C: 202 Accepted {job_id, status="queued"}
    end

    W->>Q: Poll message
    W->>S: Update status="processing"
    alt Vectorized ModelService inference succeeds
        W->>S: Write batch-results/{job_id}.json + status="completed"
        W->>Q: Delete message
    else Transient error (attempts < 3)
        W->>Q: Re-enqueue / visibility timeout retry
    else Poison payload / attempts >= 3
        W->>D: Route message to DLQ
        W->>S: Update status="failed", error="..."
    end

    C->>A: GET /api/batch/{job_id}
    A-->>C: 200 OK {status, processed_count, category_counts, results}
```

---

## 3. Repository & Microservice Mapping

| Component | Local Mode (`$0` Dev/Test) | Production AWS Mode (`ap-southeast-2`) |
| :--- | :--- | :--- |
| **Single-Container Preview** | Root [Dockerfile](../../Dockerfile) & [docker-compose.yml](../../docker-compose.yml) (preserves Render Free Tier `render.yaml`) | Default `enable_split_frontend_service = false` ALB → `api` (`8000`) |
| **Microservice Frontend** | [frontend/Dockerfile](../../frontend/Dockerfile) (`nginx-unprivileged:1.27-alpine` on `:8080`, host `:3000`) | Optional split ECS service (`enable_split_frontend_service = true`) behind ALB `/*` |
| **Inference & Batch API** | [backend/Dockerfile](../../backend/Dockerfile) (`BATCH_BACKEND=local`, `/data/batch`) | ECS Fargate `api` (`256/512` dev, `512/1024` prod), `BATCH_BACKEND=aws`, OTel tracing |
| **Async Batch Worker** | [worker/Dockerfile](../../worker/Dockerfile) polling `/data/batch` | ECS Fargate `worker` polling SQS, autoscaled on `ApproximateNumberOfMessagesVisible` |
| **ML Lifecycle & Registry** | [ml/](../../ml/) with local SQLite MLflow (`ml/mlruns.db`) & holdout gates | AWS Step Functions (`modules/mlops`) running `ecs:RunTask.sync` against S3 artifacts |
