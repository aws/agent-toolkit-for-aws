# Elastic Beanstalk instance-role policies heroku-to-aws emits for a Cloud Native
# Buildpacks app: the ECR image pull and Session Manager access. Two statements use
# Resource "*", each in a shape the policy check exempts: ecr:GetAuthorizationToken
# alone (it has no resource type), and the four ssmmessages channel actions together
# (three have no resource type; OpenDataChannel takes the session type). Everything
# else is scoped.

data "aws_caller_identity" "current" {}

variable "aws_region" {
  type = string
}

variable "project_name" {
  type = string
}

resource "aws_ecr_repository" "storefront" {
  name                 = "${var.project_name}-storefront"
  image_tag_mutability = "IMMUTABLE"
}

resource "aws_iam_role" "eb_instance_storefront" {
  name = "${var.project_name}-eb-instance"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "eb_ecr_pull_storefront" {
  name = "${var.project_name}-eb-ecr-pull"
  role = aws_iam_role.eb_instance_storefront.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchGetImage",
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchCheckLayerAvailability"
        ]
        Resource = aws_ecr_repository.storefront.arn
      }
    ]
  })
}

resource "aws_iam_role_policy" "eb_ssm_storefront" {
  name = "${var.project_name}-eb-session-manager"
  role = aws_iam_role.eb_instance_storefront.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ssm:UpdateInstanceInformation"]
        Resource = "arn:aws:ec2:${var.aws_region}:${data.aws_caller_identity.current.account_id}:instance/*"
      },
      {
        Effect = "Allow"
        Action = [
          "ssmmessages:CreateControlChannel",
          "ssmmessages:CreateDataChannel",
          "ssmmessages:OpenControlChannel",
          "ssmmessages:OpenDataChannel"
        ]
        Resource = "*"
      }
    ]
  })
}
