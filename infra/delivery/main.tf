variable "account" { type = string }
variable "region" { type = string }
variable "name" { type = string }
variable "subject_prefix" {
  type = string
  validation {
    condition     = can(regex("^repo:[A-Za-z0-9_.-]+(@[0-9]+)?/[A-Za-z0-9_.-]+(@[0-9]+)?$", var.subject_prefix))
    error_message = "Use the exact GitHub OIDC subject prefix."
  }
}
variable "repository" {
  type    = string
  default = "ragul28/aiops-kube-stack"
  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.repository))
    error_message = "Specify one exact GitHub owner/repository."
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account]
}

data "aws_ecr_repository" "app" {
  name = var.name
}

variable "existing_provider" {
  type    = bool
  default = false
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.existing_provider ? 0 : 1
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "publish" {
  name_prefix = "sentinel-publish-"
  lifecycle {
    precondition {
      condition     = replace(var.subject_prefix, "/@[0-9]+/", "") == "repo:${var.repository}"
      error_message = "The GitHub subject must match the configured repository."
    }
  }
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = var.existing_provider ? "arn:aws:iam::${var.account}:oidc-provider/token.actions.githubusercontent.com" : aws_iam_openid_connect_provider.github[0].arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = { StringEquals = {
        "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        "token.actions.githubusercontent.com:sub" = "${var.subject_prefix}:ref:refs/heads/main"
      } }
    }]
  })
}

resource "aws_iam_role_policy" "publish" {
  role = aws_iam_role.publish.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
      {
        Effect   = "Allow"
        Action   = ["ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:DescribeImages", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
        Resource = data.aws_ecr_repository.app.arn
      }
    ]
  })
}
output "publisher" { value = aws_iam_role.publish.arn }
