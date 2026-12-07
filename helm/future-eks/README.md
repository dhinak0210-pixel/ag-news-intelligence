# Future Phase 10 Blueprint: Amazon EKS + Helm + Argo CD

> **Status:** Deferred (Architectural Placeholder)  
> **Active Runtime (Phases 1–9):** **Amazon ECS Fargate + GitHub Actions OIDC** in `ap-southeast-2` (Sydney)

---

## Why ECS Fargate + GitHub Actions Is Active for Phases 1–9

For the **AG News Intelligence Platform** (`api`, optional `frontend`, optional `worker`, and Step Functions retraining tasks), **ECS Fargate + GitHub Actions OIDC** provides the best reliability-to-cost and operational-simplicity ratio:

1. **Zero Control-Plane Cost (`$0.00/mo` vs. `~$73/mo`):**
   - Amazon ECS has **no cluster management fee** (`$0.00/hr`), whereas an Amazon EKS control plane adds `~$0.10/hr` (`~$73/month` in `ap-southeast-2`) before any worker nodes or Fargate pods run.
2. **Right-Sized Footprint for Lightweight ML Inference:**
   - The TF-IDF + Logistic Regression FastAPI container uses `~113 MiB` live RSS (`0.38 MB` serialized artifacts), fitting comfortably inside `0.25–0.50 vCPU / 512–1024 MiB` Fargate tasks (`desired_count = 0` pauses compute charges completely in `dev`).
3. **Native AWS Integration Without Kubernetes Glue:**
   - ALB path routing (`/api/*` -> API `:8000`, `/*` -> Frontend `:8080`), Regional **AWS WAFv2**, **SQS backlog Application Auto Scaling**, **Step Functions `.sync` ECS tasks**, and **GitHub OIDC** deploy workflows require zero cluster add-ons (no AWS Load Balancer Controller, Karpenter, ExternalDNS, or Cert-Manager maintenance).
4. **AWS New Experience Compatibility:**
   - All active resources run strictly inside `ap-southeast-2` with zero cross-Region replication or unsupported managed control-plane dependencies.

---

## When to Trigger the Phase 10 Migration to EKS

Promote this blueprint into active infrastructure if future requirements cross any of these thresholds:

- **Service Count & Mesh Complexity:** Growing beyond ~8–10 microservices requiring mTLS, traffic mirroring, or Istio/Cilium policy enforcement.
- **GPU / Heterogeneous Model Serving:** Serving transformer/LLM embeddings or multi-model pipelines via **KServe**, **Ray Serve**, or **NVIDIA Triton** across GPU node groups.
- **Kubernetes-Native Ecosystem:** Standardized internal developer platform workflows using **Helm** charts, **KEDA** event-driven autoscaling, and **Argo CD** pull-based GitOps across multiple teams.

---

## Deferred Phase 10 Architecture (`ap-southeast-2`)

```text
helm/future-eks/
├── README.md                  # This architectural roadmap
├── Chart.yaml                 # Umbrella Helm chart (ag-news-platform)
├── values.yaml                # Shared defaults (ap-southeast-2, ECR image repos, /api/health, /healthz)
├── values-dev.yaml            # Low-cost dev overrides (1 replica, Fargate/Spot nodes)
├── values-prod.yaml           # HA prod overrides (multi-AZ PDBs, KEDA SQS scaler, WAF ALB Ingress)
└── templates/
    ├── api-deployment.yaml    # FastAPI (:8000), S3 model sync, Pod Identity / IRSA role
    ├── frontend-deployment.yaml # Nginx SPA (:8080) with /healthz readiness probe
    ├── worker-scaledobject.yaml # KEDA ScaledObject tracking SQS ApproximateNumberOfMessagesVisible
    └── ingress.yaml           # AWS Load Balancer Controller ALB (/api/* -> api, /* -> frontend, WAFv2 ARN)
```

### Planned GitOps Flow (Argo CD + ECR + GitHub Actions)

1. **CI Pipeline (`.github/workflows/ci.yml`):** Builds and Trivy-scans `api`, `frontend`, and `worker` images, pushes immutable `<env>-<sha>` tags to Amazon ECR in `ap-southeast-2`, and updates Helm image tags in a GitOps config commit/PR.
2. **Argo CD Sync:** Runs inside EKS (`ap-southeast-2`), detects Git commit drift, reconciles Helm releases, and integrates with **Argo Rollouts** for automated canary analysis against Prometheus/CloudWatch error-rate & p95-latency metrics.
3. **IAM & Security:** Uses **EKS Pod Identity** (or OIDC IRSA) scoped to S3 model reads and SQS queue access — maintaining the same zero-static-credentials posture enforced in Phases 1–9.
