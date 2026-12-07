# ADR-001: Adopt AWS ECS Fargate + GitHub Actions Over EKS + Argo CD

- **Status:** Accepted  
- **Date:** 2026-12-05

## Context
The platform requires container orchestration on AWS for three stateless/queue-driven workloads: an editorial React/Nginx frontend, a FastAPI inference/batch API, and an SQS batch worker, along with automated CI/CD deployments.

## Decision
We chose **Amazon ECS on AWS Fargate** deployed by **GitHub Actions (via AWS OIDC)** for Phases 1–9 rather than **Amazon EKS** and **Argo CD**. Future Kubernetes/Helm work is isolated cleanly under [`helm/future-eks/README.md`](../../helm/future-eks/README.md).

## Rationale
1. **Zero Control-Plane Fixed Cost:** ECS clusters cost `\$0.00/hour` (billed strictly per running Fargate task vCPU/memory), whereas an EKS control plane incurs `\$0.10/hour` (`~\$73/month`) before any worker compute runs—immediately blowing past our `\$20/month` budget guardrail and eating into our `\$120` credit balance.
2. **Operational Simplicity:** Fargate removes EC2 node patching, cluster upgrades, CNI tuning, and ingress-controller management, letting engineering focus on Terraform modularity, observability, security hardening, and MLOps gates.
3. **Native SQS/ALB Integration:** ECS deployment circuit breakers, ALB IP target groups, CloudWatch Logs (`awslogs`), and SQS-driven Application Auto Scaling work natively with zero extra add-ons.

## Consequences
- **Positive:** Lower idle cost (`desired_count = 0` scales compute cost to `\$0`), faster bootstrap, and simpler IAM task-role isolation.
- **Negative / Reversible Path:** Kubernetes-specific abstractions (CRDs, GitOps Argo CD loops) are deferred until multi-service complexity justifies EKS in an optional Phase 10 extension.
