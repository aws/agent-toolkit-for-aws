# Intentionally non-compliant compliance fixture — DO NOT deploy, DO NOT sanitize.
# The stack manages a VPC but emits no aws_flow_log. Exercises:
#   compliance_vpc_flow_logs failure path under --compliance pci|hipaa|fedramp.
# With NO --compliance flag it is POLICY_OK (proves the signal is required).
resource "aws_vpc" "main" {
  cidr_block = "10.0.0.0/16"
}
