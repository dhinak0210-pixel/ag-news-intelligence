# -----------------------------------------------------------------------------
# Compute Module: ECS Fargate Cluster, Task Definitions, Services & Auto Scaling
# -----------------------------------------------------------------------------
# Estimated Monthly Cost (ap-southeast-2, 1 task 24x7):
#   - dev  (256 CPU = 0.25 vCPU, 512 MiB = 0.5 GB): ~$11/mo ($0 when desired_count = 0)
#   - prod (512 CPU = 0.50 vCPU, 1024 MiB = 1.0 GB): ~$22/mo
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

locals {
  resolved_batch_backend = var.batch_backend != "" ? var.batch_backend : (var.sqs_queue_url != "" ? "aws" : "local")

  resolved_sqs_queue_name = var.sqs_queue_name != "" ? var.sqs_queue_name : (
    var.sqs_queue_url != "" ? element(split("/", var.sqs_queue_url), length(split("/", var.sqs_queue_url)) - 1) : ""
  )

  enable_otel = var.otel_service_name != "" || var.otel_exporter_otlp_endpoint != ""

  api_environment = concat(
    [
      {
        name  = "PORT"
        value = tostring(var.container_port)
      },
      {
        name  = "ALLOWED_ORIGINS"
        value = var.allowed_origins != "" ? var.allowed_origins : var.default_allowed_origin
      },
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
        name  = "BATCH_BACKEND"
        value = local.resolved_batch_backend
      },
      {
        name  = "SQS_QUEUE_URL"
        value = var.sqs_queue_url
      },
      {
        name  = "SQS_DLQ_URL"
        value = var.sqs_dlq_url
      },
    ],
    local.enable_otel ? [
      {
        name  = "OTEL_SERVICE_NAME"
        value = var.otel_service_name != "" ? var.otel_service_name : "${var.name_prefix}-api"
      }
    ] : [],
    var.otel_exporter_otlp_endpoint != "" ? [
      {
        name  = "OTEL_EXPORTER_OTLP_ENDPOINT"
        value = var.otel_exporter_otlp_endpoint
      }
    ] : [],
  )

  worker_environment = concat(
    [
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
        name  = "BATCH_BACKEND"
        value = local.resolved_batch_backend
      },
      {
        name  = "SQS_QUEUE_URL"
        value = var.sqs_queue_url
      },
      {
        name  = "SQS_DLQ_URL"
        value = var.sqs_dlq_url
      },
    ],
    local.enable_otel ? [
      {
        name  = "OTEL_SERVICE_NAME"
        value = var.otel_service_name != "" ? "${var.otel_service_name}-worker" : "${var.name_prefix}-worker"
      }
    ] : [],
    var.otel_exporter_otlp_endpoint != "" ? [
      {
        name  = "OTEL_EXPORTER_OTLP_ENDPOINT"
        value = var.otel_exporter_otlp_endpoint
      }
    ] : [],
  )
}

resource "aws_ecs_cluster" "main" {
  #checkov:skip=CKV_AWS_65:Container Insights is enabled in prod (enable_container_insights = true) and toggleable off in dev to control CloudWatch custom metric cost.
  name = "${var.name_prefix}-cluster"

  setting {
    name  = "containerInsights"
    value = var.enable_container_insights ? "enabled" : "disabled"
  }

  tags = {
    Name = "${var.name_prefix}-cluster"
  }
}

resource "aws_cloudwatch_log_group" "app" {
  #checkov:skip=CKV_AWS_158:Uses default CloudWatch Logs encryption to avoid paid KMS CMK fees in dev/sandbox.
  #checkov:skip=CKV_AWS_338:Retention period configurable (7d dev / 30d prod) for CloudWatch cost control.
  name              = "/ecs/${var.name_prefix}"
  retention_in_days = var.log_retention_days

  tags = {
    Name = "${var.name_prefix}-logs"
  }
}

resource "aws_ecs_task_definition" "app" {
  family                   = var.name_prefix
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = tostring(var.cpu)
  memory                   = tostring(var.memory)
  execution_role_arn       = var.ecs_task_execution_role_arn
  task_role_arn            = var.ecs_task_role_arn

  volume {
    name = "tmp"
  }

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name                   = "init-tmp"
      image                  = "${var.ecr_repository_url}:${var.image_tag}"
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
          "awslogs-group"         = aws_cloudwatch_log_group.app.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs-init"
        }
      }
    },
    {
      name                   = "app"
      image                  = "${var.ecr_repository_url}:${var.image_tag}"
      essential              = true
      stopTimeout            = 60
      readonlyRootFilesystem = true
      dependsOn = [
        {
          containerName = "init-tmp"
          condition     = "SUCCESS"
        }
      ]
      mountPoints = [
        {
          sourceVolume  = "tmp"
          containerPath = "/tmp"
          readOnly      = false
        }
      ]

      portMappings = [
        {
          containerPort = var.container_port
          hostPort      = var.container_port
          protocol      = "tcp"
        }
      ]

      environment = local.api_environment

      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.app.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }

      healthCheck = {
        command = [
          "CMD-SHELL",
          "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:${var.container_port}/api/health')\" || exit 1"
        ]
        interval    = 30
        timeout     = 5
        retries     = 3
        startPeriod = 15
      }
    }
  ])

  tags = {
    Name = "${var.name_prefix}-task"
  }
}

resource "aws_ecs_service" "app" {
  name                              = "${var.name_prefix}-service"
  cluster                           = aws_ecs_cluster.main.id
  task_definition                   = aws_ecs_task_definition.app.arn
  desired_count                     = var.desired_count
  launch_type                       = "FARGATE"
  platform_version                  = "LATEST"
  health_check_grace_period_seconds = 60

  # Ensures ALB listener attachment exists before ECS registers tasks into target group.
  lifecycle {
    precondition {
      condition     = length(var.listener_arns) > 0
      error_message = "At least one ALB listener must exist before deploying the ECS service."
    }
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.use_private_subnets ? var.private_subnet_ids : var.public_subnet_ids
    security_groups  = [var.ecs_tasks_security_group_id]
    assign_public_ip = !var.use_private_subnets
  }

  load_balancer {
    target_group_arn = var.target_group_arn
    container_name   = "app"
    container_port   = var.container_port
  }

  tags = {
    Name = "${var.name_prefix}-service"
  }
}

resource "aws_appautoscaling_target" "app" {
  count = var.enable_autoscaling ? 1 : 0

  max_capacity       = var.max_capacity
  min_capacity       = var.min_capacity
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.app.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"
}

resource "aws_appautoscaling_policy" "app_cpu" {
  count = var.enable_autoscaling ? 1 : 0

  name               = "${var.name_prefix}-cpu-target-tracking"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.app[0].resource_id
  scalable_dimension = aws_appautoscaling_target.app[0].scalable_dimension
  service_namespace  = aws_appautoscaling_target.app[0].service_namespace

  target_tracking_scaling_policy_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
    target_value       = var.autoscaling_cpu_target
    scale_in_cooldown  = 300
    scale_out_cooldown = 60
  }
}

# Optional Phase 5 async SQS batch worker service scaffold (disabled by default in Phase 1).
resource "aws_cloudwatch_log_group" "worker" {
  #checkov:skip=CKV_AWS_158:Uses default CloudWatch Logs encryption to avoid paid KMS CMK fees in dev/sandbox.
  #checkov:skip=CKV_AWS_338:Retention period configurable (7d dev / 30d prod) for CloudWatch cost control.
  count = var.enable_worker_service ? 1 : 0

  name              = "/ecs/${var.name_prefix}-worker"
  retention_in_days = var.log_retention_days

  tags = {
    Name = "${var.name_prefix}-worker-logs"
  }
}

resource "aws_ecs_task_definition" "worker" {
  count = var.enable_worker_service ? 1 : 0

  family                   = "${var.name_prefix}-worker"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = tostring(var.worker_cpu)
  memory                   = tostring(var.worker_memory)
  execution_role_arn       = var.ecs_task_execution_role_arn
  task_role_arn            = var.ecs_task_role_arn

  volume {
    name = "tmp"
  }

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name                   = "init-tmp"
      image                  = "${coalesce(var.worker_ecr_repository_url, var.ecr_repository_url)}:${var.worker_image_tag}"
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
          "awslogs-group"         = aws_cloudwatch_log_group.worker[0].name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "worker-init"
        }
      }
    },
    {
      name                   = "worker"
      image                  = "${coalesce(var.worker_ecr_repository_url, var.ecr_repository_url)}:${var.worker_image_tag}"
      essential              = true
      stopTimeout            = 60
      readonlyRootFilesystem = true
      dependsOn = [
        {
          containerName = "init-tmp"
          condition     = "SUCCESS"
        }
      ]
      mountPoints = [
        {
          sourceVolume  = "tmp"
          containerPath = "/tmp"
          readOnly      = false
        }
      ]

      environment = local.worker_environment

      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.worker[0].name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "worker"
        }
      }
    }
  ])

  tags = {
    Name = "${var.name_prefix}-worker-task"
  }
}

resource "aws_ecs_service" "worker" {
  count = var.enable_worker_service ? 1 : 0

  name             = "${var.name_prefix}-worker-service"
  cluster          = aws_ecs_cluster.main.id
  task_definition  = aws_ecs_task_definition.worker[0].arn
  desired_count    = var.worker_desired_count
  launch_type      = "FARGATE"
  platform_version = "LATEST"

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.use_private_subnets ? var.private_subnet_ids : var.public_subnet_ids
    security_groups  = [var.ecs_worker_security_group_id]
    assign_public_ip = !var.use_private_subnets
  }

  tags = {
    Name = "${var.name_prefix}-worker-service"
  }
}

# SQS-backlog-driven Application Auto Scaling for Phase 5 async batch workers.
resource "aws_appautoscaling_target" "worker" {
  count = var.enable_worker_service ? 1 : 0

  max_capacity       = var.worker_max_capacity
  min_capacity       = var.worker_min_capacity
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.worker[0].name}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"
}

resource "aws_appautoscaling_policy" "worker_sqs" {
  count = var.enable_worker_service ? 1 : 0

  name               = "${var.name_prefix}-worker-sqs-backlog"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.worker[0].resource_id
  scalable_dimension = aws_appautoscaling_target.worker[0].scalable_dimension
  service_namespace  = aws_appautoscaling_target.worker[0].service_namespace

  target_tracking_scaling_policy_configuration {
    target_value       = var.worker_sqs_target_messages
    scale_in_cooldown  = 180
    scale_out_cooldown = 60

    customized_metric_specification {
      metric_name = "ApproximateNumberOfMessagesVisible"
      namespace   = "AWS/SQS"
      statistic   = "Average"

      dimensions {
        name  = "QueueName"
        value = local.resolved_sqs_queue_name
      }
    }
  }
}

# -----------------------------------------------------------------------------
# Optional Split Frontend ECS Fargate Service (Phase 2 Microservice Mode)
# -----------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "frontend" {
  #checkov:skip=CKV_AWS_158:Uses default CloudWatch Logs encryption to avoid paid KMS CMK fees in dev/sandbox.
  #checkov:skip=CKV_AWS_338:Retention period configurable (7d dev / 30d prod) for CloudWatch cost control.
  count = var.enable_split_frontend_service ? 1 : 0

  name              = "/ecs/${var.name_prefix}-frontend"
  retention_in_days = var.log_retention_days

  tags = {
    Name = "${var.name_prefix}-frontend-logs"
  }
}

resource "aws_ecs_task_definition" "frontend" {
  count = var.enable_split_frontend_service ? 1 : 0

  family                   = "${var.name_prefix}-frontend"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = tostring(var.frontend_cpu)
  memory                   = tostring(var.frontend_memory)
  execution_role_arn       = var.ecs_task_execution_role_arn
  task_role_arn            = var.ecs_task_role_arn

  volume {
    name = "tmp"
  }
  volume {
    name = "nginx-cache"
  }
  volume {
    name = "nginx-run"
  }

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name                   = "init-tmp"
      image                  = "${coalesce(var.frontend_ecr_repository_url, var.ecr_repository_url)}:${var.frontend_image_tag}"
      essential              = false
      user                   = "0"
      readonlyRootFilesystem = true
      command                = ["sh", "-c", "chmod 1777 /tmp /var/cache/nginx /var/run"]
      mountPoints = [
        {
          sourceVolume  = "tmp"
          containerPath = "/tmp"
          readOnly      = false
        },
        {
          sourceVolume  = "nginx-cache"
          containerPath = "/var/cache/nginx"
          readOnly      = false
        },
        {
          sourceVolume  = "nginx-run"
          containerPath = "/var/run"
          readOnly      = false
        }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.frontend[0].name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "frontend-init"
        }
      }
    },
    {
      name                   = "frontend"
      image                  = "${coalesce(var.frontend_ecr_repository_url, var.ecr_repository_url)}:${var.frontend_image_tag}"
      essential              = true
      stopTimeout            = 30
      readonlyRootFilesystem = true
      dependsOn = [
        {
          containerName = "init-tmp"
          condition     = "SUCCESS"
        }
      ]
      mountPoints = [
        {
          sourceVolume  = "tmp"
          containerPath = "/tmp"
          readOnly      = false
        },
        {
          sourceVolume  = "nginx-cache"
          containerPath = "/var/cache/nginx"
          readOnly      = false
        },
        {
          sourceVolume  = "nginx-run"
          containerPath = "/var/run"
          readOnly      = false
        }
      ]

      portMappings = [
        {
          containerPort = var.frontend_port
          hostPort      = var.frontend_port
          protocol      = "tcp"
        }
      ]

      environment = [
        {
          name  = "PORT"
          value = tostring(var.frontend_port)
        },
        {
          name  = "API_UPSTREAM"
          value = var.frontend_api_upstream != "" ? var.frontend_api_upstream : var.default_allowed_origin
        }
      ]

      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.frontend[0].name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "frontend"
        }
      }

      healthCheck = {
        command = [
          "CMD-SHELL",
          "wget -q -O /dev/null http://127.0.0.1:${var.frontend_port}${var.frontend_health_check_path} || curl -fsS http://127.0.0.1:${var.frontend_port}${var.frontend_health_check_path} >/dev/null || exit 1"
        ]
        interval    = 30
        timeout     = 5
        retries     = 3
        startPeriod = 10
      }
    }
  ])

  tags = {
    Name = "${var.name_prefix}-frontend-task"
  }
}

resource "aws_ecs_service" "frontend" {
  count = var.enable_split_frontend_service ? 1 : 0

  name                              = "${var.name_prefix}-frontend-service"
  cluster                           = aws_ecs_cluster.main.id
  task_definition                   = aws_ecs_task_definition.frontend[0].arn
  desired_count                     = var.frontend_desired_count
  launch_type                       = "FARGATE"
  platform_version                  = "LATEST"
  health_check_grace_period_seconds = 60

  lifecycle {
    precondition {
      condition     = length(var.listener_arns) > 0 && var.frontend_target_group_arn != null && var.frontend_target_group_arn != ""
      error_message = "ALB listener and frontend_target_group_arn must exist before deploying the split frontend ECS service."
    }
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.use_private_subnets ? var.private_subnet_ids : var.public_subnet_ids
    security_groups  = [var.ecs_tasks_security_group_id]
    assign_public_ip = !var.use_private_subnets
  }

  load_balancer {
    target_group_arn = var.frontend_target_group_arn
    container_name   = "frontend"
    container_port   = var.frontend_port
  }

  tags = {
    Name = "${var.name_prefix}-frontend-service"
  }
}
