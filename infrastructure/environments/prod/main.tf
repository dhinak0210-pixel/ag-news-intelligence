# -----------------------------------------------------------------------------
# Prod Environment Composition (Sydney ap-southeast-2)
# -----------------------------------------------------------------------------

data "aws_caller_identity" "current" {}

locals {
  name_prefix = "${var.project_name}-${var.environment}"
}

module "network" {
  source = "../../modules/network"

  name_prefix                    = local.name_prefix
  aws_region                     = var.aws_region
  vpc_cidr                       = var.vpc_cidr
  enable_nat_gateway             = var.enable_nat_gateway
  enable_s3_gateway_endpoint     = var.enable_s3_gateway_endpoint
  enable_interface_vpc_endpoints = var.enable_interface_vpc_endpoints
  vpc_endpoint_subnet_count      = var.vpc_endpoint_subnet_count
}

module "storage" {
  source = "../../modules/storage"

  name_prefix = local.name_prefix
  account_id  = data.aws_caller_identity.current.account_id
}

module "registry" {
  source = "../../modules/registry"

  name_prefix                = local.name_prefix
  image_tag_mutability       = var.image_tag_mutability
  ecr_max_image_count        = var.ecr_max_image_count
  create_worker_repository   = var.create_worker_repository || var.enable_worker_service
  create_frontend_repository = var.create_frontend_repository || var.enable_split_frontend_service
}

module "security" {
  source = "../../modules/security"

  name_prefix                   = local.name_prefix
  account_id                    = data.aws_caller_identity.current.account_id
  aws_region                    = var.aws_region
  vpc_id                        = module.network.vpc_id
  vpc_cidr                      = module.network.vpc_cidr
  container_port                = var.container_port
  enable_split_frontend_service = var.enable_split_frontend_service
  frontend_port                 = var.frontend_port
  enable_https                  = var.acm_certificate_arn != ""
  log_retention_days            = var.log_retention_days
  s3_bucket_arn                 = module.storage.s3_model_bucket_arn
  sqs_queue_arn                 = module.storage.sqs_queue_arn
  sqs_dlq_arn                   = module.storage.sqs_dlq_arn
  ecr_repository_arns           = module.registry.ecr_repository_arns
  github_repository             = var.github_repository
  create_oidc_provider          = var.create_oidc_provider
  oidc_provider_arn             = var.oidc_provider_arn
  allowed_sub_patterns          = var.allowed_sub_patterns
  enable_waf                    = var.enable_waf
  waf_rate_limit                = var.waf_rate_limit
  enable_secrets_manager        = var.enable_secrets_manager
  enable_cloudtrail             = var.enable_cloudtrail
  enable_guardduty              = var.enable_guardduty
}

module "load_balancer" {
  source = "../../modules/load-balancer"

  name_prefix                   = local.name_prefix
  vpc_id                        = module.network.vpc_id
  public_subnet_ids             = module.network.public_subnet_ids
  alb_security_group_id         = module.security.alb_security_group_id
  container_port                = var.container_port
  acm_certificate_arn           = var.acm_certificate_arn
  enable_deletion_protection    = true
  enable_waf                    = var.enable_waf
  waf_web_acl_arn               = module.security.waf_web_acl_arn
  enable_split_frontend_service = var.enable_split_frontend_service
  frontend_port                 = var.frontend_port
}

module "compute" {
  source = "../../modules/compute"

  name_prefix                   = local.name_prefix
  aws_region                    = var.aws_region
  public_subnet_ids             = module.network.public_subnet_ids
  private_subnet_ids            = module.network.private_subnet_ids
  use_private_subnets           = var.use_private_subnets
  ecs_tasks_security_group_id   = module.security.ecs_tasks_security_group_id
  ecs_worker_security_group_id  = module.security.ecs_worker_security_group_id
  ecs_task_execution_role_arn   = module.security.ecs_task_execution_role_arn
  ecs_task_role_arn             = module.security.ecs_task_role_arn
  ecr_repository_url            = module.registry.ecr_repository_url
  image_tag                     = var.image_tag
  s3_model_bucket_name          = module.storage.s3_model_bucket_name
  sqs_queue_url                 = module.storage.sqs_queue_url
  sqs_queue_name                = module.storage.sqs_queue_name
  sqs_dlq_url                   = module.storage.sqs_dlq_url
  otel_service_name             = var.otel_service_name
  otel_exporter_otlp_endpoint   = var.otel_exporter_otlp_endpoint
  target_group_arn              = module.load_balancer.target_group_arn
  listener_arns                 = module.load_balancer.listener_arns
  default_allowed_origin        = var.acm_certificate_arn != "" ? "https://${module.load_balancer.alb_dns_name}" : "http://${module.load_balancer.alb_dns_name}"
  allowed_origins               = var.allowed_origins
  container_port                = var.container_port
  cpu                           = var.cpu
  memory                        = var.memory
  desired_count                 = var.desired_count
  log_retention_days            = var.log_retention_days
  enable_container_insights     = var.enable_container_insights
  enable_autoscaling            = var.enable_autoscaling
  min_capacity                  = var.min_capacity
  max_capacity                  = var.max_capacity
  enable_worker_service         = var.enable_worker_service
  worker_ecr_repository_url     = module.registry.worker_repository_url
  worker_image_tag              = var.worker_image_tag
  worker_cpu                    = var.worker_cpu
  worker_memory                 = var.worker_memory
  worker_desired_count          = var.worker_desired_count
  worker_min_capacity           = var.worker_min_capacity
  worker_max_capacity           = var.worker_max_capacity
  worker_sqs_target_messages    = var.worker_sqs_target_messages
  enable_split_frontend_service = var.enable_split_frontend_service
  frontend_ecr_repository_url   = module.registry.frontend_repository_url
  frontend_image_tag            = var.frontend_image_tag
  frontend_port                 = var.frontend_port
  frontend_cpu                  = var.frontend_cpu
  frontend_memory               = var.frontend_memory
  frontend_desired_count        = var.frontend_desired_count
  frontend_target_group_arn     = module.load_balancer.frontend_target_group_arn
}

module "monitoring" {
  source = "../../modules/monitoring"

  name_prefix             = local.name_prefix
  aws_region              = var.aws_region
  alb_arn_suffix          = module.load_balancer.alb_arn_suffix
  target_group_arn_suffix = module.load_balancer.target_group_arn_suffix
  ecs_cluster_name        = module.compute.ecs_cluster_name
  ecs_service_name        = module.compute.ecs_service_name
  sqs_queue_name          = module.storage.sqs_queue_name
  sqs_dlq_name            = module.storage.sqs_dlq_name
}

module "mlops" {
  count  = var.enable_mlops_pipeline ? 1 : 0
  source = "../../modules/mlops"

  name_prefix                    = local.name_prefix
  account_id                     = data.aws_caller_identity.current.account_id
  aws_region                     = var.aws_region
  ecs_cluster_arn                = module.compute.ecs_cluster_arn
  ecs_cluster_name               = module.compute.ecs_cluster_name
  ecs_task_execution_role_arn    = module.security.ecs_task_execution_role_arn
  ecr_repository_url             = module.registry.ecr_repository_url
  retrain_image_tag              = var.retraining_image_tag
  subnet_ids                     = var.use_private_subnets ? module.network.private_subnet_ids : module.network.public_subnet_ids
  use_private_subnets            = var.use_private_subnets
  ecs_worker_security_group_id   = module.security.ecs_worker_security_group_id
  s3_model_bucket_name           = module.storage.s3_model_bucket_name
  s3_model_bucket_arn            = module.storage.s3_model_bucket_arn
  log_retention_days             = var.log_retention_days
  enable_scheduled_retraining    = var.enable_scheduled_retraining
  retraining_schedule_expression = var.retraining_schedule_expression
}
