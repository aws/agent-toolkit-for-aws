"""Contract: every infra estimate prices the WAF web ACL the generated stack carries.

tf-best-practices (#817) puts a REGIONAL web ACL with three managed rule groups on every
internet-facing ALB. The shared pricing file has the `waf` rates (#819 adds the same block
for heroku). gcp, azure and render estimates must price it, or the estimate and the
Terraform disagree by about $8/month plus requests on every public web stack.
"""
from __future__ import annotations

import json
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent / "skills"


def test_shared_pricing_has_the_waf_rates() -> None:
    d = json.loads((SKILLS / "shared" / "pricing" / "aws-infra-pricing.json").read_text(encoding="utf-8"))
    waf = d["waf"]
    assert (waf["web_acl_monthly"], waf["rule_monthly"], waf["per_million_requests"]) == (5.0, 1.0, 0.6)
    for skill in ("azure-to-aws", "heroku-to-aws", "render-to-aws"):
        v = json.loads((SKILLS / skill / "references" / "vendored" / "pricing" / "aws-infra-pricing.json").read_text(encoding="utf-8"))
        assert v["waf"] == waf, skill


def test_gcp_and_azure_estimate_rows_price_three_rules_and_requests() -> None:
    gcp = (SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8")
    row = next(ln for ln in gcp.splitlines() if ln.startswith("| Security (WAF)"))
    azure = (SKILLS / "azure-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8")
    row2 = next(ln for ln in azure.splitlines() if ln.startswith("| **WAF web ACL**"))
    for r in (row, row2):
        assert "`waf.web_acl_monthly` + 3 × `waf.rule_monthly`" in r and "`waf.per_million_requests`" in r
        assert "1M requests/month (assumed, no measured volume)" in r, "an assumed request volume must be stated in the line's calculation"
        assert "Express Mode" in r or "express" in r
    assert "including each LoadBalanced" in row
    assert "minus LoadBalanced" not in row
    eb = next(ln for ln in gcp.splitlines() if ln.startswith("| Compute (Elastic Beanstalk)"))
    assert "waf." not in eb


def test_gcp_pricing_cache_carries_the_waf_section() -> None:
    cache = (SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md").read_text(encoding="utf-8")
    sec = cache[cache.index("### AWS WAF (REGIONAL web ACL)"):cache.index("## Security Baseline")]
    assert "$5.00" in sec and "$1.00" in sec and "$0.60" in sec


def test_render_prices_waf_as_a_component_of_the_web_line() -> None:
    rate_map = json.loads((SKILLS / "render-to-aws" / "knowledge" / "estimate" / "render-service-rate-map.json").read_text(encoding="utf-8"))
    assert rate_map["components"]["AWS WAF web ACL"] == {"pricing": "waf"}
    text = (SKILLS / "render-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8")
    assert "`AWS WAF web ACL` as a component of the public web service's line" in text
    assert 'aws_config.ecs_mode` is `"express"`' in text
    # The omitted WAF request charge is carried by `is_floor` and the explanation, not by a
    # line-level component entry; the NAT data-processing meter (same paragraph) is the one
    # component render records that way, and render's schema defines the field for it.
    waf = text[text.index("The WAF web ACL ("):text.index("never add a field the schema does not define.")]
    assert "unpriced_components" not in waf
    render_schema = json.loads((SKILLS / "render-to-aws" / "references" / "shared" / "schema-render-estimation-infra.json").read_text(encoding="utf-8"))
    assert "unpriced_components" in json.dumps(render_schema)
    assert "set `is_floor` true" in text and "omitted request charge" in text


def test_pricing_file_records_the_2027_waf_pricing_change() -> None:
    """aws.amazon.com/waf/pricing (read 2026-12-01): from 2027-02-01 web ACL and rule charges end;
    $0.01/hour per protected resource + $0.60 per million requests. The refresh must know."""
    pricing = json.loads((SKILLS / "shared" / "pricing" / "aws-infra-pricing.json").read_text(encoding="utf-8"))
    change = pricing["waf_pricing_from_2027_02_01"]
    assert change["effective"] == "2027-02-01"
    assert change["protected_resource_hourly"] == 0.01 and change["per_million_requests"] == 0.6
    assert "web_acl_monthly" in change["_comment"] and "rule_monthly" in change["_comment"]
    cache = (SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md").read_text(encoding="utf-8")
    assert "From 2027-02-01" in cache and "waf_pricing_from_2027_02_01" in cache

