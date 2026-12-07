# Deployment & Model Rollback Runbook

## 1. Automated Container Rollback (ECS Deployment Circuit Breaker)
All ECS services in `infrastructure/modules/compute/main.tf` configure:
```hcl
deployment_circuit_breaker {
  enable   = true
  rollback = true
}
```
If a newly deployed image fails `/api/health` container or ALB target health checks, ECS automatically aborts the deployment and rolls back traffic to the last healthy task definition revision.

---

## 2. Manual ECS Service Rollback (CLI)

When `.github/workflows/deploy-aws.yml` runs, it captures the `PREVIOUS_TASK_DEF` ARN before deploying. To roll back manually in `ap-southeast-2`:

```bash
# 1. List recent task definition revisions
aws ecs list-task-definitions \
  --family-prefix ag-news-mlops-dev \
  --sort DESC --max-items 5 \
  --region ap-southeast-2 --profile next-big-thing

# 2. Point the ECS service back to the known-good revision
aws ecs update-service \
  --cluster ag-news-mlops-dev-cluster \
  --service ag-news-mlops-dev-service \
  --task-definition ag-news-mlops-dev:<GOOD_REVISION> \
  --region ap-southeast-2 --profile next-big-thing

# 3. Wait until the healthy revision stabilizes
aws ecs wait services-stable \
  --cluster ag-news-mlops-dev-cluster \
  --services ag-news-mlops-dev-service \
  --region ap-southeast-2 --profile next-big-thing
```

---

## 3. Model Artifact Rollback (S3 Versioned Releases)
1. Model artifacts in `backend/models/` remain git-versioned and S3 model releases are versioned under `s3://<MODEL_S3_BUCKET>/releases/<git-sha>/`.
2. Re-deploying any prior Git SHA via **Actions → Deploy to AWS ECS** or restoring a previous S3 object version (`aws s3api list-object-versions`) rolls back both container code and model weights atomically.
