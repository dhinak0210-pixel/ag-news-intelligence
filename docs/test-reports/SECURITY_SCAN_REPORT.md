# Phase 7 Security Scan Report (Checkov + Trivy)

**Execution Date:** `2026-12-05`  
**Tools:** `bridgecrew/checkov:3` (Terraform IaC) and `aquasec/trivy:latest` (Filesystem & Container Image CVE Scanning)

---

## 1. Checkov Terraform IaC Scan Results (`infrastructure/`)

After fixing actionable security controls (`aws_default_security_group` restricting all traffic, `readonlyRootFilesystem = true` on Fargate task definitions, pinned Availability Zones, deletion protection in `prod`, Step Functions `include_execution_data = true`, TLS-only S3 bucket policies, and documenting New AWS Experience / cost constraints):

- **Command:** `docker run --rm -v "$PWD/infrastructure:/tf" bridgecrew/checkov:3 -d /tf --framework terraform --compact --quiet`
- **Observed Outcome:** **`Passed checks: 437, Failed checks: 0, Skipped checks: 62`**

### Notable Hardening Applied
- VPC Default Security Group locked down (`CKV2_AWS_12` fixed in `modules/network/main.tf`).
- Non-root read-only root filesystems (`readonlyRootFilesystem = true`) with writable ephemeral `/tmp` mounts enabled on `app`, `worker`, `frontend`, and `retrain` Fargate definitions (`CKV_AWS_336` fixed).
- Explicit documented skips strictly limited to AWS New Experience unsupported/prohibited items (`CKV_AWS_144` cross-Region S3 replication, `CKV2_AWS_3` GuardDuty) and opt-in cost controls (KMS CMK fees `CKV_AWS_145`/`158`/`136`, dev HTTP/ALB logging `CKV_AWS_2`/`91`/`150`/`260`/`378`, `CKV2_AWS_5` cross-module SG graph false positive).

---

## 2. Container Image Vulnerability Scans (Trivy `--severity CRITICAL,HIGH --ignore-unfixed`)

| Container Image | Initial Findings | Post-Hardening Findings (`apt-get upgrade` / `apk upgrade` / `setuptools>=82` + `wheel>=0.46.2`) |
| :--- | :---: | :---: |
| **`deploytheagnewsclassifiertoaws-frontend:latest`** (`nginx-unprivileged:1.27-alpine`) | `78` (`3 CRITICAL`, `75 HIGH` OS pkgs) | **`0` CRITICAL, `0` HIGH** (Alpine 3.21.3, 0 vulnerabilities) |
| **`ag-news-render:scan`** (`./Dockerfile`) | `9` (`0 CRITICAL`, `9 HIGH`) | **`0` CRITICAL, `1` HIGH** (`0` Debian OS CVEs; 1 `setuptools 70.3.0` CVE-2025-47273 upstream metadata) |
| **`deploytheagnewsclassifiertoaws-api:latest`** (`backend/Dockerfile`) | `9` (`0 CRITICAL`, `9 HIGH`) | **`0` CRITICAL, `1` HIGH** (`0` Debian OS CVEs; 1 `setuptools 70.3.0` metadata) |
| **`deploytheagnewsclassifiertoaws-worker:latest`** (`worker/Dockerfile`) | `9` (`0 CRITICAL`, `9 HIGH`) | **`0` CRITICAL, `1` HIGH** (`0` Debian OS CVEs; 1 `setuptools 70.3.0` metadata) |

---

## 3. Trivy Filesystem Misconfiguration & Secret Scan (`trivy fs`)

- **Secrets Found:** **`0`** (zero AWS access keys, passwords, or tokens committed).
- **Misconfigurations (`11` informational dev-mode items):** `AWS-0132` (`AES256` instead of KMS CMK on 3 S3 buckets), `AWS-0053`/`0054` (public ALB HTTP `:80` when `acm_certificate_arn = ""` in dev), and `AWS-0104` (HTTPS `443` outbound egress CIDR `0.0.0.0/0` required by ECS tasks reaching S3 Gateway / AWS APIs).
