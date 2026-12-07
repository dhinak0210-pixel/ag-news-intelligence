# Phase 8 Load Testing & Failure Recovery Report (`k6` + Chaos Verification)

**Execution Date:** `2026-12-05`  
**Target Stack:** Local 3-container microservices (`docker-compose.microservices.yml`: `api`, `worker`, `frontend`)  
**Observed Runtime Footprints (`docker stats --no-stream`):**
- `api`: **`114.8 MiB`** RAM
- `worker`: **`90.7 MiB`** RAM
- `frontend` (unprivileged Nginx): **`12.79 MiB`** RAM

---

## 1. Automated Unit & Integration Test Suites
- **`backend/tests` + `worker/tests` (`backend/.venv/bin/pytest -v`):** **`51 passed, 0 failed`** (`24` API/SPA tests, `20` batch & OpenTelemetry tests, `7` worker retry/idempotency/DLQ/SQS mock tests).
- **`ml/tests` (`ml/.venv/bin/pytest -v`):** **`12 passed, 0 failed`**.
- **Frontend (`npm --prefix frontend run lint && npm --prefix frontend run build`):** Exit **`0`**.

---

## 2. Observed `k6` Performance & Load Results (`grafana/k6:latest` against `http://api:8000`)

*(Note: For concurrency/latency benchmarking, `api` ran with `PREDICT_RATE_LIMIT=100000/minute`, then was restored cleanly to default `30/minute`. Separate default verification confirmed the `30/minute` rate limiter triggers HTTP `429` cleanly after 30 requests.)*

| Scenario | VUs / Profile | Duration | Total HTTP Requests | Throughput (RPS) | Error Rate | Mean Latency | p95 Latency | Max Latency | Checks Passed |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`load_normal.js`** | `5` constant VUs | `20.1s` | `980` | `48.65/s` | **`0.00%`** | `2.23 ms` | **`3.75 ms`** | `12.14 ms` | `1960 / 1960` (`100%`) |
| **`load_high.js`** | Ramp `15 → 30` VUs | `40.1s` | `6,324` | `157.73/s` | **`0.00%`** | `5.56 ms` | **`10.17 ms`** | `69.44 ms` | `12648 / 12648` (`100%`) |
| **`load_spike.js`** | Spike `5 → 50 → 5` VUs | `30.0s` | `11,408` | `379.87/s` | **`0.00%`** | `30.41 ms` | **`78.08 ms`** | `119.76 ms` | `11408 / 11408` (`100%`) |
| **`load_soak.js`** | `8` VUs mixed `/predict` + `/batch` | `25.2s` | `1,052` | `41.82/s` | **`0.00%`** | `8.20 ms` | **`33.51 ms`** | `87.86 ms` | `1148 / 1148` (`100%`) |

All scenarios cleared the **`< 300 ms` p95 latency** and **`< 1%` error rate** engineering targets with zero failed checks across **19,764** live requests. *(Note: Local loopback container runs exclude internet/ALB network hops; live AWS ECS benchmarks should be re-measured once `dev` is deployed.)*

---

## 3. Observed Failure Recovery, Scale Batch & DLQ Results (`scripts/reliability/test_failure_recovery.sh`)

| Test Scenario | Observed Result |
| :--- | :--- |
| **Reverse Proxy (`frontend` Nginx → `api`)** | `GET /healthz` → `200 ok`; `GET /api/health` via port `8080` → `200` (`model_loaded: true`) |
| **Invalid Input Handling** | `POST /api/predict` with `< 5` char headline → HTTP `422` JSON validation error |
| **Batch Idempotency Replay** | First `POST /api/batch` (`job_id`) → HTTP `202`; duplicate `job_id` → HTTP `200` (`idempotent_replay: true`) |
| **Worker Crash / Restart Chaos Recovery** | Stopped `worker` container → submitted `crash-recovery-*` (`status: "queued"`) → restarted `worker` → **recovered & completed (`2/2` predictions) in `4s` with zero data loss** |
| **Malformed / Poison Message DLQ Routing** | Injected malformed queue message (`headlines: 12345`) → worker caught `TypeError`, marked job `status: "failed"`, and routed message to `dlq/` (`queue.dlq = 1`) |
| **1,000-Headline Batch End-to-End** | `batch-1000-1796481772` (`1,000` headlines) processed by `worker` from queued (`14:42:52.65Z`) to `completed` (`14:42:53.13Z`, **`~0.48s`**; `250` per class across all 4 categories) |
