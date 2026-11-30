"""Text contract: heroku-to-aws names an AWS equivalent for every Private Space feature,
attaches the WAF web ACL to the generated ALB, and tells the operator what to hand over
before cutover.

Private Space customers depend on things a VPC alone does not replace: partners allowlist the
space's stable outbound IPs, Trusted IP Ranges are the only inbound filter, VPN connections
and Internal Routing apps exist outside the inventory. Before this contract the design read
`peering.detected` and nothing else, so a migration could cut over with partner allowlists
still pointing at Heroku. The three surfaces below must agree: design-mapping (the table and
the ALB entry), generate-terraform (the ACL association on the ALB template and the IP-set
rule), and generate-docs (the pre-cutover checklist behind `has_private_space`).
"""
from __future__ import annotations

import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
HEROKU = PLUGIN_ROOT / "skills" / "heroku-to-aws" / "references" / "phases"
DESIGN = HEROKU / "design" / "design-mapping.md"
TERRAFORM = HEROKU / "generate" / "generate-terraform.md"
DOCS = HEROKU / "generate" / "generate-docs.md"

FEATURES = (
    "VPC peering",
    "VPN connection",
    "Stable outbound IP",
    "Trusted IP Ranges",
    "Internal Routing",
    "DNS Service Discovery",
    "Shield Private Space",
)


def _section(text: str, start: str, stop: str) -> str:
    a = text.index(start)
    b = text.index(stop, a)
    return text[a:b]


def test_design_table_covers_every_private_space_feature() -> None:
    text = DESIGN.read_text(encoding="utf-8")
    table = _section(text, "### 3D.1: Private Space feature equivalents", "### 3E:")
    rows = [ln for ln in table.splitlines() if ln.startswith("| ") and not ln.startswith("| ---") and "Private Space feature" not in ln]
    assert len(rows) == len(FEATURES), [r.split("|")[1].strip() for r in rows]
    for feature in FEATURES:
        assert any(feature in r for r in rows), feature
    # Each row names a Heroku command or inventory field the agent can act on, and an AWS resource.
    for r in rows:
        cells = [c.strip() for c in r.strip("|").split("|")]
        assert len(cells) == 4, r
        assert "heroku " in cells[1] or "config." in cells[1], f"no discovery source: {cells[0]}"
        assert len(cells[2]) > 20 and len(cells[3]) > 20, f"thin row: {cells[0]}"
    assert "devcenter.heroku.com/articles/private-spaces" in table, "cites the feature list"
    assert "may not claim parity for the VPN or DNS Service Discovery rows" in table


def test_design_alb_entry_carries_waf_and_trusted_ip_ranges() -> None:
    text = DESIGN.read_text(encoding="utf-8")
    alb_rule = _section(text, "6. **ALB for web process types**", "7. Append entries")
    assert "WAF web ACL from tf-best-practices" in alb_rule
    assert "`aws_config.trusted_ip_ranges`" in alb_rule and "3D.1" in alb_rule


def test_terraform_alb_template_associates_the_web_acl() -> None:
    text = TERRAFORM.read_text(encoding="utf-8")
    compute = _section(text, "## Step 6: Generate `compute.tf`", "## Step 6.5:")
    hcl = "\n".join(re.findall(r"```hcl\n(.*?)```", compute, re.S))
    assoc = re.search(r'resource "aws_wafv2_web_acl_association" "<app_sanitized>_web" \{(.*?)\}', hcl, re.S)
    assert assoc, "ALB template must associate the web ACL"
    assert "aws_lb.<app_sanitized>_web.arn" in assoc.group(1) and "aws_wafv2_web_acl.app.arn" in assoc.group(1)
    assert "trusted_ip_ranges" in compute and "priority-0" in compute
    beanstalk = _section(text, "## Step 6.5: Generate `beanstalk.tf`", "## Step 7:")
    eb_hcl = "\n".join(re.findall(r"```hcl\n(.*?)```", beanstalk, re.S))
    assert 'data "aws_lb" "<app_name>_<process_type>"' in eb_hcl, "EB exports the LB by name; the ACL association needs the ARN"
    assert 'resource "aws_wafv2_web_acl_association" "<app_name>_<process_type>"' in eb_hcl
    security = _section(text, "## Step 5: Generate `security.tf`", "### Private Space Migration")
    assert "Elastic Beanstalk web environment" in security
    assert "`aws_wafv2_web_acl.app`" in security and "tf-best-practices § Internet-facing ALB" in security
    assert "aws_wafv2_ip_set" in security and "default_action { block {} }" in security


def test_docs_checklist_is_gated_on_has_private_space_and_defines_the_flag() -> None:
    text = DOCS.read_text(encoding="utf-8")
    flag_row = next(ln for ln in text.splitlines() if ln.startswith("| Private Space present"))
    assert 'resource_type == "space"' in flag_row and "`has_private_space = true`" in flag_row
    assert "- `space_name` —" in text
    network = _section(text, "### Network Requirements", "### Application Preparation")
    assert "{{IF has_private_space}}" in network and "{{ENDIF}}" in network
    gated = _section(network, "{{IF has_private_space}}", "{{ENDIF}}")
    assert "heroku spaces:info --space {{space_name}}" in gated
    assert "heroku spaces:trusted-ips --space {{space_name}}" in gated
    assert "Elastic IP" in gated and "allowlist" in gated
    assert "trusted_ip_ranges" in gated
    assert "keep the Heroku IPs allowlisted until rollback is ruled out" in gated
