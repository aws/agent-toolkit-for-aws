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
        assert "Express Mode" in r


def test_gcp_pricing_cache_carries_the_waf_section() -> None:
    cache = (SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md").read_text(encoding="utf-8")
    sec = cache[cache.index("### AWS WAF (REGIONAL web ACL)"):cache.index("## Security Baseline")]
    assert "$5.00" in sec and "$1.00" in sec and "$0.60" in sec


def test_render_prices_waf_as_a_component_of_the_web_line() -> None:
    rate_map = json.loads((SKILLS / "render-to-aws" / "knowledge" / "estimate" / "render-service-rate-map.json").read_text(encoding="utf-8"))
    assert rate_map["components"]["AWS WAF web ACL"] == {"pricing": "waf"}
    text = (SKILLS / "render-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8")
    assert "`AWS WAF web ACL` as a component of the public web service's line" in text
    assert "never an assumed number" in text
