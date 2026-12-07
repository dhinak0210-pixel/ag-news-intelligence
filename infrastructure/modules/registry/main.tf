# -----------------------------------------------------------------------------
# Registry Module: Amazon ECR Repositories & Lifecycle Policies
# -----------------------------------------------------------------------------
# Estimated Monthly Cost (ap-southeast-2):
#   - ECR Storage: $0.10/GB-mo (~$0.10-$0.30/mo for <= 10 retained images)
#   - Basic scan_on_push: $0.00/mo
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

resource "aws_ecr_repository" "app" {
  #checkov:skip=CKV_AWS_136:Uses AES256 encryption to avoid paid KMS CMK fees in dev/sandbox.
  name                 = var.name_prefix
  image_tag_mutability = var.image_tag_mutability

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }

  tags = {
    Name = var.name_prefix
    Role = "api-frontend"
  }
}

resource "aws_ecr_lifecycle_policy" "app" {
  repository = aws_ecr_repository.app.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Expire untagged images older than 7 days"
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = 7
        }
        action = {
          type = "expire"
        }
      },
      {
        rulePriority = 2
        description  = "Keep only the ${var.ecr_max_image_count} most recent images"
        selection = {
          tagStatus   = "any"
          countType   = "imageCountMoreThan"
          countNumber = var.ecr_max_image_count
        }
        action = {
          type = "expire"
        }
      }
    ]
  })
}

# Optional dedicated ECR repository for Phase 5 async SQS batch worker image.
resource "aws_ecr_repository" "worker" {
  #checkov:skip=CKV_AWS_136:Uses AES256 encryption to avoid paid KMS CMK fees in dev/sandbox.
  count = var.create_worker_repository ? 1 : 0

  name                 = "${var.name_prefix}-worker"
  image_tag_mutability = var.image_tag_mutability

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }

  tags = {
    Name = "${var.name_prefix}-worker"
    Role = "batch-worker"
  }
}

resource "aws_ecr_lifecycle_policy" "worker" {
  count = var.create_worker_repository ? 1 : 0

  repository = aws_ecr_repository.worker[0].name
  policy     = aws_ecr_lifecycle_policy.app.policy
}

# Optional dedicated ECR repository for Phase 2 split React/Nginx frontend image.
resource "aws_ecr_repository" "frontend" {
  #checkov:skip=CKV_AWS_136:Uses AES256 encryption to avoid paid KMS CMK fees in dev/sandbox.
  count = var.create_frontend_repository ? 1 : 0

  name                 = "${var.name_prefix}-frontend"
  image_tag_mutability = var.image_tag_mutability

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }

  tags = {
    Name = "${var.name_prefix}-frontend"
    Role = "frontend"
  }
}

resource "aws_ecr_lifecycle_policy" "frontend" {
  count = var.create_frontend_repository ? 1 : 0

  repository = aws_ecr_repository.frontend[0].name
  policy     = aws_ecr_lifecycle_policy.app.policy
}
