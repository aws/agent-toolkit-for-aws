# Intentionally non-compliant compliance fixture — DO NOT deploy, DO NOT sanitize.
# The secret sets no kms_key_id, so it falls back to the AWS-managed key. A
# rotation companion IS present, so ONLY the KMS rule fires (keeps the case
# isolated to one rule id). Exercises:
#   compliance_customer_managed_kms failure path under --compliance pci|hipaa|fedramp.
# With NO --compliance flag it is POLICY_OK (proves the signal is required).
resource "aws_secretsmanager_secret" "db" {
  name = "example/rds/master-credentials"
  # No kms_key_id -> AWS-managed key -> compliance_customer_managed_kms.
}

resource "aws_secretsmanager_secret_rotation" "db" {
  secret_id           = aws_secretsmanager_secret.db.id
  rotation_lambda_arn = var.rotation_lambda_arn
  rotation_rules {
    automatically_after_days = 30
  }
}

variable "rotation_lambda_arn" {
  type    = string
  default = ""
}
