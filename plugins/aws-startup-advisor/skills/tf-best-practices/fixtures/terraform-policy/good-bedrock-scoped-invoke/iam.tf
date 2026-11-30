# Compliant fixture — the bedrock-runtime grant shape from security-posture-rules.md
# § IAM "Amazon Bedrock grants". MUST pass (POLICY_OK): every bedrock:* action is
# resource-scopable, so the statement names the inference profile and the destination
# foundation-model ARNs instead of "*".
resource "aws_iam_role_policy" "app_bedrock_invoke" {
  name = "${var.project_name}-${var.environment}-bedrock-invoke"
  role = aws_iam_role.app.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream",
        ]
        Resource = [
          "arn:${data.aws_partition.current.partition}:bedrock:${var.aws_region}:${data.aws_caller_identity.current.account_id}:inference-profile/global.anthropic.claude-sonnet-5",
          "arn:${data.aws_partition.current.partition}:bedrock:us-east-1::foundation-model/anthropic.claude-sonnet-5",
          "arn:${data.aws_partition.current.partition}:bedrock:us-west-2::foundation-model/anthropic.claude-sonnet-5",
        ]
      },
      {
        Effect   = "Allow"
        Action   = "bedrock:GetInferenceProfile"
        Resource = "arn:${data.aws_partition.current.partition}:bedrock:${var.aws_region}:${data.aws_caller_identity.current.account_id}:inference-profile/global.anthropic.claude-sonnet-5"
      },
    ]
  })
}
