# Production Test Report (Live AWS Deployment)

**Tested Production URL:** `https://plwqa44szdeugppkjy62abk75q0jihsp.lambda-url.ap-southeast-2.on.aws`  
**AWS Region:** `ap-southeast-2` (Sydney)  
**Test Execution Date:** `2026-12-08`  
**Model Artifact Verified:** `v1.0.0` (`TfidfVectorizer + LogisticRegression`, `120,000` train / `7,600` test samples, accuracy `0.913289`)

> Every result below reflects commands, HTTP calls, CloudWatch log queries, and Chrome DevTools browser actions **actually executed against the live AWS environment** after deployment.

---

## 1. Live HTTP API & Security Functional Matrix (`curl` + AWS CLI)

| Test Case | Request / Action | Expected | Observed Actual Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Website HTML Load** | `GET /` | `200`, valid HTML, security headers | `HTTP/2 200`, `1,200 B` `text/html`, `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy` | **PASS** |
| **Frontend JS/CSS Bundles** | `GET /assets/index-irEhC63N.js`, `GET /assets/index-DLyJ8ns6.css` | `200` with JS/CSS MIME types | `200 text/javascript` (`312,535 B`), `200 text/css` (`43,456 B`) | **PASS** |
| **SPA Route Fallback** | `GET /classifier` | `200` serving SPA | `HTTP/2 200` | **PASS** |
| **API Health & Metrics** | `GET /api/health` | `200`, `model_loaded: true` | `HTTP/2 200`, `status: "healthy"`, `model_version: "1.0.0"`, `accuracy: 0.913289`, `macro_f1: 0.913144`, `git_commit: "3c9f7f9d6a05276cfa76edc6e7c01ecf91e80701"` | **PASS** |
| **World News Prediction** | `"United Nations Security Council convenes emergency talks in Geneva"` | `200`, `World` | `200`, `predicted_category: "World"`, confidence **`0.963724`** | **PASS** |
| **Sports News Prediction** | `"Manchester United wins Premier League match after late penalty goal"` | `200`, `Sports` | `200`, `predicted_category: "Sports"`, confidence **`0.996742`** | **PASS** |
| **Business News Prediction** | `"Federal Reserve raises interest rates amid Wall Street inflation report"` | `200`, `Business` | `200`, `predicted_category: "Business"`, confidence **`0.983768`** | **PASS** |
| **Sci/Tech Prediction** | `"NASA launches Mars rover equipped with quantum imaging spectrometer"` | `200`, `Sci/Tech` | `200`, `predicted_category: "Sci/Tech"`, confidence **`0.986761`** | **PASS** |
| **Empty Input Validation** | `POST /api/predict` (`""` and `{}`) | `422` validation error | Both returned `HTTP 422` JSON validation details | **PASS** |
| **Short / Invalid Input** | `POST /api/predict` (`"hi"`) | `422` (`min_length=5`) | `HTTP 422` (`String should have at least 5 characters`) | **PASS** |
| **Overlong Input (`> 500`)** | `POST /api/predict` (`630` chars) | `422` (`max_length=500`) | `HTTP 422` (`String should have at most 500 characters`) | **PASS** |
| **Malformed JSON Body** | `POST /api/predict` (`{bad-json`) | `422` decode error | `HTTP 422` (`JSON decode error`) | **PASS** |
| **Missing API Route (`404`)** | `GET /api/does-not-exist` | `404` JSON | `HTTP 404` (`{"detail":"Not Found"}`) | **PASS** |
| **Missing Batch Job (`404`)** | `GET /api/batch/nonexistent-job-999` | `404` JSON (after adding scoped `s3:ListBucket` IAM) | Initially returned `500` due to S3 `AccessDenied` without `s3:ListBucket`; fixed IAM policy & re-tested → **`HTTP 404`** (`Batch job 'nonexistent-job-999' not found.`) | **PASS** |
| **S3 Durable Batch Submit + Get + Replay** | `POST /api/batch` (`job_id: "aws-prod-verify-01"`), `GET`, duplicate `POST` | `202 completed`, `200` results, `200 idempotent_replay: true` | `202` (`status: "completed"`), `GET` `200` (`World 0.9304`, `Sci/Tech 0.9946`), replay `200` (`idempotent_replay: true`), confirmed objects in S3 `batch-jobs/` & `batch-results/` | **PASS** |
| **CORS Preflight (Allowed)** | `OPTIONS /api/predict` (`Origin: https://plwqa44szdeugppkjy62abk75q0jihsp.lambda-url.ap-southeast-2.on.aws`) | `200`, matching `Access-Control-Allow-Origin` | `HTTP/2 200`, `access-control-allow-origin: https://plwqa44szdeugppkjy62abk75q0jihsp.lambda-url.ap-southeast-2.on.aws` | **PASS** |
| **CORS Preflight (Blocked)** | `OPTIONS /api/predict` (`Origin: https://evil.example.com`) | `400`, no `Access-Control-Allow-Origin` | `HTTP/2 400`, no `Access-Control-Allow-Origin` header | **PASS** |
| **Per-IP Rate Limit (`30/min`)** | `35` rapid sequential `POST /api/predict` requests | First `30` return `200`, `31–35` return `429` | Exact result: **`1..30: 200`, `31..35: 429`**, CloudWatch logged `ratelimit 30 per 1 minute (...) exceeded` | **PASS** |
| **Service Restart Persistence** | Updated Lambda env (`ALLOWED_ORIGINS`) forcing new cold Lambda container; checked `/api/health` & prior browser job `job-c0fe73241a7f4d7f` | New container loads model cleanly & still serves previous S3 batch job | `/api/health` returned `200 healthy` AND `GET /api/batch/job-c0fe73241a7f4d7f` returned **`200 completed` with all 8 rows intact** | **PASS** |

---

## 2. Live Browser UI Verification (`Chrome DevTools MCP`)

Verified in real headless Chrome at desktop and emulated mobile (`375x812`):
- **Initial Load & Health Banner:** Rendered `Model Online`, `Accuracy: 91.3%`, `Macro F1: 91.3%`, `Model: TF-IDF + Logistic Regression`, `Version: v1.0.0`; `GET /`, `/assets/*`, `/favicon.svg`, `/api/health` all returned `200` with `0` console errors and `0` failed requests.
- **Single Headline Tab:**
  - `"NASA launches new Mars rover equipped with quantum spectrometer"` → **`Sci/Tech`** (`98.8%`)
  - `"Manchester United wins Premier League championship after dramatic goal"` → **`Sports`** (`99.7%`)
  - Saved entries cleanly in Recent History (`2/15`).
- **Batch Queue Tab (`Load Sample Batch` — 8 headlines):**
  - Submitted job `job-c0fe73241a7f4d7f` (`POST /api/batch` → `202 completed`), fetched `GET /api/batch/job-c0fe73241a7f4d7f` (`200`), rendered `Completed` (`8 / 8 headlines`), Category Summary (`World: 2`, `Sports: 2`, `Business: 1`, `Sci/Tech: 3`), and all 8 classified rows.
- **Observability Tab:** Rendered latency metrics (`P50: 0.6 ms`, `P95: 1.5–7.8 ms`, `0.00%` error rate), `Category Distribution`, and S3 batch backend card (`s3`).
  *(Note: During extended 5s desktop auto-polling, two transient `net::ERR_NAME_NOT_RESOLVED` DNS glitches from the local host environment occurred on `GET /api/metrics` causing 1 console log before auto-recovering cleanly; desktop flows through Batch submission and the full mobile test recorded **0 console errors** and **0 failed network requests**.)*
- **Mobile Viewport (`375x812`):** `scrollWidth === 375` across all 3 tabs (`0` horizontal overflow, `0` clipped controls), and submitted mobile batch job `job-0c7cdff70ccd4bd7` cleanly with `0` console/network errors.

---

## 3. CloudWatch Logs, Lambda Performance & Cost Verification

- **Warm Request Speed (after `lifespan="off"` preload optimization in [`lambda_handler.py`](backend/app/lambda_handler.py)):**
  - `POST /api/predict` (`200 Sci/Tech`): application `duration_ms: 2.693 ms`, Lambda `Duration: 5.36 ms`, **`Billed Duration: 6 ms`**, `Max Memory Used: 272 MB` (`1024 MB` configured).
  - `POST /api/predict` (`429` rate limit): `duration_ms: 1.476 ms`, **`Billed Duration: 4 ms`**, `Max Memory Used: 272 MB`.
  - Structured JSON logs verified in CloudWatch Logs (`/aws/lambda/ag-news-classifier-prod-api`, `7`-day retention) with `trace_id`, `status_code`, `duration_ms`, and `category`.
- **CloudWatch Alarms (`ap-southeast-2`):** All `3` alarms (`errors-high`, `throttles`, `invocation-spike`) report **`OK`**.
- **AWS Budget & Spend (`2026-12-08`):** `ag-news-classifier-prod-monthly-zero-spend-guard` (`$1.00 USD`) reports **`HEALTHY`**, `ActualSpend: $0.0`, Cost Explorer `NetUnblendedCost: -0.0000000009 USD`, remaining credits **`139.856823 USD`**.
