# Generator-shaped compliance fixture — the account-baseline buckets a gcp/azure/heroku
# run emits in baseline.tf under a gating regime, WITH the S3 access-logging the baseline
# specs now require (gcp/azure generate-artifacts-infra.md Step 1.5, heroku
# generate-terraform.md Step 1.5). It stands for a regulated baseline-only migration — a
# design with no application bucket, VPC, or secret (e.g. Cloud Run + Cloud SQL, or a dyno
# + Postgres). MUST pass (POLICY_OK) under --compliance with any of soc2/pci/hipaa/fedramp:
# every bucket is logged, there is no managed aws_vpc (flow-log rule fails open), and no
# aws_secretsmanager_secret (KMS/rotation rules do not apply). Non-deployable test data —
# DO NOT deploy, DO NOT sanitize (its shape is what the compliance gate asserts).

data "aws_caller_identity" "current" {}

# --- CloudTrail log bucket (always-on baseline) ---
resource "aws_s3_bucket" "cloudtrail_logs" {
  bucket = "example-cloudtrail-logs"
}

# --- Config log bucket (compliance-conditional baseline) ---
resource "aws_s3_bucket" "config_logs" {
  bucket = "example-config-logs"
}

# --- Remote-state bucket (always-on baseline) ---
resource "aws_s3_bucket" "tfstate" {
  bucket = "example-tfstate"
}

# --- Dedicated S3 server-access-log sink. Itself exempt from access logging (it is the
#     log target); per-bucket coverage is authoring-only, so the gate accepts the sink.
#     SSE-S3 (AES256), not SSE-KMS: S3 server access logging requires the destination to
#     use SSE-S3, and the destination must have no Object Lock default retention. ---
resource "aws_s3_bucket" "s3_access_logs" {
  bucket = "example-s3-access-logs"
}

resource "aws_s3_bucket_server_side_encryption_configuration" "s3_access_logs" {
  bucket = aws_s3_bucket.s3_access_logs.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_policy" "s3_access_logs" {
  bucket = aws_s3_bucket.s3_access_logs.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "logging.s3.amazonaws.com" }
      Action    = "s3:PutObject"
      Resource  = "${aws_s3_bucket.s3_access_logs.arn}/*"
      Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
    }]
  })
}

# --- Access logging for every baseline bucket -> the dedicated sink
#     (satisfies compliance_s3_access_logging). ---
resource "aws_s3_bucket_logging" "cloudtrail_logs" {
  # S3 access logging: ~$0.023/GB stored. Enabled for compliance.
  bucket        = aws_s3_bucket.cloudtrail_logs.id
  target_bucket = aws_s3_bucket.s3_access_logs.id
  target_prefix = "cloudtrail-logs/"
}

resource "aws_s3_bucket_logging" "config_logs" {
  bucket        = aws_s3_bucket.config_logs.id
  target_bucket = aws_s3_bucket.s3_access_logs.id
  target_prefix = "config-logs/"
}

resource "aws_s3_bucket_logging" "tfstate" {
  bucket        = aws_s3_bucket.tfstate.id
  target_bucket = aws_s3_bucket.s3_access_logs.id
  target_prefix = "tfstate/"
}
