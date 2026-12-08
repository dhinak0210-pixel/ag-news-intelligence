# Rollback & Clean Teardown Guide (Ubuntu Linux)

This guide gives you simple, reversible steps to **roll back** a bad release OR **completely delete** every AWS resource created for AG News Intelligence Platform so `$0.00` remains `$0.00`.

> Always verify [`AWS Settings`](https://settings.aws.com/) or run `aws ce get-cost-and-usage` after tearing down resources to confirm zero ongoing usage.

---

## Option 1: Instant Code Rollback (Keep Live Endpoint Running)

Because `ag-news-classifier-prod-data-319698060219` has **S3 Versioning enabled**, every prior Lambda deployment ZIP is preserved for 7 days.

### Roll back via S3 Version ID (Fastest — under 15 seconds)

```bash
# 1. Authenticate if your session expired
aws login --region ap-southeast-2 --profile next-big-thing

# 2. List previous versions of deploy/ag-news-lambda.zip
aws s3api list-object-versions \
  --bucket ag-news-classifier-prod-data-319698060219 \
  --prefix deploy/ag-news-lambda.zip \
  --region ap-southeast-2 \
  --profile next-big-thing \
  --query 'Versions[].{VersionId:VersionId,LastModified:LastModified,Size:Size,IsLatest:IsLatest}' \
  --output table

# 3. Deploy a specific previous S3Version (replace <PREVIOUS_VERSION_ID>)
aws lambda update-function-code \
  --function-name ag-news-classifier-prod-api \
  --s3-bucket ag-news-classifier-prod-data-319698060219 \
  --s3-key deploy/ag-news-lambda.zip \
  --s3-object-version "<PREVIOUS_VERSION_ID>" \
  --region ap-southeast-2 \
  --profile next-big-thing

# 4. Verify live health immediately
curl -sS https://plwqa44szdeugppkjy62abk75q0jihsp.lambda-url.ap-southeast-2.on.aws/api/health
```

### Roll back via Git + Re-deploy Script

```bash
git log --oneline -n 5
git checkout <GOOD_COMMIT_SHA>
AWS_PROFILE=next-big-thing AWS_REGION=ap-southeast-2 TF_AUTO_APPROVE=true SKIP_NPM_INSTALL=true ./scripts/aws/deploy_serverless.sh
```

*(Meanwhile, your Render fallback at `https://ag-news-intelligence.onrender.com/` remains unaffected and online.)*

---

## Option 2: Emergency Traffic Kill Switch (Without Deleting Resources)

If you want to stop all public traffic to AWS immediately while keeping S3/logs intact:

```bash
aws lambda delete-function-url-config \
  --function-name ag-news-classifier-prod-api \
  --region ap-southeast-2 \
  --profile next-big-thing
```

*(Re-run `deploy_serverless.sh` whenever you want to recreate a Function URL.)*

---

## Option 3: Complete Teardown of All Created AWS Resources (`terraform destroy`)

Only run this when you want to **permanently delete** the AWS Lambda, Function URL, S3 buckets (both `web` and `data`, configured with `force_destroy = true`), CloudWatch Log Group & alarms, IAM role, CloudFront helpers, and the AWS Budget guard.

```bash
# 1. Authenticate AWS CLI
aws login --region ap-southeast-2 --profile next-big-thing

# 2. Export temporary STS credentials cleanly for the Terraform Docker container
eval "$(aws configure export-credentials --profile next-big-thing --format env)"

# 3. Run Terraform destroy in infrastructure/serverless
TF_DIR="$(pwd)/infrastructure/serverless"
docker run --rm --network host \
  -v "$(pwd):$(pwd)" \
  -w "${TF_DIR}" \
  -e CHECKPOINT_DISABLE=1 \
  -e AWS_ACCESS_KEY_ID \
  -e AWS_SECRET_ACCESS_KEY \
  -e AWS_SESSION_TOKEN \
  -e AWS_REGION=ap-southeast-2 \
  hashicorp/terraform:1.11 destroy \
  -var="aws_region=ap-southeast-2"
```

*(Review Terraform's list of resources carefully and type `yes` when prompted.)*

### Verify Everything Is Removed (`0` Remaining Resources)

```bash
aws lambda list-functions --region ap-southeast-2 --profile next-big-thing
aws s3 ls --profile next-big-thing
aws cloudwatch describe-alarms --region ap-southeast-2 --profile next-big-thing
aws budgets describe-budgets --account-id 319698060219 --profile next-big-thing
```
