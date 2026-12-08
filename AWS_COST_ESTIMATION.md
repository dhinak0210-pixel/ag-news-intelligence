# AWS Cost Estimation & Budget Verification

**AWS Project:** `319698060219` (`Next Big Thing`)  
**Selected Region:** `ap-southeast-2` (Sydney)  
**Target Budget:** `$0.00 / ₹0` additional out-of-pocket spend  
**Live Verified Cost (Cost Explorer `2026-12-01` – `2026-12-09`):** **`$0.00` net spend** (`-0.0000000009 USD`, `139.856823 USD` promotional/free credits remaining on `PAID / ACTIVE` account plan).

---

## 1. Architecture Services Evaluated Before Selecting (`Phase 3`)

Every service mentioned for AWS deployment was checked against your live AWS project (`319698060219`), SCP restrictions, and current Sydney (`ap-southeast-2`) pricing:

| AWS Service | Evaluated Role | Est. Monthly Cost (After Credits) | Selected? | Reason & Findings |
| :--- | :--- | :--- | :--- | :--- |
| **AWS App Runner** | Managed container web app | `$25–$40+/mo` (minimum 1 provisioned vCPU/memory instance) | **No** | **SCP-denied** (`p-kocg9vpn` blocks `apprunner:ListServices`) + AWS announced App Runner EOL/sunset (`2026-04-30`). |
| **AWS ECS Fargate (+ ALB)** | Container API/Worker + Load Balancer | `$29.80–$67.76/mo` (`$18.40` ALB + `$10.80` 0.25 vCPU + PrivateLink ENIs) | **No** | Not Always Free; fixed hourly ALB + Fargate charges continue even at zero traffic. Kept in [`infrastructure/environments/`](infrastructure/environments/) as optional future enterprise scaling. |
| **Amazon EC2 (`t4g/t3.micro`)** | Single-VM Docker host | `$13.31–$15.21/mo` post-credit (`~$7.60` instance + `~$3.65` EIP + `~$2` EBS) | **No** | Consumes credits faster and stops fitting `$0` once credits expire; requires OS patching/TLS setup. |
| **AWS Amplify Hosting** | Static SPA CDN hosting | `~$0.35/mo` post-credit (free tier builds/bandwidth have monthly limits) | **No** | Cannot host Python `scikit-learn` backend API; unnecessary when Lambda Function URL serves SPA + API together over HTTPS. |
| **Amazon ECR** | Private container image registry | `~$0.10/GB-mo` after `500 MB` 12-mo free tier | **No** | Skipped (`$0.00`) because our slim ZIP package (`57.99 MB` zipped / `188.9 MB` unzipped) fits well below Lambda's `262.1 MB` ZIP limit without container images. |
| **Amazon CloudFront** | Global HTTPS CDN (`1 TB/mo` Always Free) | `$0.00/mo` (up to `1 TB` egress + `10M` HTTP/S requests) | **Deferred (`enable_cloudfront = false`)** | `cloudfront:CreateDistribution` returned `AccessDenied: account must be verified before you can add new CloudFront resources`. Ready in Terraform whenever verified. |
| **AWS Lambda (ZIP + Function URL)** | FastAPI API + ML model + bundled SPA | **`$0.00/mo`** within Always Free (`1M` req + `400,000` GB-s) | **YES** | Scales to zero when idle (`$0.00`), free managed HTTPS URL, Always Free allowance does NOT expire after 12 months. |
| **Amazon S3 (`ap-southeast-2`)** | Lambda deploy ZIP (`58 MB`) + 7-day batch state | `~$0.00` during credits / **`~$0.002–$0.004/mo`** post-credit | **YES** | `58 MB` S3 Standard = `0.055 GB × $0.025/GB = $0.0014/mo` + `< $0.003` PUT/GET (`< $0.01/mo` if credits expire); covered `100%` (`$0.00`) by your `$139.86 USD` credits today. |

---

## 2. Detailed Monthly Usage & Free Allowance Breakdown (Deployed Stack)

| Component | AWS Allowance Used | Expected Traffic Estimate | Cost While Credits Active | Est. Cost After Credits Expire |
| :--- | :--- | :--- | :--- | :--- |
| **AWS Lambda Compute (`1024 MB`, `python3.12`)** | **1,000,000 requests/mo + 400,000 GB-sec/mo Always Free** | e.g., `20,000` requests/mo (~`150 GB-sec` at `~6ms` warm / `1.5s` cold = `0.04%` of Always Free!) | **$0.00** | **$0.00** (Always Free never expires) |
| **Lambda Function URL** | Included in Lambda request pricing | Same as above | **$0.00** | **$0.00** |
| **Amazon S3 (`ag-news-classifier-prod-data-319698060219`)** | Paid tier on `PAID` plan (~`$0.025/GB-mo` Sydney, `$0.005/1k PUT`, `$0.0004/1k GET`) | `0.055 GB` ZIP + `~5 KB` ephemeral batch JSONs (auto-expired in 7 days) + `~1,000` requests/mo | **$0.00** (covered by `$139.86` credits) | **`~$0.002–$0.004/mo`** (`< $0.05/year`) |
| **Amazon S3 (`ag-news-classifier-prod-web-319698060219`)** | `0` objects stored | Placeholder for CloudFront | **$0.00** | **$0.00** |
| **CloudWatch Logs (`/aws/lambda/...`)** | **5 GB/mo ingestion & archive Always Free** | ~`20 MB/mo` structured JSON logs (`7`-day retention) = `0.4%` of Always Free | **$0.00** | **$0.00** |
| **CloudWatch Metric Alarms (`3` alarms)** | **10 standard alarms Always Free** | `3 / 10` alarms used (`Errors`, `Throttles`, `Invocations`) | **$0.00** | **$0.00** |
| **AWS Budgets (`1` cost budget)** | **2 free budgets/mo** | `1 / 2` budgets used (`$1.00/mo` guard) | **$0.00** | **$0.00** |
| **Total Estimated Monthly Out-of-Pocket** | — | — | **$0.00 USD / ₹0** | **< `$0.01/mo` (~`₹0.85/mo` max post-credit)** |

---

## 3. What Happens When Promotional Credits Expire (~`2027-06-05`)?

1. **Compute, Function URL, Logs & Alarms (`$0.00/mo`):** AWS Lambda (`1M requests + 400,000 GB-s/month`), CloudWatch Logs (`5 GB/month`), CloudWatch Standard Alarms (`10/month`), and AWS Budgets (`2/month`) are **Always Free** — they stay free even after promotional credits expire.
2. **S3 Tiny Storage (`< $0.01/mo`):** Because your account plan is `PAID` (`$139.86` credits remaining), once credits expire around 6 months from account creation (`2026-12-05`), storing the single `55.3 MiB` Lambda ZIP in S3 costs approximately **`$0.0014/month` (`~₹0.12/month`)**, plus negligible `$0.0004–$0.002` for batch job JSON writes.
3. **Zero Hidden NAT / VPC / ALB / KMS / Log Bloat Costs:**
   - **No NAT Gateway** (`$32.40+/mo` saved)
   - **No ALB** (`$18.40+/mo` saved)
   - **No VPC Interface Endpoints** (`$28+/mo` saved)
   - **No Customer-Managed KMS Keys** (`$1/mo/key` saved; using free `AES256` bucket encryption)
   - **No WAFv2 ACL** (`$5+/mo` saved; using FastAPI SlowAPI `30/min` rate limiting)
   - **7-day lifecycle expiration** on `batch-jobs/` and `batch-results/` + **7-day log retention** prevent unbounded storage growth.
4. If you ever want **zero residual S3 storage pennies** after testing, run the single cleanup command in [`ROLLBACK_GUIDE.md`](ROLLBACK_GUIDE.md) (`terraform destroy`) to delete the S3 ZIP and batch buckets immediately.

---

## 4. Live Account Verification Snapshot (`2026-12-08`)

- **`aws freetier get-account-plan-state --region us-east-1`:**
  - `accountPlanType`: `"PAID"`
  - `accountPlanStatus`: `"ACTIVE"`
  - `accountPlanRemainingCredits`: **`139.856823 USD`**
- **`aws ce get-cost-and-usage` (`2026-12-01` to `2026-12-09`):**
  - `UnblendedCost`: `-0.0000000009 USD`
  - `NetUnblendedCost`: **`-0.0000000009 USD` (`$0.00`)**
- **`aws budgets describe-budgets`:**
  - `ag-news-classifier-prod-monthly-zero-spend-guard`: Limit **`$1.00 USD`**, `ActualSpend: $0.0`, `HEALTHY`.
