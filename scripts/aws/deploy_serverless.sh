#!/usr/bin/env bash
set -euo pipefail

# Zero-Cost AWS Serverless Deployment Script
# Deploys React SPA (S3 + CloudFront OAC) + FastAPI/ML (Lambda ZIP + Function URL)
# in the project's assigned AWS Region (ap-southeast-2) using AWS CLI profile auth.
#
# Usage:
#   AWS_PROFILE=next-big-thing ./scripts/aws/deploy_serverless.sh
# Optional env vars:
#   TF_AUTO_APPROVE=true   Skip interactive confirmation on terraform apply
#   SKIP_NPM_INSTALL=true  Skip npm ci when frontend/node_modules is already up to date

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
TF_DIR="${REPO_ROOT}/infrastructure/serverless"
PROFILE="${AWS_PROFILE:-next-big-thing}"
REGION="${AWS_REGION:-ap-southeast-2}"
GIT_SHA="$(git -C "${REPO_ROOT}" rev-parse HEAD 2>/dev/null || echo 'unknown')"

echo "[1/7] Verifying AWS authentication (profile=${PROFILE}, region=${REGION})..."
aws sts get-caller-identity --profile "${PROFILE}" >/dev/null

echo "[2/7] Building production React frontend..."
if [ "${SKIP_NPM_INSTALL:-false}" != "true" ] || [ ! -d "${REPO_ROOT}/frontend/node_modules" ]; then
  npm --prefix "${REPO_ROOT}/frontend" ci
fi
npm --prefix "${REPO_ROOT}/frontend" run build

echo "[3/9] Building slim Python 3.12 x86_64 Lambda ZIP package..."
bash "${SCRIPT_DIR}/build_lambda_zip.sh" "${REPO_ROOT}/build/ag-news-lambda.zip"

echo "[4/7] Initializing and validating Terraform in ${TF_DIR}..."
export AWS_PROFILE="${PROFILE}"
export AWS_REGION="${REGION}"
export AWS_SDK_LOAD_CONFIG=1

terraform_cmd() {
  if command -v terraform >/dev/null 2>&1; then
    CHECKPOINT_DISABLE=1 terraform -chdir="${TF_DIR}" "$@"
  else
    eval "$(aws configure export-credentials --profile "${PROFILE}" --format env)"
    docker run --rm --network host \
      -v "${REPO_ROOT}:${REPO_ROOT}" \
      -w "${TF_DIR}" \
      -e CHECKPOINT_DISABLE=1 \
      -e AWS_ACCESS_KEY_ID \
      -e AWS_SECRET_ACCESS_KEY \
      -e AWS_SESSION_TOKEN \
      -e AWS_REGION="${REGION}" \
      hashicorp/terraform:1.11 "$@"
  fi
}

if [ -d "${TF_DIR}/.terraform/providers/registry.terraform.io/hashicorp/aws" ] && [ -d "${TF_DIR}/.terraform/providers/registry.terraform.io/hashicorp/random" ]; then
  terraform_cmd init -input=false -get=false -plugin-dir="${TF_DIR}/.terraform/providers"
else
  terraform_cmd init -input=false
fi
terraform_cmd validate

APPROVE_FLAG=""
if [ "${TF_AUTO_APPROVE:-false}" = "true" ]; then
  APPROVE_FLAG="-auto-approve"
fi

echo "[5/9] Ensuring S3 deployment bucket exists and syncing Lambda ZIP if changed..."
DATA_BUCKET="$(terraform_cmd output -raw data_s3_bucket 2>/dev/null || echo '')"
if [ -z "${DATA_BUCKET}" ]; then
  terraform_cmd apply -input=false -auto-approve \
    -target=aws_s3_bucket.data \
    -target=aws_s3_bucket_policy.data \
    -var="aws_region=${REGION}"
  DATA_BUCKET="$(terraform_cmd output -raw data_s3_bucket)"
fi

LOCAL_ZIP_SHA256="$(openssl dgst -sha256 -binary "${REPO_ROOT}/build/ag-news-lambda.zip" | base64)"
REMOTE_ZIP_SHA256="$(aws s3api head-object \
  --bucket "${DATA_BUCKET}" \
  --key "deploy/ag-news-lambda.zip" \
  --region "${REGION}" \
  --profile "${PROFILE}" \
  --query 'Metadata.zipsha256' \
  --output text 2>/dev/null || echo '')"

if [ "${LOCAL_ZIP_SHA256}" != "${REMOTE_ZIP_SHA256}" ]; then
  echo "Uploading Lambda package to s3://${DATA_BUCKET}/deploy/ag-news-lambda.zip..."
  aws s3 cp "${REPO_ROOT}/build/ag-news-lambda.zip" "s3://${DATA_BUCKET}/deploy/ag-news-lambda.zip" \
    --region "${REGION}" \
    --profile "${PROFILE}" \
    --content-type "application/zip" \
    --metadata "zipsha256=${LOCAL_ZIP_SHA256}"
else
  echo "Lambda ZIP in S3 matches local SHA256 (${LOCAL_ZIP_SHA256}); skipping upload."
fi

echo "[6/9] Applying serverless AWS infrastructure..."
terraform_cmd apply -input=false ${APPROVE_FLAG} \
  -var="aws_region=${REGION}" \
  -var="git_commit=${GIT_SHA}"

PUBLIC_URL="$(terraform_cmd output -raw public_url)"
WEB_BUCKET="$(terraform_cmd output -raw web_s3_bucket)"
DIST_ID="$(terraform_cmd output -raw cloudfront_distribution_id 2>/dev/null || echo '')"
LAMBDA_FN="$(terraform_cmd output -raw lambda_function_name)"

echo "[7/9] Ensuring AWS Lambda Function URL invoke permission (--invoked-via-function-url) is attached..."
if ! aws lambda get-policy --function-name "${LAMBDA_FN}" --region "${REGION}" --profile "${PROFILE}" 2>/dev/null | grep -q "FunctionURLAllowPublicFunctionInvoke"; then
  aws lambda add-permission \
    --profile "${PROFILE}" \
    --region "${REGION}" \
    --function-name "${LAMBDA_FN}" \
    --statement-id "FunctionURLAllowPublicFunctionInvoke" \
    --action "lambda:InvokeFunction" \
    --principal "*" \
    --invoked-via-function-url >/dev/null
fi

echo "[8/9] Locking Lambda ALLOWED_ORIGINS strictly to ${PUBLIC_URL}..."
terraform_cmd apply -input=false -auto-approve \
  -var="aws_region=${REGION}" \
  -var="git_commit=${GIT_SHA}" \
  -var="allowed_origins=${PUBLIC_URL}"

if [ -n "${DIST_ID}" ] && [ "${DIST_ID}" != "null" ]; then
  echo "[9/9] Uploading compiled frontend assets to s3://${WEB_BUCKET}/ and invalidating CloudFront..."
  aws s3 sync "${REPO_ROOT}/frontend/dist/" "s3://${WEB_BUCKET}/" \
    --profile "${PROFILE}" \
    --region "${REGION}" \
    --delete \
    --exclude "index.html" \
    --cache-control "public,max-age=31536000,immutable"

  aws s3 cp "${REPO_ROOT}/frontend/dist/index.html" "s3://${WEB_BUCKET}/index.html" \
    --profile "${PROFILE}" \
    --region "${REGION}" \
    --cache-control "no-cache,no-store,must-revalidate" \
    --content-type "text/html; charset=utf-8"

  INV_ID="$(aws cloudfront create-invalidation \
    --profile "${PROFILE}" \
    --distribution-id "${DIST_ID}" \
    --paths "/*" \
    --query 'Invalidation.Id' \
    --output text)"

  aws cloudfront wait invalidation-completed \
    --profile "${PROFILE}" \
    --distribution-id "${DIST_ID}" \
    --id "${INV_ID}"
else
  echo "[9/9] CloudFront disabled (enable_cloudfront=false); frontend SPA + API served directly over HTTPS Lambda Function URL."
fi

echo "Deployment complete!"
echo "Public HTTPS URL: ${PUBLIC_URL}"
echo "API Health Check: ${PUBLIC_URL}/api/health"
