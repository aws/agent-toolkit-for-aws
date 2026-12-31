# Intentionally non-compliant compliance fixture — DO NOT deploy, DO NOT sanitize.
# The stack creates an application bucket but no aws_s3_bucket_logging. Exercises:
#   compliance_s3_access_logging failure path under --compliance pci|hipaa|fedramp.
# With NO --compliance flag it is POLICY_OK (proves the signal is required).
resource "aws_s3_bucket" "app" {
  bucket = "example-app-bucket"
}
