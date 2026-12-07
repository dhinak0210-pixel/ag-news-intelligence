#!/usr/bin/env bash
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.microservices.yml}"
NETWORK_NAME="${NETWORK_NAME:-$(docker compose -f "${COMPOSE_FILE}" ps --format '{{.Name}}' | head -n 1 | xargs -r docker inspect --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}')}"

if [ -z "${NETWORK_NAME}" ]; then
  echo "Error: Microservices stack must be running before executing reliability checks." >&2
  exit 1
fi

curl_net() {
  docker run --rm --network "${NETWORK_NAME}" curlimages/curl:8.11.1 -sS "$@"
}

echo "=== 1. Health & Nginx Reverse Proxy Check ==="
curl_net -f http://api:8000/api/health
echo ""
curl_net -f http://frontend:8080/healthz
echo ""
curl_net -f http://frontend:8080/api/health
echo ""

echo "=== 2. Single Prediction + Validation Errors (422) ==="
curl_net -f -X POST http://api:8000/api/predict \
  -H "Content-Type: application/json" \
  -d '{"headline":"NASA launches deep space telescope to probe distant exoplanets"}'
echo ""
BAD_STATUS=$(docker run --rm --network "${NETWORK_NAME}" curlimages/curl:8.11.1 -s -o /dev/null -w "%{http_code}" \
  -X POST http://api:8000/api/predict -H "Content-Type: application/json" -d '{"headline":"hi"}')
echo "Short headline HTTP status: ${BAD_STATUS}"
[ "${BAD_STATUS}" = "422" ]

echo "=== 3. Batch Submit, Idempotency Replay & Worker Processing ==="
JOB_ID="reliability-batch-$(date +%s)"
SUBMIT_CODE=$(docker run --rm --network "${NETWORK_NAME}" curlimages/curl:8.11.1 -s -o /dev/null -w "%{http_code}" \
  -X POST http://api:8000/api/batch -H "Content-Type: application/json" \
  -d "{\"job_id\":\"${JOB_ID}\",\"headlines\":[\"Wall Street stocks rally on Federal Reserve rate outlook\",\"Barcelona wins thrilling football semifinal in stoppage time\"]}")
echo "First submit HTTP code: ${SUBMIT_CODE}"
[ "${SUBMIT_CODE}" = "202" ]

REPLAY_CODE=$(docker run --rm --network "${NETWORK_NAME}" curlimages/curl:8.11.1 -s -o /dev/null -w "%{http_code}" \
  -X POST http://api:8000/api/batch -H "Content-Type: application/json" \
  -d "{\"job_id\":\"${JOB_ID}\",\"headlines\":[\"Wall Street stocks rally on Federal Reserve rate outlook\",\"Barcelona wins thrilling football semifinal in stoppage time\"]}")
echo "Idempotent replay HTTP code: ${REPLAY_CODE}"
[ "${REPLAY_CODE}" = "200" ]

for _ in $(seq 1 20); do
  STATUS_JSON=$(curl_net -f "http://api:8000/api/batch/${JOB_ID}")
  if echo "${STATUS_JSON}" | grep -q '"status":"completed"'; then
    echo "Batch completed: ${STATUS_JSON}"
    break
  fi
  sleep 0.5
done

echo "=== 4. Chaos Test: Worker Stop -> Queued -> Worker Restart -> Recovery ==="
docker compose -f "${COMPOSE_FILE}" stop worker
CRASH_JOB="crash-recovery-$(date +%s)"
START_TS=$(date +%s)
curl_net -f -X POST http://api:8000/api/batch -H "Content-Type: application/json" \
  -d "{\"job_id\":\"${CRASH_JOB}\",\"headlines\":[\"United Nations delegates sign climate treaty in Geneva\",\"Semiconductor startup unveils low-power AI inference accelerator\"]}"
echo ""
QUEUED_JSON=$(curl_net -f "http://api:8000/api/batch/${CRASH_JOB}")
echo "While worker down: ${QUEUED_JSON}"
echo "${QUEUED_JSON}" | grep -q '"status":"queued"'

docker compose -f "${COMPOSE_FILE}" start worker
for _ in $(seq 1 30); do
  REC_JSON=$(curl_net -f "http://api:8000/api/batch/${CRASH_JOB}")
  if echo "${REC_JSON}" | grep -q '"status":"completed"'; then
    END_TS=$(date +%s)
    echo "Recovered in $((END_TS - START_TS))s: ${REC_JSON}"
    break
  fi
  sleep 0.5
done

echo "=== 5. Malformed Queue Message & Dead-Letter Queue Verification ==="
POISON_JOB="poison-dlq-$(date +%s)"
API_CONTAINER=$(docker compose -f "${COMPOSE_FILE}" ps -q api)
docker exec -i "${API_CONTAINER}" python - <<EOF
import json
from pathlib import Path
qdir = Path("/data/batch")
(qdir / "jobs" / "${POISON_JOB}.json").write_text(json.dumps({
    "job_id": "${POISON_JOB}",
    "status": "queued",
    "total_headlines": 1,
    "processed_count": 0,
    "attempts": 0,
    "created_at": "2026-12-05T00:00:00Z",
    "updated_at": "2026-12-05T00:00:00Z",
    "error": None,
    "category_counts": {},
    "results": []
}))
(qdir / "pending" / "${POISON_JOB}.json").write_text(json.dumps({
    "job_id": "${POISON_JOB}",
    "attempt": 1,
    "headlines": 12345
}))
EOF

for _ in $(seq 1 30); do
  POISON_JSON=$(curl_net -f "http://api:8000/api/batch/${POISON_JOB}")
  if echo "${POISON_JSON}" | grep -q '"status":"failed"'; then
    echo "Poisoned job moved to DLQ cleanly: ${POISON_JSON}"
    break
  fi
  sleep 0.5
done

echo "=== 6. Live Metrics Endpoint ==="
curl_net -f http://api:8000/api/metrics
echo ""
