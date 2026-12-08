data "aws_caller_identity" "current" {}

locals {
  name_prefix          = "${var.project_name}-${var.environment}"
  lambda_function_name = "${local.name_prefix}-api"
  lambda_zip_abs       = "${path.module}/${var.lambda_zip_path}"
  lambda_zip_sha256    = fileexists(local.lambda_zip_abs) ? filebase64sha256(local.lambda_zip_abs) : ""
}

# -----------------------------------------------------------------------------
# Cost Protection Guards ($0.00 within AWS Budgets & Always-Free Alarm Tiers)
# -----------------------------------------------------------------------------

resource "aws_budgets_budget" "monthly_guard" {
  provider = aws.us_east_1

  name         = "${local.name_prefix}-monthly-zero-spend-guard"
  budget_type  = "COST"
  limit_amount = var.budget_limit_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = length(var.budget_alert_emails) > 0 ? [
      {
        comparison_operator = "GREATER_THAN"
        threshold           = 50
        notification_type   = "ACTUAL"
      },
      {
        comparison_operator = "GREATER_THAN"
        threshold           = 100
        notification_type   = "FORECASTED"
      },
    ] : []

    content {
      comparison_operator        = notification.value.comparison_operator
      threshold                  = notification.value.threshold
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value.notification_type
      subscriber_email_addresses = var.budget_alert_emails
    }
  }
}

# -----------------------------------------------------------------------------
# Origin Verification Secret (Blocks Direct .lambda-url Bypass Traffic)
# -----------------------------------------------------------------------------

resource "random_password" "origin_verify_token" {
  length  = 48
  special = false
}

# -----------------------------------------------------------------------------
# S3 Static Web Bucket (Frontend SPA Served Privately via CloudFront OAC)
# -----------------------------------------------------------------------------

resource "aws_s3_bucket" "web" {
  #checkov:skip=CKV_AWS_144:Cross-Region replication is unsupported in this AWS project experience.
  #checkov:skip=CKV_AWS_145:Uses AWS-managed AES256 encryption to avoid paid KMS CMK fees.
  #checkov:skip=CKV_AWS_18:S3 server access logging disabled to stay within strict $0 budget.
  #checkov:skip=CKV2_AWS_62:Static SPA hosting bucket does not emit S3 event notifications.
  bucket        = "${local.name_prefix}-web-${data.aws_caller_identity.current.account_id}"
  force_destroy = true

  tags = {
    Name = "${local.name_prefix}-web"
  }
}

resource "aws_s3_bucket_ownership_controls" "web" {
  bucket = aws_s3_bucket.web.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "web" {
  bucket = aws_s3_bucket.web.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "web" {
  bucket = aws_s3_bucket.web.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_versioning" "web" {
  bucket = aws_s3_bucket.web.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "web" {
  bucket = aws_s3_bucket.web.id

  rule {
    id     = "expire-noncurrent-frontend-versions"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 14
    }
  }

  rule {
    id     = "abort-incomplete-multipart-uploads"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

data "aws_iam_policy_document" "web_bucket_policy" {
  dynamic "statement" {
    for_each = var.enable_cloudfront ? [1] : []

    content {
      sid     = "AllowCloudFrontOACRead"
      effect  = "Allow"
      actions = ["s3:GetObject"]

      principals {
        type        = "Service"
        identifiers = ["cloudfront.amazonaws.com"]
      }

      resources = ["${aws_s3_bucket.web.arn}/*"]

      condition {
        test     = "StringEquals"
        variable = "AWS:SourceArn"
        values   = [aws_cloudfront_distribution.app[0].arn]
      }
    }
  }

  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    resources = [
      aws_s3_bucket.web.arn,
      "${aws_s3_bucket.web.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "web" {
  bucket = aws_s3_bucket.web.id
  policy = data.aws_iam_policy_document.web_bucket_policy.json

  depends_on = [aws_s3_bucket_public_access_block.web]
}

# -----------------------------------------------------------------------------
# S3 Lambda Artifacts & Serverless Batch State Bucket
# -----------------------------------------------------------------------------

resource "aws_s3_bucket" "data" {
  #checkov:skip=CKV_AWS_144:Cross-Region replication is unsupported in this AWS project experience.
  #checkov:skip=CKV_AWS_145:Uses AWS-managed AES256 encryption to avoid paid KMS CMK fees.
  #checkov:skip=CKV_AWS_18:S3 server access logging disabled to stay within strict $0 budget.
  #checkov:skip=CKV2_AWS_62:Serverless batch state reads/writes synchronously without S3 events.
  bucket        = "${local.name_prefix}-data-${data.aws_caller_identity.current.account_id}"
  force_destroy = true

  tags = {
    Name = "${local.name_prefix}-data"
  }
}

resource "aws_s3_bucket_ownership_controls" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket = aws_s3_bucket.data.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_versioning" "data" {
  bucket = aws_s3_bucket.data.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id

  rule {
    id     = "expire-batch-jobs-and-results"
    status = "Enabled"

    filter {
      prefix = "batch-"
    }

    expiration {
      days = 7
    }

    noncurrent_version_expiration {
      noncurrent_days = 1
    }
  }

  rule {
    id     = "expire-old-lambda-packages"
    status = "Enabled"

    filter {
      prefix = "deploy/"
    }

    noncurrent_version_expiration {
      noncurrent_days = 7
    }
  }

  rule {
    id     = "abort-incomplete-multipart-uploads"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

data "aws_iam_policy_document" "data_tls_only" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    resources = [
      aws_s3_bucket.data.arn,
      "${aws_s3_bucket.data.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "data" {
  bucket = aws_s3_bucket.data.id
  policy = data.aws_iam_policy_document.data_tls_only.json

  depends_on = [aws_s3_bucket_public_access_block.data]
}

# -----------------------------------------------------------------------------
# CloudWatch Log Group & Least-Privilege Lambda IAM Execution Role
# -----------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "lambda" {
  #checkov:skip=CKV_AWS_158:Uses default AWS-managed encryption to avoid paid KMS CMK fees.
  #checkov:skip=CKV_AWS_338:Retains logs for 7 days to stay strictly within the 5 GB Always Free log storage allowance.
  name              = "/aws/lambda/${local.lambda_function_name}"
  retention_in_days = var.log_retention_days

  tags = {
    Name = "${local.lambda_function_name}-logs"
  }
}

data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    sid     = "AllowLambdaAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "lambda_exec" {
  name               = "${local.name_prefix}-lambda-exec-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json

  tags = {
    Name = "${local.name_prefix}-lambda-exec-role"
  }
}

data "aws_iam_policy_document" "lambda_exec_policy" {
  statement {
    sid    = "AllowScopedCloudWatchLogWrites"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = ["${aws_cloudwatch_log_group.lambda.arn}:*"]
  }

  statement {
    sid    = "AllowScopedBatchStateObjects"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = [
      "${aws_s3_bucket.data.arn}/batch-jobs/*",
      "${aws_s3_bucket.data.arn}/batch-results/*",
    ]
  }

  statement {
    sid       = "AllowBucketExistenceCheckFor404"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.data.arn]
  }
}

resource "aws_iam_role_policy" "lambda_exec" {
  name   = "${local.name_prefix}-lambda-exec-policy"
  role   = aws_iam_role.lambda_exec.id
  policy = data.aws_iam_policy_document.lambda_exec_policy.json
}

# -----------------------------------------------------------------------------
# AWS Lambda Inference Function & Function URL (ap-southeast-2)
# -----------------------------------------------------------------------------

resource "aws_lambda_function" "api" {
  #checkov:skip=CKV_AWS_117:Running outside VPC avoids paid NAT Gateway ($32+/mo) and NAT/VPC endpoint charges; Lambda needs S3 API access cleanly over AWS backbone.
  #checkov:skip=CKV_AWS_116:Synchronous Function URL API has no async DLQ.
  #checkov:skip=CKV_AWS_115:Starter project concurrency quota is 10; reserving concurrency requires quota > 10.
  #checkov:skip=CKV_AWS_50:X-Ray active tracing disabled to prevent trace ingestion fees; OpenTelemetry spans are logged safely.
  #checkov:skip=CKV_AWS_173:Uses AWS-managed Lambda env var encryption to avoid paid KMS CMK fees.
  #checkov:skip=CKV_AWS_272:Code signing disabled for direct personal CI/local Terraform deployments.
  function_name = local.lambda_function_name
  description   = "AG News Intelligence FastAPI + TF-IDF/LogisticRegression serverless inference API."
  role          = aws_iam_role.lambda_exec.arn

  runtime       = "python3.12"
  architectures = ["x86_64"]
  handler       = "app.lambda_handler.handler"

  s3_bucket        = aws_s3_bucket.data.id
  s3_key           = "deploy/ag-news-lambda.zip"
  source_code_hash = local.lambda_zip_sha256

  memory_size                    = var.lambda_memory_mb
  timeout                        = var.lambda_timeout_seconds
  reserved_concurrent_executions = var.lambda_reserved_concurrency

  environment {
    variables = {
      BATCH_BACKEND       = "s3"
      ENABLE_INLINE_BATCH = "true"
      MODEL_S3_BUCKET     = aws_s3_bucket.data.id
      PREDICT_RATE_LIMIT  = var.predict_rate_limit
      ALLOWED_ORIGINS     = var.allowed_origins
      ORIGIN_VERIFY_TOKEN = var.enable_cloudfront ? random_password.origin_verify_token.result : ""
      GIT_COMMIT          = var.git_commit
      LOG_LEVEL           = "INFO"
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.lambda,
    aws_iam_role_policy.lambda_exec,
  ]

  tags = {
    Name = local.lambda_function_name
  }
}

resource "aws_lambda_function_url" "api" {
  #checkov:skip=CKV_AWS_258:Public HTTPS SPA backend; direct access uses TLS + SlowAPI rate limiting (30/min), or x-origin-verify edge lock when enable_cloudfront=true.
  function_name      = aws_lambda_function.api.function_name
  authorization_type = "NONE"
}

# -----------------------------------------------------------------------------
# Always-Free CloudWatch Alarms (Within 10 Free Alarms/Month)
# -----------------------------------------------------------------------------

resource "aws_cloudwatch_metric_alarm" "lambda_errors" {
  alarm_name          = "${local.lambda_function_name}-errors-high"
  alarm_description   = "Triggers when Lambda function errors exceed 5 over 5 minutes."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Sum"
  threshold           = 5
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.api.function_name
  }
}

resource "aws_cloudwatch_metric_alarm" "lambda_throttles" {
  alarm_name          = "${local.lambda_function_name}-throttles"
  alarm_description   = "Triggers when any Lambda invocation is throttled."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Throttles"
  namespace           = "AWS/Lambda"
  period              = 60
  statistic           = "Sum"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.api.function_name
  }
}

resource "aws_cloudwatch_metric_alarm" "lambda_invocation_spike" {
  alarm_name          = "${local.lambda_function_name}-invocation-spike"
  alarm_description   = "Free-tier spike guard when hourly Lambda invocations exceed 10,000."
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Invocations"
  namespace           = "AWS/Lambda"
  period              = 3600
  statistic           = "Sum"
  threshold           = 10000
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.api.function_name
  }
}

# -----------------------------------------------------------------------------
# Amazon CloudFront Distribution (Global HTTPS CDN: S3 SPA + Lambda /api/*)
# -----------------------------------------------------------------------------

resource "aws_cloudfront_origin_access_control" "web" {
  provider = aws.us_east_1

  name                              = "${local.name_prefix}-web-oac"
  description                       = "SigV4 OAC granting CloudFront read-only access to private S3 SPA bucket."
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_function" "spa_rewrite" {
  provider = aws.us_east_1

  name    = "${local.name_prefix}-spa-rewrite"
  runtime = "cloudfront-js-2.0"
  comment = "Rewrite extensionless SPA paths to /index.html without affecting /api/* responses."
  publish = true

  code = <<-EOF
    function handler(event) {
      var request = event.request;
      var uri = request.uri;
      if (uri !== "/" && uri.indexOf(".") === -1) {
        request.uri = "/index.html";
      }
      return request;
    }
  EOF
}

resource "aws_cloudfront_response_headers_policy" "security" {
  provider = aws.us_east_1

  name    = "${local.name_prefix}-security-headers"
  comment = "Baseline HTTP security headers for static SPA and proxied FastAPI routes."

  security_headers_config {
    content_type_options {
      override = true
    }

    frame_options {
      frame_option = "DENY"
      override     = true
    }

    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }

    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = true
      preload                    = true
      override                   = true
    }

    xss_protection {
      mode_block = true
      protection = true
      override   = true
    }
  }
}

resource "aws_cloudfront_distribution" "app" {
  provider = aws.us_east_1
  count    = var.enable_cloudfront ? 1 : 0

  #checkov:skip=CKV_AWS_310:Single S3 origin suffices for static SPA assets on a $0 budget.
  #checkov:skip=CKV_AWS_86:CloudFront access logging disabled to avoid additional S3 log storage charges.
  #checkov:skip=CKV_AWS_68:AWS WAFv2 ($5+/mo) excluded per strict $0 budget; origin-verify header + SlowAPI rate limiting enforce edge protection cleanly.
  #checkov:skip=CKV_AWS_305:Default root object is explicitly configured as index.html.
  #checkov:skip=CKV_AWS_174:Uses cloudfront_default_certificate (*.cloudfront.net) to stay $0.00 without paid Route53 zone; viewer requests still redirect HTTP->HTTPS cleanly.
  #checkov:skip=CKV2_AWS_42:Uses CloudFront default *.cloudfront.net TLS certificate so custom DNS/Route53 hosted zones ($0.50/mo) incur $0.00 cost.
  #checkov:skip=CKV2_AWS_47:AWS WAFv2 ($5+/mo base ACL + Log4j AMR) is excluded by strict $0 budget; Python FastAPI runtime contains no Log4j dependency.
  #checkov:skip=CKV_AWS_374:No geographic restrictions requested for public news demo.
  enabled             = true
  is_ipv6_enabled     = true
  comment             = "AG News Intelligence Platform (Zero-Cost S3 + Lambda Function URL)"
  default_root_object = "index.html"
  price_class         = var.cloudfront_price_class
  wait_for_deployment = true

  origin {
    domain_name              = aws_s3_bucket.web.bucket_regional_domain_name
    origin_id                = "s3-frontend"
    origin_access_control_id = aws_cloudfront_origin_access_control.web.id
  }

  origin {
    domain_name = trimsuffix(replace(aws_lambda_function_url.api.function_url, "https://", ""), "/")
    origin_id   = "lambda-api"

    custom_header {
      name  = "x-origin-verify"
      value = random_password.origin_verify_token.result
    }

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id       = "s3-frontend"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    viewer_protocol_policy = "redirect-to-https"
    compress               = true

    # Managed-CachingOptimized + explicit Terraform security response headers policy
    cache_policy_id            = "658327ea-f89d-4fab-a63d-7e88639e58f6"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.security.id

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa_rewrite.arn
    }
  }

  ordered_cache_behavior {
    path_pattern           = "/api/*"
    target_origin_id       = "lambda-api"
    allowed_methods        = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cached_methods         = ["GET", "HEAD"]
    viewer_protocol_policy = "redirect-to-https"
    compress               = true

    # Managed-CachingDisabled + Managed-AllViewerExceptHostHeader + security headers policy
    cache_policy_id            = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
    origin_request_policy_id   = "b689b0a8-53d0-40ab-baf2-68738e2966ac"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.security.id
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }

  tags = {
    Name = "${local.name_prefix}-cdn"
  }
}
