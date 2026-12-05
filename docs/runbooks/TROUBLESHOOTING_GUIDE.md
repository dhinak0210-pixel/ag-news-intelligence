# Operational Troubleshooting Guide

## 1. `aws login` Fails With Region Warning
- **Symptom:** Browser sign-in warns *"Project Next Big Thing is set up in ap-southeast-2"*.
- **Fix:** Always pass `--region ap-southeast-2 --profile next-big-thing` (or run `export AWS_PROFILE=next-big-thing`). Do not rely on `[default]` if it still points to `ap-south-1`.

## 2. Sudden `AccessDenied` on AWS Operations That Previously Worked
- **Possible Cause:** Your New AWS Experience project spend limit was reached, or a service requires activating advanced features.
- **Check:**
  1. Inspect spend status at **AWS Settings → Billing** ([settings.aws.com](https://settings.aws.com/)).
  2. Run `aws freetier get-account-plan-state --profile next-big-thing --region us-east-1`.
  3. Confirm the service is supported in the [New AWS Experience Supported Services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html) (`GuardDuty` and `IAM Identity Center` require activating advanced features).

## 3. Private-Subnet ECS Task Fails ECR Image Pull (`ResourceInitializationError`)
- **Cause:** `use_private_subnets = true` requires either `enable_interface_vpc_endpoints = true` (`ecr.api`, `ecr.dkr`, `logs`, `s3`) OR `enable_nat_gateway = true`.
- **Check:** Inspect VPC endpoints (`aws ec2 describe-vpc-endpoints --region ap-southeast-2 --profile next-big-thing`) and verify security group `vpce-sg` allows TCP `443` from `vpc_cidr`.

## 4. `POST /api/predict` Returns HTTP `429`
- **Cause:** `slowapi` enforces `PREDICT_RATE_LIMIT` (`30/minute` per client IP by default).
- **Fix:** Wait up to `Retry-After` seconds for single clients, submit large workloads via `POST /api/batch` (up to `1,000` headlines/job), or configure `PREDICT_RATE_LIMIT` appropriately for internal load tests.

## 5. Batch Job Stuck in `queued` or Moves to `failed` (DLQ)
- **Check `GET /api/metrics`:** Inspect `queue.pending`, `queue.processing`, and `queue.dlq`.
- **Local Compose:** Check worker health (`docker compose -f docker-compose.microservices.yml logs worker`). Restarting `worker` recovers pending/stale jobs cleanly.
- **AWS Mode:** Inspect CloudWatch logs `/ecs/<name_prefix>-worker` and alarm `<name_prefix>-sqs-dlq-messages`.
