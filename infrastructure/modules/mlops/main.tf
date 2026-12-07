# -----------------------------------------------------------------------------
# MLOps Orchestration Module: Step Functions Retraining Pipeline
# -----------------------------------------------------------------------------
# AWS New Experience Compatibility (ap-southeast-2):
#   - AWS Step Functions (Standard Workflows), ECS RunTask, EventBridge, and
#     CloudWatch Logs are supported in ap-southeast-2.
#   - Idle Cost: $0.00/hour while no retraining execution is running (billed only
#     per Step Functions state transition and Fargate task duration during runs).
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
# CloudWatch Logs & Dedicated Least-Privilege Retraining Task Role
# -----------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "retrain" {
  #checkov:skip=CKV_AWS_158:Uses default CloudWatch Logs encryption to avoid paid KMS CMK fees in dev/sandbox.
  #checkov:skip=CKV_AWS_338:Retention period configurable (7d dev / 30d prod) for CloudWatch cost control.
  name              = "/ecs/${var.name_prefix}-retrain"
  retention_in_days = var.log_retention_days

  tags = {
    Name = "${var.name_prefix}-retrain-logs"
  }
}

resource "aws_cloudwatch_log_group" "sfn" {
  #checkov:skip=CKV_AWS_158:Uses default CloudWatch Logs encryption to avoid paid KMS CMK fees in dev/sandbox.
  #checkov:skip=CKV_AWS_338:Retention period configurable (7d dev / 30d prod) for CloudWatch cost control.
  name              = "/aws/vendedlogs/states/${var.name_prefix}-retraining"
  retention_in_days = var.log_retention_days

  tags = {
    Name = "${var.name_prefix}-sfn-retraining-logs"
  }
}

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

resource "aws_iam_role" "retrain_task" {
  name               = "${var.name_prefix}-retrain-task-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume_role.json

  tags = {
    Name = "${var.name_prefix}-retrain-task-role"
  }
}

data "aws_iam_policy_document" "retrain_task" {
  statement {
    sid       = "ListModelAndDataBucket"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [var.s3_model_bucket_arn]
  }

  statement {
    sid    = "ReadDatasetsAndCurrentModels"
    effect = "Allow"
    actions = [
      "s3:GetObject",
    ]
    resources = [
      "${var.s3_model_bucket_arn}/datasets/*",
      "${var.s3_model_bucket_arn}/releases/*",
    ]
  }

  statement {
    sid    = "ManageCandidateAndPromotedArtifacts"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = [
      "${var.s3_model_bucket_arn}/candidates/*",
      "${var.s3_model_bucket_arn}/models/*",
      "${var.s3_model_bucket_arn}/drift-reports/*",
    ]
  }

  statement {
    sid       = "PublishRetrainingMetrics"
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

resource "aws_iam_role_policy" "retrain_task" {
  name   = "${var.name_prefix}-retrain-task-policy"
  role   = aws_iam_role.retrain_task.id
  policy = data.aws_iam_policy_document.retrain_task.json
}

# -----------------------------------------------------------------------------
# ECS Fargate Retraining Task Definition ($0/mo when not executing)
# -----------------------------------------------------------------------------

resource "aws_ecs_task_definition" "retrain" {
  family                   = "${var.name_prefix}-retrain"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = tostring(var.retrain_cpu)
  memory                   = tostring(var.retrain_memory)
  execution_role_arn       = var.ecs_task_execution_role_arn
  task_role_arn            = aws_iam_role.retrain_task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  volume {
    name = "tmp"
  }

  container_definitions = jsonencode([
    {
      name                   = "init-tmp"
      image                  = "${var.ecr_repository_url}:${var.retrain_image_tag}"
      essential              = false
      user                   = "0"
      readonlyRootFilesystem = true
      command                = ["sh", "-c", "chmod 1777 /tmp"]
      mountPoints = [
        {
          sourceVolume  = "tmp"
          containerPath = "/tmp"
          readOnly      = false
        }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.retrain.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "retrain-init"
        }
      }
    },
    {
      name                   = "retrain"
      image                  = "${var.ecr_repository_url}:${var.retrain_image_tag}"
      essential              = true
      stopTimeout            = 120
      readonlyRootFilesystem = true
      dependsOn = [
        {
          containerName = "init-tmp"
          condition     = "SUCCESS"
        }
      ]
      command = var.retrain_command
      mountPoints = [
        {
          sourceVolume  = "tmp"
          containerPath = "/tmp"
          readOnly      = false
        }
      ]

      environment = [
        {
          name  = "PYTHONUNBUFFERED"
          value = "1"
        },
        {
          name  = "AWS_REGION"
          value = var.aws_region
        },
        {
          name  = "MODEL_S3_BUCKET"
          value = var.s3_model_bucket_name
        },
        {
          name  = "DRIFT_THRESHOLD"
          value = tostring(var.drift_threshold)
        }
      ]

      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.retrain.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "retrain"
        }
      }
    }
  ])

  tags = {
    Name = "${var.name_prefix}-retrain-task"
  }
}

# -----------------------------------------------------------------------------
# Step Functions Scoped Execution Role & State Machine
# -----------------------------------------------------------------------------

data "aws_iam_policy_document" "sfn_assume_role" {
  statement {
    sid     = "AllowStepFunctionsAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_iam_role" "sfn" {
  name               = "${var.name_prefix}-sfn-retraining-role"
  assume_role_policy = data.aws_iam_policy_document.sfn_assume_role.json

  tags = {
    Name = "${var.name_prefix}-sfn-retraining-role"
  }
}

data "aws_iam_policy_document" "sfn" {
  statement {
    sid     = "RunRetrainingTaskDefinition"
    effect  = "Allow"
    actions = ["ecs:RunTask"]
    resources = [
      aws_ecs_task_definition.retrain.arn,
      "${aws_ecs_task_definition.retrain.arn_without_revision}:*",
    ]
  }

  statement {
    sid    = "ManageRetrainingECSTasks"
    effect = "Allow"
    actions = [
      "ecs:StopTask",
      "ecs:DescribeTasks",
    ]
    resources = [
      "arn:aws:ecs:${var.aws_region}:${var.account_id}:task/${var.ecs_cluster_name}/*",
    ]
  }

  statement {
    sid     = "PassRetrainingTaskRoles"
    effect  = "Allow"
    actions = ["iam:PassRole"]
    resources = [
      var.ecs_task_execution_role_arn,
      aws_iam_role.retrain_task.arn,
    ]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com"]
    }
  }

  statement {
    sid    = "StepFunctionsECSSyncEventsRule"
    effect = "Allow"
    actions = [
      "events:PutTargets",
      "events:PutRule",
      "events:DescribeRule",
    ]
    resources = [
      "arn:aws:events:${var.aws_region}:${var.account_id}:rule/StepFunctionsGetEventsForECSTaskRule",
    ]
  }

  statement {
    sid    = "StepFunctionsCloudWatchLogsDelivery"
    effect = "Allow"
    actions = [
      "logs:CreateLogDelivery",
      "logs:GetLogDelivery",
      "logs:UpdateLogDelivery",
      "logs:DeleteLogDelivery",
      "logs:ListLogDeliveries",
      "logs:PutResourcePolicy",
      "logs:DescribeResourcePolicies",
      "logs:DescribeLogGroups",
    ]
    resources = ["*"]
  }

  statement {
    sid    = "StepFunctionsXRayTracing"
    effect = "Allow"
    actions = [
      "xray:PutTraceSegments",
      "xray:PutTelemetryRecords",
      "xray:GetSamplingRules",
      "xray:GetSamplingTargets",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "sfn" {
  name   = "${var.name_prefix}-sfn-retraining-policy"
  role   = aws_iam_role.sfn.id
  policy = data.aws_iam_policy_document.sfn.json
}

resource "aws_sfn_state_machine" "retraining" {
  name     = "${var.name_prefix}-retraining"
  role_arn = aws_iam_role.sfn.arn
  type     = "STANDARD"

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.sfn.arn}:*"
    include_execution_data = true
    level                  = "ALL"
  }

  tracing_configuration {
    enabled = var.enable_xray_tracing
  }

  definition = jsonencode({
    Comment = "AG News MLOps retraining pipeline: TrainCandidateModel -> EvaluateHoldoutAndCheckDrift -> PromotionGate"
    StartAt = "TrainCandidateModel"
    States = {
      TrainCandidateModel = {
        Type     = "Task"
        Resource = "arn:aws:states:::ecs:runTask.sync"
        Parameters = {
          LaunchType     = "FARGATE"
          Cluster        = var.ecs_cluster_arn
          TaskDefinition = aws_ecs_task_definition.retrain.arn
          NetworkConfiguration = {
            AwsvpcConfiguration = {
              Subnets        = var.subnet_ids
              SecurityGroups = [var.ecs_worker_security_group_id]
              AssignPublicIp = var.use_private_subnets ? "DISABLED" : "ENABLED"
            }
          }
          Overrides = {
            ContainerOverrides = [
              {
                Name    = "retrain"
                Command = ["python", "-m", "ml.training.train"]
                Environment = [
                  {
                    Name  = "ML_STAGE"
                    Value = "train"
                  },
                  {
                    Name      = "EXECUTION_ID"
                    "Value.$" = "$$.Execution.Id"
                  }
                ]
              }
            ]
          }
        }
        ResultPath = "$.trainResult"
        Retry = [
          {
            ErrorEquals     = ["States.TaskFailed", "ECS.AmazonECSException"]
            IntervalSeconds = 30
            MaxAttempts     = 2
            BackoffRate     = 2.0
          }
        ]
        Catch = [
          {
            ErrorEquals = ["States.ALL"]
            ResultPath  = "$.error"
            Next        = "PipelineFailed"
          }
        ]
        Next = "EvaluateHoldoutAndCheckDrift"
      }

      EvaluateHoldoutAndCheckDrift = {
        Type     = "Task"
        Resource = "arn:aws:states:::ecs:runTask.sync"
        Parameters = {
          LaunchType     = "FARGATE"
          Cluster        = var.ecs_cluster_arn
          TaskDefinition = aws_ecs_task_definition.retrain.arn
          NetworkConfiguration = {
            AwsvpcConfiguration = {
              Subnets        = var.subnet_ids
              SecurityGroups = [var.ecs_worker_security_group_id]
              AssignPublicIp = var.use_private_subnets ? "DISABLED" : "ENABLED"
            }
          }
          Overrides = {
            ContainerOverrides = [
              {
                Name    = "retrain"
                Command = ["python", "-m", "ml.evaluation.evaluate"]
                Environment = [
                  {
                    Name  = "ML_STAGE"
                    Value = "evaluate"
                  },
                  {
                    Name      = "EXECUTION_ID"
                    "Value.$" = "$$.Execution.Id"
                  }
                ]
              }
            ]
          }
        }
        ResultPath = "$.evalResult"
        Retry = [
          {
            ErrorEquals     = ["States.TaskFailed", "ECS.AmazonECSException"]
            IntervalSeconds = 30
            MaxAttempts     = 1
            BackoffRate     = 2.0
          }
        ]
        Catch = [
          {
            ErrorEquals = ["States.ALL"]
            ResultPath  = "$.error"
            Next        = "PipelineFailed"
          }
        ]
        Next = "PromotionGate"
      }

      PromotionGate = {
        Type = "Choice"
        Choices = [
          {
            And = [
              {
                Variable  = "$.auto_promote"
                IsPresent = true
              },
              {
                Variable      = "$.auto_promote"
                BooleanEquals = false
              }
            ]
            Next = "HoldoutGateRejected"
          },
          {
            Variable      = "$.evalResult.Containers[0].ExitCode"
            NumericEquals = 0
            Next          = "PromoteCandidateModel"
          }
        ]
        Default = "HoldoutGateRejected"
      }

      PromoteCandidateModel = {
        Type     = "Task"
        Resource = "arn:aws:states:::ecs:runTask.sync"
        Parameters = {
          LaunchType     = "FARGATE"
          Cluster        = var.ecs_cluster_arn
          TaskDefinition = aws_ecs_task_definition.retrain.arn
          NetworkConfiguration = {
            AwsvpcConfiguration = {
              Subnets        = var.subnet_ids
              SecurityGroups = [var.ecs_worker_security_group_id]
              AssignPublicIp = var.use_private_subnets ? "DISABLED" : "ENABLED"
            }
          }
          Overrides = {
            ContainerOverrides = [
              {
                Name    = "retrain"
                Command = ["python", "-m", "ml.registry.promote"]
                Environment = [
                  {
                    Name  = "ML_STAGE"
                    Value = "promote"
                  },
                  {
                    Name      = "EXECUTION_ID"
                    "Value.$" = "$$.Execution.Id"
                  }
                ]
              }
            ]
          }
        }
        ResultPath = "$.promoteResult"
        Catch = [
          {
            ErrorEquals = ["States.ALL"]
            ResultPath  = "$.error"
            Next        = "PipelineFailed"
          }
        ]
        Next = "RetrainingSucceeded"
      }

      RetrainingSucceeded = {
        Type = "Succeed"
      }

      HoldoutGateRejected = {
        Type = "Succeed"
      }

      PipelineFailed = {
        Type  = "Fail"
        Error = "RetrainingPipelineFailed"
        Cause = "AG News Step Functions retraining pipeline failed during train, evaluation, or promotion."
      }
    }
  })

  depends_on = [aws_iam_role_policy.sfn]

  tags = {
    Name = "${var.name_prefix}-retraining"
  }
}

# -----------------------------------------------------------------------------
# Optional Weekly EventBridge Schedule (Disabled by Default)
# -----------------------------------------------------------------------------

data "aws_iam_policy_document" "eventbridge_assume_role" {
  count = var.enable_scheduled_retraining ? 1 : 0

  statement {
    sid     = "AllowEventBridgeAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "eventbridge_sfn" {
  count = var.enable_scheduled_retraining ? 1 : 0

  name               = "${var.name_prefix}-eb-retrain-role"
  assume_role_policy = data.aws_iam_policy_document.eventbridge_assume_role[0].json

  tags = {
    Name = "${var.name_prefix}-eb-retrain-role"
  }
}

data "aws_iam_policy_document" "eventbridge_sfn" {
  count = var.enable_scheduled_retraining ? 1 : 0

  statement {
    sid       = "StartRetrainingStateMachine"
    effect    = "Allow"
    actions   = ["states:StartExecution"]
    resources = [aws_sfn_state_machine.retraining.arn]
  }
}

resource "aws_iam_role_policy" "eventbridge_sfn" {
  count = var.enable_scheduled_retraining ? 1 : 0

  name   = "${var.name_prefix}-eb-retrain-policy"
  role   = aws_iam_role.eventbridge_sfn[0].id
  policy = data.aws_iam_policy_document.eventbridge_sfn[0].json
}

resource "aws_cloudwatch_event_rule" "weekly_retrain" {
  count = var.enable_scheduled_retraining ? 1 : 0

  name                = "${var.name_prefix}-weekly-retraining"
  description         = "Weekly scheduled trigger for the AG News Step Functions retraining pipeline."
  schedule_expression = var.retraining_schedule_expression

  tags = {
    Name = "${var.name_prefix}-weekly-retraining"
  }
}

resource "aws_cloudwatch_event_target" "weekly_retrain" {
  count = var.enable_scheduled_retraining ? 1 : 0

  rule      = aws_cloudwatch_event_rule.weekly_retrain[0].name
  target_id = "TriggerRetrainingStateMachine"
  arn       = aws_sfn_state_machine.retraining.arn
  role_arn  = aws_iam_role.eventbridge_sfn[0].arn

  input = jsonencode({
    trigger      = "weekly-schedule"
    auto_promote = true
  })
}
