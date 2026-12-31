# Intentionally non-compliant compliance fixture — DO NOT deploy, DO NOT sanitize.
# The secret references a customer-managed KMS key (so the KMS rule is satisfied)
# but has no aws_secretsmanager_secret_rotation companion, so ONLY the rotation
# rule fires. Exercises:
#   compliance_secret_rotation failure path under --compliance soc2|pci|hipaa|fedramp.
# With NO --compliance flag it is POLICY_OK (proves the signal is required).
resource "aws_kms_key" "secrets" {
  description             = "Customer-managed key for Secrets Manager"
  deletion_window_in_days = 30
}

resource "aws_secretsmanager_secret" "db" {
  name       = "example/rds/master-credentials"
  kms_key_id = aws_kms_key.secrets.arn
  # No aws_secretsmanager_secret_rotation companion -> compliance_secret_rotation.
}
