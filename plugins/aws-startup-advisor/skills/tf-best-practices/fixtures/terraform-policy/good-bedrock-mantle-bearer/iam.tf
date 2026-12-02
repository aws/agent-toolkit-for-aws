# Compliant fixture — the bedrock-mantle grant shape. MUST pass (POLICY_OK):
# bedrock-mantle:CreateInference is scoped to the project ARN, and the one action
# with no resource type, bedrock-mantle:CallWithBearerToken, sits alone in its own
# statement, which is the third documented no_wildcard_iam exemption.
resource "aws_iam_role_policy" "app_bedrock_mantle" {
  name = "${var.project_name}-${var.environment}-bedrock-mantle"
  role = aws_iam_role.app.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "bedrock-mantle:CreateInference"
        Resource = "arn:${data.aws_partition.current.partition}:bedrock-mantle:${var.aws_region}:${data.aws_caller_identity.current.account_id}:project/default"
      },
      {
        # The exact shape skills/shared/ai/iam_policy.py emits: Sid, one-element list.
        Sid      = "BedrockMantleCallWithBearerToken"
        Effect   = "Allow"
        Action   = ["bedrock-mantle:CallWithBearerToken"]
        Resource = "*"
      },
    ]
  })
}
