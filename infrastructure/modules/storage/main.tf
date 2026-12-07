# -----------------------------------------------------------------------------
# Storage Module: Versioned S3 Artifacts/Data Bucket & SQS Queues
# -----------------------------------------------------------------------------
# Estimated Monthly Cost (ap-southeast-2):
#   - S3 Standard Storage: ~$0.025/GB-mo (<$0.05/mo for AG News artifacts)
#   - SQS Standard + DLQ: $0.00/mo within 1M free requests/month
# -----------------------------------------------------------------------------

terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

# -----------------------------------------------------------------------------
# S3 Bucket (Models, Datasets & Batch Prediction Results)
# -----------------------------------------------------------------------------

resource "aws_s3_bucket" "artifacts" {
  #checkov:skip=CKV_AWS_144:Cross-Region replication is unsupported in the New AWS Experience.
  #checkov:skip=CKV_AWS_145:Uses AWS-managed AES256 SSE with bucket keys to avoid paid KMS CMK fees.
  #checkov:skip=CKV_AWS_18:S3 server access logging disabled by default to avoid extra log bucket storage charges.
  #checkov:skip=CKV2_AWS_62:S3 event notifications added later in Phase 4 Step Functions automation when enabled.
  bucket = "${var.name_prefix}-models-${var.account_id}"

  tags = {
    Name = "${var.name_prefix}-models"
  }
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "artifacts_tls_only" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    resources = [
      aws_s3_bucket.artifacts.arn,
      "${aws_s3_bucket.artifacts.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  policy = data.aws_iam_policy_document.artifacts_tls_only.json
}

resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    id     = "expire-noncurrent-artifacts"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    noncurrent_version_expiration {
      noncurrent_days = 90
    }
  }

  rule {
    id     = "expire-batch-results"
    status = "Enabled"

    filter {
      prefix = "batch-results/"
    }

    expiration {
      days = var.batch_results_retention_days
    }
  }
}

# -----------------------------------------------------------------------------
# SQS Async Inference Queue & Dead-Letter Queue (DLQ)
# -----------------------------------------------------------------------------

resource "aws_sqs_queue" "dlq" {
  name                      = "${var.name_prefix}-inference-dlq"
  sqs_managed_sse_enabled   = true
  message_retention_seconds = 1209600 # 14 days

  tags = {
    Name = "${var.name_prefix}-inference-dlq"
  }
}

resource "aws_sqs_queue" "inference" {
  name                       = "${var.name_prefix}-inference-queue"
  sqs_managed_sse_enabled    = true
  visibility_timeout_seconds = 60
  receive_wait_time_seconds  = 10

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 3
  })

  tags = {
    Name = "${var.name_prefix}-inference-queue"
  }
}

resource "aws_sqs_queue_redrive_allow_policy" "dlq" {
  queue_url = aws_sqs_queue.dlq.id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.inference.arn]
  })
}
