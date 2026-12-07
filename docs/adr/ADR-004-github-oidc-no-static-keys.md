# ADR-004: Passwordless GitHub Actions OIDC & Browser `aws login` Instead of Static IAM Keys

- **Status:** Accepted  
- **Date:** 2026-12-05

## Context
CI/CD pipelines must authenticate to AWS to push Docker images to ECR, sync model artifacts to S3, and update ECS services, while local developers authenticate from Ubuntu to run `terraform plan`/`apply` and AWS MCP tools. Storing permanent `AKIA...` IAM user access keys violates security best practices and is incompatible with AWS New Experience human identity management.

## Decision
1. **Local Human Auth:** Authenticate exclusively via `aws login --region ap-southeast-2 --profile next-big-thing` (12-hour temporary credentials renewable up to 90 days) backed by managed `AccountFullAccessRole`.
2. **CI/CD Auth:** Use `aws-actions/configure-aws-credentials@v4` with `permissions: id-token: write` to exchange a short-lived GitHub OIDC JWT for a tightly scoped IAM deploy role (`modules/security`), enforcing repository + branch (`main`) + `prod` GitHub Environment claims and scoped `iam:PassRole` conditions.

## Consequences
- **Positive:** Zero permanent credentials stored in GitHub Secrets, `.env`, or local `~/.aws/credentials`, plus full CloudTrail attribution per workflow run.
- **Note:** Only one `aws_iam_openid_connect_provider` for `token.actions.githubusercontent.com` may exist per AWS project (`create_oidc_provider = true` in `dev`, `false` in `prod`).
