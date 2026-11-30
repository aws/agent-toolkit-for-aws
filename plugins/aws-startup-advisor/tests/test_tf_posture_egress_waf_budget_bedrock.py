"""Text contract: the tf-best-practices authoring posture carries four rules every migration
skill inherits (all four infra skills invoke the skill as the single source of truth for
"what good AWS Terraform looks like"), and the literal Terraform templates the skills ship
agree with it:

- Internet-facing ALBs get a WAF web ACL built from three AWS managed rule groups, and Shield
  Standard is named as already included (no `aws_shield_protection`).
- Every VPC gets the free S3 gateway endpoint and every NAT gateway carries the per-GB cost
  comment; interface endpoints are not a cost default.
- Bedrock grants are scoped to inference-profile / foundation-model / project ARNs, and the
  only `Resource "*"` the policy gate accepts for the Bedrock family is an isolated
  `bedrock-mantle:CallWithBearerToken` statement.
- Exactly one monthly cost budget per generated root.

The heroku `vpc.tf` golden template and the render golden `network.tf` are the two literal
VPC templates in the plugin; they must show the endpoint or an agent copying them emits
Terraform that contradicts the posture it was just told to follow.
"""
from __future__ import annotations

import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
POSTURE = SKILLS / "tf-best-practices" / "references" / "security-posture-rules.md"
HEROKU_TF = SKILLS / "heroku-to-aws" / "references" / "phases" / "generate" / "generate-terraform.md"
RENDER_NET_FRAGMENT = (
    SKILLS / "render-to-aws" / "references" / "phases" / "generate"
    / "generate-artifacts-infra-network-storage-delivery.md"
)
RENDER_GOLDEN_NET = SKILLS / "render-to-aws" / "fixtures" / "expected" / "generated" / "terraform" / "network.tf"

MANAGED_RULE_GROUPS = (
    "AWSManagedRulesCommonRuleSet",
    "AWSManagedRulesKnownBadInputsRuleSet",
    "AWSManagedRulesAmazonIpReputationList",
)


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    nxt = re.search(r"\n## ", text[start + len(heading) :])
    return text[start : start + len(heading) + nxt.start()] if nxt else text[start:]


def test_alb_rule_requires_waf_with_three_managed_groups_and_no_shield_advanced() -> None:
    text = POSTURE.read_text(encoding="utf-8")
    alb = _section(text, "## Internet-facing ALB")
    assert "aws_wafv2_web_acl_association" in alb
    for group in MANAGED_RULE_GROUPS:
        assert group in alb, group
    hcl = "\n".join(re.findall(r"```hcl\n(.*?)```", alb, re.S))
    assert 'resource "aws_wafv2_web_acl"' in hcl and 'scope = "REGIONAL"' in hcl
    assert "override_action" in hcl and "none {}" in hcl, "managed rule groups run in block mode"
    assert "Shield Standard" in alb and "aws_shield_protection" in alb
    assert "$5.00/mo per web ACL" in alb and "$0.60 per million requests" in alb


def test_networking_rule_requires_s3_gateway_endpoint_and_nat_cost_comment() -> None:
    text = POSTURE.read_text(encoding="utf-8")
    net = _section(text, "## Networking")
    assert "S3 gateway endpoint, always" in net
    assert 'vpc_endpoint_type = "Gateway"' in net and 'service_name      = "com.amazonaws.${var.aws_region}.s3"' in net
    assert "$32.85/mo per gateway" in net and "$0.045 per GB processed" in net
    assert "DynamoDB gateway endpoint" in net and "aws_dynamodb_table" in net
    assert "Interface endpoints" in net and "not a cost default" in net


def test_monitoring_rule_requires_exactly_one_budget_per_root() -> None:
    text = POSTURE.read_text(encoding="utf-8")
    mon = _section(text, "## Monitoring")
    assert "Exactly one account-wide monthly cost budget per generated root" in mon
    assert "Service-scoped budgets" in mon and "additive" in mon, "a Bedrock-only budget beside the baseline must stay legal"
    assert "aws_budgets_budget.monthly_spend" in mon, "names the baseline budget so workload files do not add a second"
    assert "max(50, ceil(estimated_monthly * 1.2))" in mon
    assert "50/80/100 percent" in mon and "var.billing_email" in mon


def test_iam_rule_scopes_bedrock_and_isolates_the_bearer_token_exception() -> None:
    text = POSTURE.read_text(encoding="utf-8")
    iam = _section(text, "## IAM")
    assert "Three narrow exceptions" in iam and "Two narrow exceptions" not in iam
    assert "`bedrock-mantle:CallWithBearerToken` statement" in iam
    assert "inference-profile/<id>" in iam and "::foundation-model/<model-id>" in iam
    assert "bedrock-mantle:CreateInference` on the project ARN" in iam
    assert "Never `bedrock:*`" in iam


def test_heroku_vpc_template_emits_s3_endpoint_and_nat_cost_comment() -> None:
    text = HEROKU_TF.read_text(encoding="utf-8")
    start = text.index("## Step 4: Generate `vpc.tf`")
    stop = text.index("## Step 5:", start)
    section = text[start:stop]
    hcl = "\n".join(re.findall(r"```hcl\n(.*?)```", section, re.S))
    assert 'resource "aws_vpc_endpoint" "s3"' in hcl
    assert 'vpc_endpoint_type = "Gateway"' in hcl and "aws_route_table.private.id" in hcl
    assert "$0.045 per GB processed" in hcl, "NAT cost comment sits on the NAT resource in the template"


def test_render_nat_mode_keeps_the_s3_endpoint_and_golden_network_matches() -> None:
    fragment = RENDER_NET_FRAGMENT.read_text(encoding="utf-8")
    nat_mode = next(ln for ln in fragment.splitlines() if ln.startswith("- Egress, NAT mode:"))
    assert "S3 gateway endpoint" in nat_mode and "$0.045 per GB processed" in nat_mode
    golden = RENDER_GOLDEN_NET.read_text(encoding="utf-8")
    assert 'resource "aws_nat_gateway" "main"' in golden, "golden network.tf is the NAT-mode example"
    assert 'resource "aws_vpc_endpoint" "s3"' in golden and 'vpc_endpoint_type = "Gateway"' in golden
    assert "$0.045 per GB processed" in golden
