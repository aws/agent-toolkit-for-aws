# Non-compliant fixture — MUST fail no_wildcard_iam: bedrock:InvokeModel* supports
# resource-level permissions (inference-profile and foundation-model ARNs), so
# Resource "*" is an over-broad grant, not a required shape.
resource "aws_iam_role_policy" "app_bedrock_invoke" {
  name = "${var.project_name}-${var.environment}-bedrock-invoke"
  role = aws_iam_role.app.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
      Resource = "*"
    }]
  })
}
