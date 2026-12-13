# Compliant compliance fixture — regime declared + every statically-checkable
# compliance control present. MUST pass (POLICY_OK) under --compliance with any
# of soc2/pci/hipaa/fedramp. Non-deployable test data — DO NOT deploy, DO NOT
# sanitize (its shape is what the compliance gate asserts).

# --- VPC flow logs (compliance_vpc_flow_logs) ---
resource "aws_vpc" "main" {
  cidr_block = "10.0.0.0/16"
}

resource "aws_cloudwatch_log_group" "flow" {
  name              = "vpc-flow-logs"
  retention_in_days = 90
}

resource "aws_flow_log" "main" {
  # VPC Flow Logs: ~$0.50/GB ingested. Enabled for compliance.
  vpc_id          = aws_vpc.main.id
  log_destination = aws_cloudwatch_log_group.flow.arn
  traffic_type    = "ALL"
}

# --- S3 access logging (compliance_s3_access_logging) ---
resource "aws_s3_bucket" "app" {
  bucket = "example-app-bucket"
}

resource "aws_s3_bucket" "access_logs" {
  bucket = "example-access-logs-bucket"
}

resource "aws_s3_bucket_logging" "app" {
  # S3 access logging: ~$0.023/GB stored. Enabled for compliance.
  bucket        = aws_s3_bucket.app.id
  target_bucket = aws_s3_bucket.access_logs.id
  target_prefix = "app/"
}

# --- Customer-managed KMS on secrets (compliance_customer_managed_kms) ---
resource "aws_kms_key" "secrets" {
  description             = "Customer-managed key for Secrets Manager"
  deletion_window_in_days = 30
}

resource "aws_secretsmanager_secret" "db" {
  name       = "example/rds/master-credentials"
  kms_key_id = aws_kms_key.secrets.arn
}

# --- Secret rotation (compliance_secret_rotation) ---
resource "aws_secretsmanager_secret_rotation" "db" {
  secret_id           = aws_secretsmanager_secret.db.id
  rotation_lambda_arn = var.rotation_lambda_arn # TODO: supply the rotation Lambda ARN
  rotation_rules {
    automatically_after_days = 30
  }
}

variable "rotation_lambda_arn" {
  type    = string
  default = ""
}
