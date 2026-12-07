# -----------------------------------------------------------------------------
# Security Module: Least-Privilege Security Groups, ECS IAM Roles & GitHub OIDC
# -----------------------------------------------------------------------------
# Cost Note: Security groups, IAM roles, and OIDC identity providers incur $0.00/mo.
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
# Security Groups
# -----------------------------------------------------------------------------

resource "aws_security_group" "alb" {
  #checkov:skip=CKV2_AWS_5:Attached cross-module to aws_lb.app in modules/load-balancer (static single-module graph check cannot trace module outputs).
  name        = "${var.name_prefix}-alb-sg"
  description = "Allow public HTTP/HTTPS ingress to ALB and forward strictly to ECS tasks."
  vpc_id      = var.vpc_id

  tags = {
    Name = "${var.name_prefix}-alb-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "alb_http" {
  #checkov:skip=CKV_AWS_260:Public ALB HTTP ingress on port 80 is intentional (redirects to 443 when ACM cert is configured, or serves dev preview when no domain is attached).
  for_each = toset(var.alb_ingress_cidrs)

  security_group_id = aws_security_group.alb.id
  description       = "Allow inbound HTTP (80) from ${each.key}."
  cidr_ipv4         = each.key
  from_port         = 80
  to_port           = 80
  ip_protocol       = "tcp"
}

resource "aws_vpc_security_group_ingress_rule" "alb_https" {
  for_each = var.enable_https ? toset(var.alb_ingress_cidrs) : toset([])

  security_group_id = aws_security_group.alb.id
  description       = "Allow inbound HTTPS (443) from ${each.key}."
  cidr_ipv4         = each.key
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "alb_to_ecs" {
  security_group_id            = aws_security_group.alb.id
  description                  = "Forward requests strictly to ECS API tasks on container_port."
  referenced_security_group_id = aws_security_group.ecs_tasks.id
  from_port                    = var.container_port
  to_port                      = var.container_port
  ip_protocol                  = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "alb_to_frontend" {
  count = var.enable_split_frontend_service ? 1 : 0

  security_group_id            = aws_security_group.alb.id
  description                  = "Forward requests strictly to split frontend ECS tasks on frontend_port."
  referenced_security_group_id = aws_security_group.ecs_tasks.id
  from_port                    = var.frontend_port
  to_port                      = var.frontend_port
  ip_protocol                  = "tcp"
}

resource "aws_security_group" "ecs_tasks" {
  #checkov:skip=CKV2_AWS_5:Attached cross-module to aws_ecs_service.app in modules/compute.
  name        = "${var.name_prefix}-ecs-tasks-sg"
  description = "Allow API ingress solely from ALB security group; HTTPS/DNS egress only."
  vpc_id      = var.vpc_id

  tags = {
    Name = "${var.name_prefix}-ecs-tasks-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "ecs_from_alb" {
  security_group_id            = aws_security_group.ecs_tasks.id
  description                  = "Allow inbound container_port traffic exclusively from ALB."
  referenced_security_group_id = aws_security_group.alb.id
  from_port                    = var.container_port
  to_port                      = var.container_port
  ip_protocol                  = "tcp"
}

resource "aws_vpc_security_group_ingress_rule" "ecs_frontend_from_alb" {
  count = var.enable_split_frontend_service ? 1 : 0

  security_group_id            = aws_security_group.ecs_tasks.id
  description                  = "Allow inbound frontend_port traffic exclusively from ALB when split frontend service is enabled."
  referenced_security_group_id = aws_security_group.alb.id
  from_port                    = var.frontend_port
  to_port                      = var.frontend_port
  ip_protocol                  = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "ecs_https_outbound" {
  security_group_id = aws_security_group.ecs_tasks.id
  description       = "Allow HTTPS (443) outbound to ECR, S3 Gateway, SQS, and CloudWatch."
  cidr_ipv4         = "0.0.0.0/0"
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "ecs_dns_udp" {
  security_group_id = aws_security_group.ecs_tasks.id
  description       = "Allow VPC DNS UDP queries."
  cidr_ipv4         = var.vpc_cidr
  from_port         = 53
  to_port           = 53
  ip_protocol       = "udp"
}

resource "aws_vpc_security_group_egress_rule" "ecs_dns_tcp" {
  security_group_id = aws_security_group.ecs_tasks.id
  description       = "Allow VPC DNS TCP queries."
  cidr_ipv4         = var.vpc_cidr
  from_port         = 53
  to_port           = 53
  ip_protocol       = "tcp"
}

resource "aws_security_group" "ecs_worker" {
  #checkov:skip=CKV2_AWS_5:Attached cross-module to ECS worker service (modules/compute) and Step Functions RunTask (modules/mlops).
  name        = "${var.name_prefix}-ecs-worker-sg"
  description = "No inbound listeners; HTTPS/DNS egress only for SQS batch workers."
  vpc_id      = var.vpc_id

  tags = {
    Name = "${var.name_prefix}-ecs-worker-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_egress_rule" "worker_https_outbound" {
  security_group_id = aws_security_group.ecs_worker.id
  description       = "Allow HTTPS (443) outbound to SQS, S3 Gateway, ECR, and CloudWatch."
  cidr_ipv4         = "0.0.0.0/0"
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "worker_dns_udp" {
  security_group_id = aws_security_group.ecs_worker.id
  description       = "Allow VPC DNS UDP queries."
  cidr_ipv4         = var.vpc_cidr
  from_port         = 53
  to_port           = 53
  ip_protocol       = "udp"
}

# -----------------------------------------------------------------------------
# ECS Execution Role & Runtime Task Role
# -----------------------------------------------------------------------------

data "aws_iam_policy_document" "ecs_tasks_assume_role" {
  statement {
    sid     = "AllowECSTasksAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ecs_task_execution" {
  name               = "${var.name_prefix}-ecs-execution-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume_role.json

  tags = {
    Name = "${var.name_prefix}-ecs-execution-role"
  }
}

resource "aws_iam_role_policy_attachment" "ecs_task_execution" {
  role       = aws_iam_role.ecs_task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role" "ecs_task" {
  name               = "${var.name_prefix}-ecs-task-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume_role.json

  tags = {
    Name = "${var.name_prefix}-ecs-task-role"
  }
}

data "aws_iam_policy_document" "ecs_task_runtime" {
  statement {
    sid       = "ListModelAndDataBucket"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [var.s3_bucket_arn]
  }

  statement {
    sid       = "ReadModelArtifacts"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${var.s3_bucket_arn}/models/*", "${var.s3_bucket_arn}/releases/*", "${var.s3_bucket_arn}/datasets/*"]
  }

  statement {
    sid       = "WriteBatchResults"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${var.s3_bucket_arn}/batch-jobs/*", "${var.s3_bucket_arn}/batch-results/*"]
  }

  statement {
    sid    = "SQSAsyncInferenceAccess"
    effect = "Allow"
    actions = [
      "sqs:SendMessage",
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ChangeMessageVisibility",
    ]
    resources = [
      var.sqs_queue_arn,
      var.sqs_dlq_arn,
    ]
  }

  statement {
    sid       = "CloudWatchPutCustomMetrics"
    effect    = "Allow"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = [var.cloudwatch_metric_namespace]
    }
  }
}

resource "aws_iam_role_policy" "ecs_task_runtime" {
  name   = "${var.name_prefix}-ecs-task-runtime"
  role   = aws_iam_role.ecs_task.id
  policy = data.aws_iam_policy_document.ecs_task_runtime.json
}

# -----------------------------------------------------------------------------
# GitHub Actions OIDC Provider & Scoped Deploy Role (Zero Permanent Keys)
# -----------------------------------------------------------------------------

resource "aws_iam_openid_connect_provider" "github" {
  count = var.create_oidc_provider ? 1 : 0

  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
  thumbprint_list = [
    "6938fd4d98bab03faadb97b34396831e3780aea1",
    "1c58a3a8518e8759bf075b76b750d4f2df264fcd",
  ]

  tags = {
    Name = "${var.name_prefix}-github-oidc"
  }
}

locals {
  resolved_oidc_provider_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : (
    var.oidc_provider_arn != "" ? var.oidc_provider_arn : "arn:aws:iam::${var.account_id}:oidc-provider/token.actions.githubusercontent.com"
  )

  resolved_sub_patterns = length(var.allowed_sub_patterns) > 0 ? var.allowed_sub_patterns : [
    "repo:${var.github_repository}:*"
  ]
}

data "aws_iam_policy_document" "github_assume_role" {
  statement {
    sid     = "AllowGitHubActionsOIDC"
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [local.resolved_oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = local.resolved_sub_patterns
    }
  }
}

resource "aws_iam_role" "github_deploy" {
  name               = "${var.name_prefix}-github-deploy-role"
  assume_role_policy = data.aws_iam_policy_document.github_assume_role.json

  tags = {
    Name = "${var.name_prefix}-github-deploy-role"
  }
}

data "aws_iam_policy_document" "github_deploy" {
  statement {
    sid       = "ECRAuthToken"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid    = "ECRPushPull"
    effect = "Allow"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:GetDownloadUrlForLayer",
      "ecr:BatchGetImage",
      "ecr:CompleteLayerUpload",
      "ecr:InitiateLayerUpload",
      "ecr:PutImage",
      "ecr:UploadLayerPart",
      "ecr:DescribeImages",
      "ecr:DescribeRepositories",
    ]
    resources = var.ecr_repository_arns
  }

  statement {
    sid       = "S3ListArtifactBucket"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [var.s3_bucket_arn]
  }

  statement {
    sid       = "S3UploadModelArtifacts"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${var.s3_bucket_arn}/*"]
  }

  statement {
    sid    = "ECSRegisterAndDescribeTaskDefinition"
    effect = "Allow"
    actions = [
      "ecs:DescribeTaskDefinition",
      "ecs:RegisterTaskDefinition",
    ]
    resources = ["*"]
  }

  statement {
    sid    = "ECSUpdateAndInspectServices"
    effect = "Allow"
    actions = [
      "ecs:DescribeServices",
      "ecs:UpdateService",
      "ecs:DescribeTasks",
      "ecs:ListTasks",
    ]
    resources = [
      "arn:aws:ecs:${var.aws_region}:${var.account_id}:service/${var.name_prefix}-cluster/*",
      "arn:aws:ecs:${var.aws_region}:${var.account_id}:task/${var.name_prefix}-cluster/*",
    ]
  }

  statement {
    sid    = "ELBReadOnlyDiscoveryForSmokeTests"
    effect = "Allow"
    actions = [
      "elasticloadbalancing:DescribeLoadBalancers",
      "elasticloadbalancing:DescribeTargetGroups",
    ]
    resources = ["*"]
  }

  statement {
    sid     = "PassECSTaskRoles"
    effect  = "Allow"
    actions = ["iam:PassRole"]
    resources = [
      aws_iam_role.ecs_task_execution.arn,
      aws_iam_role.ecs_task.arn,
    ]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "github_deploy" {
  name   = "${var.name_prefix}-github-deploy-policy"
  role   = aws_iam_role.github_deploy.id
  policy = data.aws_iam_policy_document.github_deploy.json
}

# -----------------------------------------------------------------------------
# Opt-In Regional AWS WAFv2 Web ACL (ap-southeast-2 ALB Protection)
# -----------------------------------------------------------------------------

resource "aws_wafv2_web_acl" "alb" {
  count = var.enable_waf ? 1 : 0

  name        = "${var.name_prefix}-alb-waf"
  description = "Regional AWS WAFv2 Web ACL protecting ALB in ${var.aws_region}."
  scope       = "REGIONAL"

  default_action {
    allow {}
  }

  rule {
    name     = "AWSManagedRulesCommonRuleSet"
    priority = 10

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesCommonRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name_prefix}-waf-common"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "AWSManagedRulesKnownBadInputsRuleSet"
    priority = 20

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesKnownBadInputsRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name_prefix}-waf-bad-inputs"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "IPRateLimit"
    priority = 30

    action {
      block {}
    }

    statement {
      rate_based_statement {
        limit                 = var.waf_rate_limit
        evaluation_window_sec = 300
        aggregate_key_type    = "IP"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name_prefix}-waf-rate-limit"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${var.name_prefix}-alb-waf"
    sampled_requests_enabled   = true
  }

  tags = {
    Name = "${var.name_prefix}-alb-waf"
  }
}

resource "aws_cloudwatch_log_group" "waf" {
  #checkov:skip=CKV_AWS_158:Uses default CloudWatch Logs encryption to avoid paid KMS CMK fees in dev/sandbox.
  #checkov:skip=CKV_AWS_338:Retention period configurable (7d dev / 30d prod) for CloudWatch cost control.
  count = var.enable_waf ? 1 : 0

  name              = "aws-waf-logs-${var.name_prefix}"
  retention_in_days = var.log_retention_days

  tags = {
    Name = "aws-waf-logs-${var.name_prefix}"
  }
}

data "aws_iam_policy_document" "waf_log_delivery" {
  count = var.enable_waf ? 1 : 0

  statement {
    sid    = "AllowWAFLogsDelivery"
    effect = "Allow"

    principals {
      type        = "Service"
      identifiers = ["delivery.logs.amazonaws.com"]
    }

    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.waf[0].arn}:*"]

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:logs:${var.aws_region}:${var.account_id}:*"]
    }
  }
}

resource "aws_cloudwatch_log_resource_policy" "waf" {
  count = var.enable_waf ? 1 : 0

  policy_name     = "${var.name_prefix}-waf-logs-policy"
  policy_document = data.aws_iam_policy_document.waf_log_delivery[0].json
}

resource "aws_wafv2_web_acl_logging_configuration" "alb" {
  count = var.enable_waf ? 1 : 0

  log_destination_configs = [aws_cloudwatch_log_group.waf[0].arn]
  resource_arn            = aws_wafv2_web_acl.alb[0].arn

  depends_on = [aws_cloudwatch_log_resource_policy.waf]
}

# -----------------------------------------------------------------------------
# Opt-In AWS Secrets Manager Secret & Execution Role Read Policy
# -----------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "app" {
  #checkov:skip=CKV2_AWS_57:Automatic secret rotation lambda omitted until downstream managed credentials require rotation.
  count = var.enable_secrets_manager ? 1 : 0

  name                    = "${var.name_prefix}/app-config"
  description             = "Opt-in runtime secret configuration for ${var.name_prefix} ECS tasks."
  recovery_window_in_days = var.secrets_recovery_window_in_days

  tags = {
    Name = "${var.name_prefix}-app-config"
  }
}

data "aws_iam_policy_document" "ecs_execution_secrets" {
  count = var.enable_secrets_manager ? 1 : 0

  statement {
    sid       = "ReadAppSecretsFromSecretsManager"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.app[0].arn]
  }
}

resource "aws_iam_role_policy" "ecs_execution_secrets" {
  count = var.enable_secrets_manager ? 1 : 0

  name   = "${var.name_prefix}-ecs-execution-secrets"
  role   = aws_iam_role.ecs_task_execution.id
  policy = data.aws_iam_policy_document.ecs_execution_secrets[0].json
}

# -----------------------------------------------------------------------------
# Opt-In Single-Region AWS CloudTrail (AWS New Experience Compliant)
# -----------------------------------------------------------------------------
# Strictly single-Region (is_multi_region_trail = false and
# include_global_service_events = false) to comply with AWS New Experience
# regional isolation in ap-southeast-2.
# -----------------------------------------------------------------------------

locals {
  cloudtrail_name = "${var.name_prefix}-trail"
  cloudtrail_arn  = "arn:aws:cloudtrail:${var.aws_region}:${var.account_id}:trail/${local.cloudtrail_name}"
}

resource "aws_s3_bucket" "cloudtrail" {
  #checkov:skip=CKV_AWS_144:Cross-Region replication is unsupported in the New AWS Experience.
  #checkov:skip=CKV_AWS_145:Uses AWS-managed AES256 SSE with bucket keys to avoid paid KMS CMK fees.
  #checkov:skip=CKV_AWS_18:Access logging omitted on CloudTrail destination bucket to prevent recursive logging charges.
  #checkov:skip=CKV2_AWS_62:Event notifications unnecessary on CloudTrail audit archive bucket.
  count = var.enable_cloudtrail ? 1 : 0

  bucket        = "${var.name_prefix}-cloudtrail-${var.account_id}"
  force_destroy = var.cloudtrail_force_destroy

  tags = {
    Name    = "${var.name_prefix}-cloudtrail"
    Purpose = "SingleRegionAuditTrail"
  }
}

resource "aws_s3_bucket_versioning" "cloudtrail" {
  count = var.enable_cloudtrail ? 1 : 0

  bucket = aws_s3_bucket.cloudtrail[0].id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "cloudtrail" {
  count = var.enable_cloudtrail ? 1 : 0

  bucket = aws_s3_bucket.cloudtrail[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "cloudtrail" {
  count = var.enable_cloudtrail ? 1 : 0

  bucket = aws_s3_bucket.cloudtrail[0].id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "cloudtrail" {
  count = var.enable_cloudtrail ? 1 : 0

  bucket = aws_s3_bucket.cloudtrail[0].id

  rule {
    id     = "expire-cloudtrail-logs"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    expiration {
      days = var.cloudtrail_retention_days
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }
}

data "aws_iam_policy_document" "cloudtrail_bucket" {
  count = var.enable_cloudtrail ? 1 : 0

  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    resources = [
      aws_s3_bucket.cloudtrail[0].arn,
      "${aws_s3_bucket.cloudtrail[0].arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  statement {
    sid     = "AWSCloudTrailAclCheck"
    effect  = "Allow"
    actions = ["s3:GetBucketAcl"]

    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }

    resources = [aws_s3_bucket.cloudtrail[0].arn]

    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = [local.cloudtrail_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }

  statement {
    sid     = "AWSCloudTrailWrite"
    effect  = "Allow"
    actions = ["s3:PutObject"]

    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }

    resources = ["${aws_s3_bucket.cloudtrail[0].arn}/AWSLogs/${var.account_id}/*"]

    condition {
      test     = "StringEquals"
      variable = "s3:x-amz-acl"
      values   = ["bucket-owner-full-control"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = [local.cloudtrail_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_s3_bucket_policy" "cloudtrail" {
  count = var.enable_cloudtrail ? 1 : 0

  bucket = aws_s3_bucket.cloudtrail[0].id
  policy = data.aws_iam_policy_document.cloudtrail_bucket[0].json
}

resource "aws_cloudtrail" "main" {
  #checkov:skip=CKV2_AWS_10:CloudWatch Logs trail streaming kept optional to minimize CloudWatch log ingestion fees unless enabled.
  count = var.enable_cloudtrail ? 1 : 0

  name                          = local.cloudtrail_name
  s3_bucket_name                = aws_s3_bucket.cloudtrail[0].id
  is_multi_region_trail         = false
  include_global_service_events = false
  enable_log_file_validation    = true
  enable_logging                = true

  depends_on = [aws_s3_bucket_policy.cloudtrail]

  tags = {
    Name = local.cloudtrail_name
  }
}

# -----------------------------------------------------------------------------
# Opt-In Amazon GuardDuty Detector (Disabled by Default)
# -----------------------------------------------------------------------------
# WARNING: Amazon GuardDuty is UNSUPPORTED in the New AWS Experience
# ("Sign up for AWS (new)") unless you explicitly activate advanced AWS
# features in AWS Settings (https://settings.aws.com/). Keep
# enable_guardduty = false unless advanced AWS features are activated.
# -----------------------------------------------------------------------------

resource "aws_guardduty_detector" "main" {
  #checkov:skip=CKV2_AWS_3:GuardDuty is unsupported in the New AWS Experience unless advanced AWS features are explicitly activated in AWS Settings.
  count = var.enable_guardduty ? 1 : 0

  enable                       = true
  finding_publishing_frequency = "SIX_HOURS"

  tags = {
    Name = "${var.name_prefix}-guardduty"
  }
}
