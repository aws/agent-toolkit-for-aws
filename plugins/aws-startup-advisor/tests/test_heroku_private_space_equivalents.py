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
TERRAFORM_FARGATE = HEROKU / "generate" / "generate-terraform-fargate.md"
TERRAFORM_DATABASE = HEROKU / "generate" / "generate-terraform-database.md"
BEANSTALK = HEROKU / "generate" / "generate-terraform-beanstalk.md"
DOCS = HEROKU / "generate" / "generate-docs.md"
DESIGN_FLAGS = HEROKU / "generate" / "generate-design-flags.md"
ESTIMATE = HEROKU / "estimate" / "estimate-cost-engine.md"
ASSEMBLE = HEROKU / "design" / "design-assemble.md"
DISCOVER_LIVE = HEROKU / "discover" / "discover-live.md"
CAPTURE = HEROKU / "discover" / "discover-live-capture.md"
SCHEMA = PLUGIN_ROOT / "skills" / "heroku-to-aws" / "references" / "shared" / "schema-discover-heroku.md"
PRICING = PLUGIN_ROOT / "skills" / "shared" / "pricing" / "aws-infra-pricing.json"
VENDORED_PRICING = PLUGIN_ROOT / "skills" / "heroku-to-aws" / "references" / "vendored" / "pricing" / "aws-infra-pricing.json"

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
        assert "heroku " in cells[1] or "config." in cells[1] or "apps[]." in cells[1], f"no discovery source: {cells[0]}"
        assert len(cells[2]) > 20 and len(cells[3]) > 20, f"thin row: {cells[0]}"
    assert "devcenter.heroku.com/articles/private-spaces" in table, "cites the feature list"
    assert "may not claim parity for the VPN or DNS Service Discovery rows" in table


def test_design_alb_entry_carries_waf_and_trusted_ip_ranges() -> None:
    text = DESIGN.read_text(encoding="utf-8")
    alb_rule = _section(text, "6. **ALB for web process types**", "7. Append entries")
    assert "WAF web ACL from tf-best-practices" in alb_rule
    assert "`aws_config.trusted_ip_ranges`" in alb_rule and "3D.1" in alb_rule
    # The two inputs come from Discover, not from the operator, and Express is named as the exception.
    assert "`internal_routing` is `true`" in alb_rule and '"scheme": "internal"' in alb_rule
    assert "config.trusted_ip_ranges" in alb_rule and "express_alb_no_waf" in alb_rule
    eb_rule = _section(text, "5. **Append to `services[]`**", "6. **Multi-instance non-web safety check**") if "5. **Append to `services[]`**" in text else text
    assert "The same two fields go on an Elastic Beanstalk web entry" in alb_rule
    assert "add the two Private Space inputs from 3D.1 exactly as the Fargate ALB entry does" in text


def test_terraform_alb_template_associates_the_web_acl() -> None:
    text = "\n".join(path.read_text(encoding="utf-8") for path in (TERRAFORM, TERRAFORM_FARGATE, TERRAFORM_DATABASE))
    compute = _section(text, "## Step 6: Generate `compute.tf`", "## Step 7:")
    hcl = "\n".join(re.findall(r"```hcl\n(.*?)```", compute, re.S))
    assoc = re.search(r'resource "aws_wafv2_web_acl_association" "<app_sanitized>_web" \{(.*?)\}', hcl, re.S)
    assert assoc, "ALB template must associate the web ACL"
    assert "aws_lb.<app_sanitized>_web.arn" in assoc.group(1) and "aws_wafv2_web_acl.app.arn" in assoc.group(1)
    assert "trusted_ip_ranges" in compute and "priority-0" in compute
    assert "app_restricted_<n>" in compute and "scheme: internal" in compute
    beanstalk_text = BEANSTALK.read_text(encoding="utf-8")
    beanstalk = beanstalk_text[beanstalk_text.index("## Step 6.5: Generate `beanstalk.tf`"):]
    eb_hcl = "\n".join(re.findall(r"```hcl\n(.*?)```", beanstalk, re.S))
    assert 'data "aws_lb"' not in eb_hcl, "EB reports the ALB ARN in load_balancers[0]; a lookup by name fails at apply"
    assoc_eb = re.search(r'resource "aws_wafv2_web_acl_association" "<app_name>_<process_type>" \{(.*?)\}', eb_hcl, re.S)
    assert assoc_eb and "aws_elastic_beanstalk_environment.<app_name>_<process_type>.load_balancers[0]" in assoc_eb.group(1)
    # LoadBalancerType = application must be set for every web environment, outside the Route 53 block.
    lbt = eb_hcl.index('name      = "LoadBalancerType"')
    r53 = eb_hcl.index("# {{IF has_route53_dns}}", eb_hcl.index('# {{IF process_type == "web"}}'))
    assert lbt < r53, "LoadBalancerType = application is gated on Route 53; without it EB builds a classic LB that WAFv2 cannot attach to"
    assert 'name      = "ELBScheme"' in eb_hcl and "PRIVATE subnet IDs" in eb_hcl, "an Internal Routing EB app needs an internal load balancer"
    assert '# {{IF aws_config.scheme != "internal"}}' in eb_hcl, "an internal EB load balancer gets no WAF association"
    security = _section(text, "## Step 5: Generate `security.tf`", "### Private Space Migration")
    assert "Elastic Beanstalk web environment" in security
    assert "`aws_wafv2_web_acl.app`" in security and "tf-best-practices § Internet-facing ALB" in security
    assert "aws_wafv2_ip_set" in security and "default action **allow**" in security
    assert "not_statement { or_statement { ... } }" in security and "action { block {} }" in security
    assert "never use a priority-0 allow" in security and "one ACL never merges lists" in security
    assert "default `[]`" in security, "trusted_ip_ranges must always be declared when a space exists"
    # Heroku's default list is unrestricted; WAF rejects /0 and one IP set cannot mix versions.
    # Per-family normalization: ::/0 alone must not loosen the IPv4 allowlist (IPv4-only load balancers).
    assert "**per address family**" in security and "only when it contained `0.0.0.0/0`" in security
    assert '[\"192.0.2.0/26\", \"::/0\"]` is a restricted list whose IPv4 set holds `192.0.2.0/26`' in security
    assert '[\"0.0.0.0/0\", \"::/0\"]` are unrestricted' in security
    assert "treat it as empty" not in security
    assert "rejecting any `/0` prefix" in security
    assert 'variable "trusted_ip_ranges_<n>"' in security, "each distinct list needs its own input"
    assert "trusted_<n>_v4" in security and "trusted_<n>_v6" in security and 'ip_address_version = "IPV4"' in security
    assert "ALB entries and Elastic Beanstalk web entries alike" in security
    assert "each EB web environment (`generate-terraform-beanstalk.md`)" in security
    outputs = _section(text, "## Step 3: Generate `outputs.tf`", "## Step 4")
    assert 'output "nat_gateway_public_ips"' in outputs and "aws_eip.nat.public_ip" in outputs
    assert '{{IF vpc_design.mode != "existing_vpc"}}' in outputs
    assert 'output "waf_web_acl_arn"' in outputs, "the Express note needs an ACL ARN to hand to associate-web-acl"
    assert "or an ECS Express web formation" in security, "an Express-only estate still needs the shared ACL to associate by hand"
    express = _section(text, "**Express Mode rules:**", "## Step 7:")
    assert "express_alb_no_waf" in express and "no WAF web ACL" in express


def test_docs_checklist_is_gated_on_has_private_space_and_defines_the_flag() -> None:
    text = DOCS.read_text(encoding="utf-8")
    # The flag and `space_name` are defined in the flags file the guide worker loads before generate-docs.md.
    flags = DESIGN_FLAGS.read_text(encoding="utf-8")
    flag_row = next(ln for ln in flags.splitlines() if ln.startswith("| Private Space present"))
    assert 'resource_type == "space"' in flag_row and "`has_private_space = true`" in flag_row
    assert "- `space_name` —" in flags
    network = _section(text, "### Network Requirements", "### Application Preparation")
    assert "{{IF has_private_space}}" in network and "{{ENDIF}}" in network
    gated = _section(network, "{{IF has_private_space}}", "{{ENDIF}}")
    assert "heroku spaces:info --space {{space_name}}" in gated
    assert "heroku spaces:trusted-ips --space {{space_name}}" in gated
    assert "Elastic IP" in gated and "allowlist" in gated
    assert "trusted_ip_ranges" in gated
    assert "keep the Heroku IPs allowlisted until rollback is ruled out" in gated
    assert "terraform output nat_gateway_public_ips" in gated and "existing_vpc" in gated
    assert "re-running Generate" in gated, "a tfvars value alone cannot add the restricted ACL"
    assert "apps[].internal_routing == true" in gated and "private_space_vpn_not_designed" in gated
    assert "deferred items (design-mapping 3D.1)" not in gated, "Internal Routing is designed, not deferred"


def test_discover_captures_the_private_space_inputs_design_reads() -> None:
    """The three 3D.1 inputs (trusted IPs, VPN connections, Internal Routing) have a producer in Discover."""
    capture = CAPTURE.read_text(encoding="utf-8")
    assert "heroku spaces:trusted-ips -s <space> --json" in capture
    assert "heroku spaces:vpn:connections -s <space> --json" in capture
    assert "the normal value is Heroku's default `0.0.0.0/0`" in capture
    live = DISCOVER_LIVE.read_text(encoding="utf-8")
    assert "`trusted_ip_ranges` = the CIDR list" in live and "never omitted" in live
    assert "`vpn_connections` = one `{ \"name\", \"public_ip\" }`" in live
    assert "| `internal_routing` | `internal_routing`" in live
    schema = SCHEMA.read_text(encoding="utf-8")
    assert "| `trusted_ip_ranges` | string[]" in schema and "| `vpn_connections`   | object[]" in schema
    assert "| `internal_routing`       | boolean" in schema
    assemble = ASSEMBLE.read_text(encoding="utf-8")
    assert "`private_space_vpn_not_designed`" in assemble
    assert "`aws_config.scheme == \"internal\"`" in assemble and "`aws_config.trusted_ip_ranges` equal to it" in assemble
    assert "Elastic Beanstalk web entry" in assemble, "the postconditions must cover the default EB target too"


def test_estimate_prices_the_waf_acl() -> None:
    text = ESTIMATE.read_text(encoding="utf-8")
    row = next(ln for ln in text.splitlines() if ln.startswith("| **WAF web ACL**"))
    assert "`waf.web_acl_monthly`" in row and "`waf.rule_monthly`" in row and "`waf.per_million_requests`" in row
    assert "one per distinct effective `aws_config.trusted_ip_ranges` list" in row
    assert "`::/0` alone is dropped and the rest of the list still counts" in row
    assert "Express-managed ALBs carry no ACL" in row
    assert "the shared ACL has 3 rules" in row and "restricted ACL has 4" in row
    import json
    waf = json.loads(PRICING.read_text(encoding="utf-8"))["waf"]
    assert waf["web_acl_monthly"] == 5.0 and waf["rule_monthly"] == 1.0 and waf["per_million_requests"] == 0.6
    assert "awswaf" in waf["_comment"] and "Verified" in waf["_comment"], "rates must be sourced, not asserted"
    assert json.loads(VENDORED_PRICING.read_text(encoding="utf-8"))["waf"] == waf, "vendored copy out of sync"
