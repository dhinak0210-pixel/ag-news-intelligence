#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

echo "=== 1. Terraform Format & Validate (1.11.4) ==="
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "${ROOT_DIR}/infrastructure:/tf" -w /tf \
  hashicorp/terraform:1.11 fmt -check -recursive

for stack in bootstrap/terraform-state environments/dev environments/prod; do
  docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "${ROOT_DIR}/infrastructure:/tf" -w "/tf/${stack}" \
    hashicorp/terraform:1.11 init -backend=false -no-color >/dev/null
  docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "${ROOT_DIR}/infrastructure:/tf" -w "/tf/${stack}" \
    hashicorp/terraform:1.11 validate -json
done

echo "=== 2. Checkov IaC Scan ==="
docker run --rm -v "${ROOT_DIR}/infrastructure:/tf" bridgecrew/checkov:3 \
  -d /tf --framework terraform --compact --quiet

echo "=== 3. Trivy Filesystem Scan (CRITICAL/HIGH) ==="
docker run --rm -v trivy_cache:/root/.cache/ -v "${ROOT_DIR}:/work:ro" aquasec/trivy:latest fs \
  --scanners vuln,misconfig,secret --severity CRITICAL,HIGH --ignore-unfixed \
  --skip-dirs backend/.venv --skip-dirs ml/.venv --skip-dirs frontend/node_modules /work
