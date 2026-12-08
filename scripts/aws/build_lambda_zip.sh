#!/usr/bin/env bash
set -euo pipefail

# Build a slim AWS Lambda Python 3.12 (x86_64) ZIP package containing:
#   - runtime dependencies from backend/requirements-lambda.txt (without boto3/botocore)
#   - backend/app application modules (including lambda_handler.py)
#   - backend/models trained artifacts (vectorizer.joblib, model.joblib, metrics.json)
# Usage: ./scripts/aws/build_lambda_zip.sh [output_zip_path]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
OUT_ZIP="${1:-${REPO_ROOT}/build/ag-news-lambda.zip}"
MAX_UNZIPPED_BYTES=250000000

if ! command -v uv >/dev/null 2>&1; then
  echo "ERROR: uv is required to cross-install x86_64 Lambda wheels cleanly." >&2
  exit 1
fi

if ! command -v zip >/dev/null 2>&1; then
  echo "ERROR: zip utility is required (sudo apt-get install -y zip)." >&2
  exit 1
fi

OUT_ZIP_ABS="$(realpath -m "${OUT_ZIP}")"
mkdir -p "$(dirname "${OUT_ZIP_ABS}")"
rm -f "${OUT_ZIP_ABS}"

BUILD_STAGE="$(mktemp -d /tmp/ag-news-lambda-build-XXXXXX)"
cleanup() {
  rm -rf "${BUILD_STAGE}"
}
trap cleanup EXIT

echo "[1/4] Installing Python 3.12 manylinux x86_64 runtime wheels..."
uv pip install \
  --target "${BUILD_STAGE}" \
  --python-version 3.12 \
  --python-platform x86_64-unknown-linux-gnu \
  --only-binary=:all: \
  --link-mode=copy \
  -r "${REPO_ROOT}/backend/requirements-lambda.txt"

echo "[2/4] Stripping caches, test suites, and dist-info metadata..."
find "${BUILD_STAGE}" -type d \( -name "__pycache__" -o -name "tests" -o -name "test" -o -name "*.dist-info" \) -prune -exec rm -rf {} + 2>/dev/null || true
find "${BUILD_STAGE}" -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete 2>/dev/null || true

echo "[3/4] Copying backend application code, trained model artifacts, and frontend dist..."
cp -R "${REPO_ROOT}/backend/app" "${BUILD_STAGE}/app"
cp -R "${REPO_ROOT}/backend/models" "${BUILD_STAGE}/models"
if [ -d "${REPO_ROOT}/frontend/dist" ]; then
  mkdir -p "${BUILD_STAGE}/frontend"
  cp -R "${REPO_ROOT}/frontend/dist" "${BUILD_STAGE}/frontend/dist"
fi
find "${BUILD_STAGE}/app" -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true

UNZIPPED_BYTES="$(du -sb "${BUILD_STAGE}" | cut -f1)"
echo "Total unzipped package size: ${UNZIPPED_BYTES} bytes (AWS Lambda limit: 262144000 bytes)"
if [ "${UNZIPPED_BYTES}" -gt "${MAX_UNZIPPED_BYTES}" ]; then
  echo "ERROR: Unzipped package (${UNZIPPED_BYTES} bytes) exceeds safety threshold (${MAX_UNZIPPED_BYTES} bytes)." >&2
  exit 1
fi

echo "[4/4] Creating deployment ZIP at ${OUT_ZIP_ABS}..."
(
  cd "${BUILD_STAGE}"
  zip -qr -9 "${OUT_ZIP_ABS}" .
)

ZIP_BYTES="$(stat -c %s "${OUT_ZIP_ABS}")"
echo "Lambda ZIP built successfully: ${OUT_ZIP_ABS} (${ZIP_BYTES} bytes)"
