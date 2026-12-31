# Compliant fixture — the bedrock-runtime grant shape for a GLOBAL inference profile from
# security-posture-rules.md § IAM "Amazon Bedrock grants", following the three-statement
# policy in the Bedrock global cross-Region inference guide. MUST pass (POLICY_OK): every
# bedrock:* invoke action is resource-scopable, so no statement uses "*".
locals {
  bedrock_model_id    = "anthropic.claude-sonnet-5"
  bedrock_profile_arn = "arn:${data.aws_partition.current.partition}:bedrock:${var.aws_region}:${data.aws_caller_identity.current.account_id}:inference-profile/global.${local.bedrock_model_id}"
}

resource "aws_iam_role_policy" "app_bedrock_invoke" {
  name = "${var.project_name}-${var.environment}-bedrock-invoke"
  role = aws_iam_role.app.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "GrantGlobalCrisInferenceProfileRegionAccess"
        Effect = "Allow"
        Action = [
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream",
          "bedrock:GetInferenceProfile",
        ]
        Resource = local.bedrock_profile_arn
      },
      {
        Sid    = "GrantGlobalCrisInferenceProfileInRegionModelAccess"
        Effect = "Allow"
        Action = [
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream",
        ]
        Resource = "arn:${data.aws_partition.current.partition}:bedrock:${var.aws_region}::foundation-model/${local.bedrock_model_id}"
        Condition = {
          StringEquals = {
            "bedrock:InferenceProfileArn" = local.bedrock_profile_arn
          }
        }
      },
      {
        Sid    = "GrantGlobalCrisInferenceProfileGlobalModelAccess"
        Effect = "Allow"
        Action = [
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream",
        ]
        Resource = "arn:${data.aws_partition.current.partition}:bedrock:::foundation-model/${local.bedrock_model_id}"
        Condition = {
          StringEquals = {
            "aws:RequestedRegion"         = "unspecified"
            "bedrock:InferenceProfileArn" = local.bedrock_profile_arn
          }
        }
      },
    ]
  })
}
