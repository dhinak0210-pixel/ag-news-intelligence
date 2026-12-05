# -----------------------------------------------------------------------------
# Load Balancer Module: Application Load Balancer, Target Group & Listeners
# -----------------------------------------------------------------------------
# Estimated Monthly Cost (ap-southeast-2):
#   - Application Load Balancer: ~$18-$22/mo fixed + LCU usage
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
  associate_waf            = var.enable_waf != null ? var.enable_waf : (var.waf_web_acl_arn != "")
  default_target_group_arn = var.enable_split_frontend_service ? aws_lb_target_group.frontend[0].arn : aws_lb_target_group.app.arn
}

resource "aws_lb" "app" {
  #checkov:skip=CKV_AWS_91:ALB S3 access logs disabled by default to avoid additional S3 bucket/storage cost in dev.
  #checkov:skip=CKV_AWS_150:Deletion protection controlled via enable_deletion_protection (false in dev for clean teardown, true in prod).
  #checkov:skip=CKV2_AWS_20:Redirects HTTP->HTTPS whenever acm_certificate_arn is set; custom domain/ACM pending DNS setup.
  #checkov:skip=CKV2_AWS_76:WAFv2 Web ACL includes AWSManagedRulesKnownBadInputsRuleSet (covering Log4j) when enable_waf = true (enabled in prod, toggleable in dev).
  name                       = trim(substr("${var.name_prefix}-alb", 0, 32), "-")
  internal                   = false
  load_balancer_type         = "application"
  security_groups            = [var.alb_security_group_id]
  subnets                    = var.public_subnet_ids
  drop_invalid_header_fields = true
  enable_deletion_protection = var.enable_deletion_protection

  tags = {
    Name = "${var.name_prefix}-alb"
  }
}

resource "aws_lb_target_group" "app" {
  #checkov:skip=CKV_AWS_378:Target group communicates over HTTP on private VPC security-group-isolated links behind ALB TLS termination.
  name                 = trim(substr("${var.name_prefix}-tg", 0, 32), "-")
  port                 = var.container_port
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = var.vpc_id
  deregistration_delay = 30

  health_check {
    enabled             = true
    path                = var.health_check_path
    protocol            = "HTTP"
    port                = "traffic-port"
    healthy_threshold   = 2
    unhealthy_threshold = 3
    timeout             = 5
    interval            = 30
    matcher             = "200"
  }

  tags = {
    Name = "${var.name_prefix}-tg"
  }
}

resource "aws_lb_target_group" "frontend" {
  #checkov:skip=CKV_AWS_378:Target group communicates over HTTP on private VPC security-group-isolated links behind ALB TLS termination.
  count = var.enable_split_frontend_service ? 1 : 0

  name                 = trim(substr("${var.name_prefix}-fe-tg", 0, 32), "-")
  port                 = var.frontend_port
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = var.vpc_id
  deregistration_delay = 30

  health_check {
    enabled             = true
    path                = var.frontend_health_check_path
    protocol            = "HTTP"
    port                = "traffic-port"
    healthy_threshold   = 2
    unhealthy_threshold = 3
    timeout             = 5
    interval            = 30
    matcher             = "200"
  }

  tags = {
    Name = "${var.name_prefix}-frontend-tg"
  }
}

resource "aws_lb_listener" "http" {
  #checkov:skip=CKV_AWS_2:HTTP listener forwards in dev when no ACM custom domain cert exists, and enforces 301 HTTP->HTTPS redirect when acm_certificate_arn is provided.
  #checkov:skip=CKV_AWS_103:TLS 1.3 policy is enforced on aws_lb_listener.https whenever acm_certificate_arn is supplied.
  #checkov:skip=CKV2_AWS_20:Redirects HTTP->HTTPS when acm_certificate_arn is set; custom domain/ACM is pending Phase 2 DNS configuration.
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP"

  dynamic "default_action" {
    for_each = var.acm_certificate_arn == "" ? [1] : []
    content {
      type             = "forward"
      target_group_arn = local.default_target_group_arn
    }
  }

  dynamic "default_action" {
    for_each = var.acm_certificate_arn != "" ? [1] : []
    content {
      type = "redirect"

      redirect {
        port        = "443"
        protocol    = "HTTPS"
        status_code = "HTTP_301"
      }
    }
  }
}

resource "aws_lb_listener" "https" {
  count = var.acm_certificate_arn != "" ? 1 : 0

  load_balancer_arn = aws_lb.app.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.acm_certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = local.default_target_group_arn
  }
}

# Microservice path-based routing when split frontend is enabled:
#   /api and /api/* -> FastAPI target group (port 8000)
#   /* (default)      -> Frontend Nginx target group (port 8080)
resource "aws_lb_listener_rule" "api_http" {
  count = var.enable_split_frontend_service && var.acm_certificate_arn == "" ? 1 : 0

  listener_arn = aws_lb_listener.http.arn
  priority     = 10

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }

  condition {
    path_pattern {
      values = ["/api", "/api/*"]
    }
  }
}

resource "aws_lb_listener_rule" "api_https" {
  count = var.enable_split_frontend_service && var.acm_certificate_arn != "" ? 1 : 0

  listener_arn = aws_lb_listener.https[0].arn
  priority     = 10

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }

  condition {
    path_pattern {
      values = ["/api", "/api/*"]
    }
  }
}

resource "aws_wafv2_web_acl_association" "alb" {
  count = local.associate_waf ? 1 : 0

  resource_arn = aws_lb.app.arn
  web_acl_arn  = var.waf_web_acl_arn

  lifecycle {
    precondition {
      condition     = var.waf_web_acl_arn != ""
      error_message = "waf_web_acl_arn must be non-empty when WAF association is enabled."
    }
  }
}
