"""Contract: the shared pricing file carries per-Region factors and every estimate applies them.

aws-infra-pricing.json is us-east-1 only. Until now a design targeting another Region was
priced at us-east-1 numbers with a warning. `region_multipliers` adds basket-derived family
factors; pricing-mode.md Step 0c (vendored into azure, heroku, render) and gcp's Pricing Mode
section tell the estimator to apply them and record `pricing_source.region_factor`.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
PRICING = SKILLS / "shared" / "pricing" / "aws-infra-pricing.json"
SCHEMA = SKILLS / "shared" / "estimate" / "estimation-infra.schema.json"
RENDER_SCHEMA = SKILLS / "render-to-aws" / "references" / "shared" / "schema-render-estimation-infra.json"
PRICING_MODE = SKILLS / "shared" / "estimate" / "pricing-mode.md"
FAMILIES = {"compute", "database", "cache", "networking"}


def _mult() -> dict:
    return json.loads(PRICING.read_text(encoding="utf-8"))["region_multipliers"]


def test_factors_cover_every_family_in_every_listed_region_and_base_is_one() -> None:
    m = _mult()
    assert m["basis_region"] == "us-east-1"
    assert set(m["families"]) == FAMILIES
    for region, fam in m["factors"].items():
        assert set(fam) == FAMILIES, region
        for f, v in fam.items():
            assert 0.9 <= v <= 2.5, (region, f, v)
    assert all(v == 1.0 for v in m["factors"]["us-east-1"].values())
    # evidence rows exist for every factor region
    assert set(m["_evidence"]) == set(m["factors"])


def test_factors_are_the_basket_means_of_the_recorded_evidence() -> None:
    """The factor table is derived data; recompute it from the evidence rows so a hand edit cannot drift."""
    m = _mult()
    base = m["_evidence"]["us-east-1"]
    fam_keys = {"compute": ["fargate_vcpu", "ec2_t3_medium"], "database": ["rds_pg_t4g_medium_multiaz"],
                "cache": ["elasticache_t4g_small_valkey"], "networking": ["nat_hour", "alb_hour"]}
    # A Region with no t4g cache nodes records cache.t3.small instead, measured against the us-east-1 cache.t3.small rate.
    substitute = {"elasticache_t4g_small_valkey": "elasticache_t3_small_valkey"}
    substituted = []
    for region, ev in m["_evidence"].items():
        for fam, keys in fam_keys.items():
            used = [k if k in ev else substitute[k] for k in keys]
            substituted += [region for k in keys if k not in ev]
            ratios = [ev[k] / base[k] for k in used]
            assert round(sum(ratios) / len(ratios), 2) == m["factors"][region][fam], (region, fam)
        assert not ({"elasticache_t4g_small_valkey", "elasticache_t3_small_valkey"} <= set(ev)) or region == "us-east-1", region
    assert substituted == ["me-central-1", "me-south-1"], substituted
    pricing = json.loads(PRICING.read_text(encoding="utf-8"))
    assert base["elasticache_t3_small_valkey"] == pricing["elasticache"]["nodes"]["cache.t3.small"]


def _section_names(text: str) -> set[str]:
    return {part.strip().split(" ")[0] for part in text.split(":")[0].split(",") if part.strip()}


def test_every_priced_family_name_resolves_to_a_pricing_section() -> None:
    d = json.loads(PRICING.read_text(encoding="utf-8"))
    for fam, text in _mult()["families"].items():
        for section in [s.strip() for s in text.split(",")]:
            key = section.split(" ")[0]
            assert key in d or key in d["fast_path_services"], (fam, key)


def test_every_priced_section_is_a_family_or_named_unmultiplied() -> None:
    """A section with rates and neither a family nor an unmultiplied entry has no Step 0c instruction."""
    d = json.loads(PRICING.read_text(encoding="utf-8"))
    classified = set()
    for text in list(_mult()["families"].values()) + [_mult()["unmultiplied"]]:
        classified |= _section_names(text)
    # A section whose rates take a measured line factor (EBS, S3) is classified by `lines`.
    for keys in _mult().get("lines", {}).values():
        for key in keys:
            parts = key.split(".")
            classified.add(parts[1] if parts[0] == "fast_path_services" else parts[0])
    priced = {key for key, value in d.items() if isinstance(value, dict) and not key.startswith("_")
              and key not in {"region_multipliers", "fast_path_services"}}
    priced |= {key for key, value in d["fast_path_services"].items()
               if key != "_comment" and isinstance(value, dict) and "_use" not in value}
    missing = priced - classified
    assert not missing, missing
    # elasticache_memcached has no rates of its own; it redirects at the cache-family table.
    assert "elasticache" in d["fast_path_services"]["elasticache_memcached"]["_use"]


def test_schema_carries_region_factor_and_render_mirrors_it() -> None:
    shared = json.loads(SCHEMA.read_text(encoding="utf-8"))["properties"]["pricing_source"]
    rf = shared["properties"]["region_factor"]
    assert set(rf["required"]) == {"target_region", "basis_region", "applied"}
    assert rf["properties"]["basis_region"] == {"const": "us-east-1"}
    render = json.loads(RENDER_SCHEMA.read_text(encoding="utf-8"))["properties"]["pricing_source"]
    assert render == shared


def test_pricing_mode_step_0c_and_gcp_rule_tell_the_estimator_to_apply_factors() -> None:
    pm = PRICING_MODE.read_text(encoding="utf-8")
    assert "## Step 0c: Price in the target Region" in pm
    assert "region_multipliers.factors[<target_region>]" in pm and "pricing_source.region_factor" in pm
    flat = " ".join(pm.split())
    assert "`rows_at_basis` is above zero" in flat and "replaces no measured row" in flat and "applied = false" in flat
    gcp = (SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8") + (SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra-region-rates.md").read_text(encoding="utf-8")
    assert "**Target-Region pricing.**" in gcp and "pricing_source.region_factor" in gcp and "pricing-regions.md" in gcp
    render = (SKILLS / "render-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8")
    assert ("widens confidence when a row is left at the us-east-1 rate because the Region has no factors, or an applied factor other than 1.00 "
            "replaces no measured row (a row of an unmultiplied service does not widen it)") in render
    defaults = json.loads(
        (SKILLS / "render-to-aws" / "knowledge" / "estimate" / "estimate-defaults.json").read_text(encoding="utf-8")
    )
    assert defaults["region_mismatch"]["widen_accuracy"] == "when_region_has_no_factors_or_unmeasured_factor_other_than_1.00"
    for skill in ("azure-to-aws", "heroku-to-aws", "render-to-aws"):
        vendored = SKILLS / skill / "references" / "vendored" / "estimate" / "pricing-mode.md"
        assert vendored.read_bytes() == PRICING_MODE.read_bytes(), skill


def test_an_unmultiplied_row_does_not_widen_the_accuracy_band() -> None:
    """Rule 4 counts unmultiplied services (CloudWatch, SQS, SNS, ...) in rows_at_basis. They were always priced at
    us-east-1, so they must not widen the band: a us-east-2 design with CloudWatch keeps the base band. Every surface
    that states the widening rule says so, and none widens on rows_at_basis alone."""
    pm = " ".join(PRICING_MODE.read_text(encoding="utf-8").split())
    assert ("Widen `accuracy_confidence` by one step when a row is left at the us-east-1 rate because the Region is in none of the tables, "
            "or when a recorded factor other than 1.00 replaces no measured row (us-east-2 and us-west-2 are 1.00, so the band stays)") in pm
    assert "A row of a service in `region_multipliers.unmultiplied` does not widen the band" in pm
    assert "a us-east-2 design with CloudWatch keeps the base band" in pm
    m = _mult()
    assert "cloudwatch" in m["unmultiplied"] and set(m["factors"]["us-east-2"].values()) == {1.0}
    d = json.loads(PRICING.read_text(encoding="utf-8"))
    for text in (d["_region_warning"], m["_comment"]):
        assert "because the region has no factors" in text and "does not widen it" in text
    gcp = (SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8") + (SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra-region-rates.md").read_text(encoding="utf-8")
    assert "because the Region is not in the table, or a recorded factor other than 1.00 replaces no measured row (a row of an unmultiplied service does not widen it)" in gcp
    stale = ("when `rows_at_basis` is above zero, or when", "one step when `rows_at_basis` is above zero", "when a row is left at us-east-1 or a factor",
             "when a row is left at the us-east-1 rate or a", "when_row_at_basis")
    for path in sorted(SKILLS.rglob("*")):
        if path.is_file() and path.suffix in {".md", ".json"} and "node_modules" not in path.parts:
            text = " ".join(path.read_text(encoding="utf-8", errors="ignore").split())
            for form in stale:
                assert form not in text, (str(path.relative_to(SKILLS)), form)


def test_region_warning_points_at_the_factors() -> None:
    d = json.loads(PRICING.read_text(encoding="utf-8"))
    assert "region_multipliers.factors" in d["_region_warning"]
    assert "never present us-east-1 figures as another region" in d["_region_warning"].lower()


# Every priced ### section under these headings must be named by the family or unmultiplied
# bullets. A new section fails here until it is classified. Source-provider and Bedrock
# sections are not AWS infrastructure rates.
_GCP_CACHE_SECTIONS = {
    "Fargate": "Fargate",
    "Lambda": "Lambda",
    "Elastic Beanstalk": "Elastic Beanstalk",
    "EKS": "EKS",
    "EC2 (On-Demand, Linux, x86)": "EC2",
    "EC2 (On-Demand, Linux, Graviton/ARM64)": "EC2",
    "Aurora PostgreSQL (On-Demand)": "Aurora",
    "Aurora MySQL (On-Demand)": "Aurora",
    "Aurora Serverless v2": "Aurora",
    "RDS PostgreSQL (On-Demand, Multi-AZ)": "RDS PostgreSQL",
    "RDS MySQL (On-Demand, Single-AZ)": "RDS MySQL",
    "DynamoDB (On-Demand)": "DynamoDB",
    "ElastiCache Valkey (On-Demand)": "ElastiCache",
    "S3": "S3",
    "EBS (block storage)": "EBS gp3",
    "Application Load Balancer": "ALB",
    "Network Load Balancer": "NLB",
    "NAT Gateway": "NAT Gateway",
    "VPC": "VPC",
    "Route 53": "Route 53",
    "CloudFront (US/Europe)": "CloudFront",
    "AWS WAF (REGIONAL web ACL)": "WAF",
    "Secrets Manager": "Secrets Manager",
    "KMS": "KMS",
    "CloudWatch": "CloudWatch",
    "X-Ray": "X-Ray",
    "CloudWatch Container Insights (ECS/Fargate)": "CloudWatch Container Insights",
    "SQS": "SQS",
    "SNS": "SNS",
    "EventBridge": "EventBridge",
    "Redshift Serverless": "Redshift Serverless",
    "Athena": "Athena",
    "SageMaker": "SageMaker",
}
_GCP_PRICED_HEADINGS = ("Compute", "Database", "Storage", "Networking", "Supporting Services", "Analytics")


def test_every_gcp_cache_service_section_is_a_family_or_named_unmultiplied() -> None:
    cache = (SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md").read_text(encoding="utf-8")
    bullets = cache.split("## Target-Region factors", 1)[1].split("\n## ", 1)[0]
    found: list[str] = []
    current = ""
    for line in cache.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
        elif line.startswith("### ") and current in _GCP_PRICED_HEADINGS:
            found.append(line[4:].strip())
    assert found == list(_GCP_CACHE_SECTIONS), found
    for heading, token in _GCP_CACHE_SECTIONS.items():
        assert token in bullets, (heading, token)
    assert "every Security Baseline row" in bullets
    assert "regional spread was not measured" in bullets


def test_gcp_pricing_cache_table_equals_the_shared_factors() -> None:
    """gcp-to-aws does not vendor aws-infra-pricing.json; its estimator reads pricing-cache.md.
    The Target-Region factors table there must stay byte-equal in value to region_multipliers."""
    import re

    cache = (SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md").read_text(encoding="utf-8")
    section = cache.split("## Target-Region factors", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| `([a-z0-9-]+)` \| ([0-9.]+) \| ([0-9.]+) \| ([0-9.]+) \| ([0-9.]+) \|$", section, re.M)
    table = {r: {"compute": float(c), "database": float(d), "cache": float(ca), "networking": float(n)} for r, c, d, ca, n in rows}
    assert table == _mult()["factors"]
    gcp = (SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8") + (SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra-region-rates.md").read_text(encoding="utf-8")
    assert "**Target-Region factors** table of `references/shared/pricing-cache.md`" in gcp
    assert "vendored/pricing/aws-infra-pricing.json" not in gcp


def test_cloudtrail_data_events_is_priced_unmultiplied_at_us_east_1() -> None:
    """The vertical-industry layer (compliance-core Part 3b, fintech/healthcare) adds one new priced
    row — CloudTrail **data events** on the records/transaction buckets. It is a per-event meter
    whose regional spread is small (like CloudTrail management events and S3 requests), so it is
    priced at us-east-1 and classified **unmultiplied** — NOT a family or a measured line factor.
    The Target-Region factors "Unmultiplied" bullet names it so the estimator leaves it at the
    us-east-1 rate with the mismatch stated."""
    cache = (SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md").read_text(encoding="utf-8")
    compliance = (SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache-compliance.md").read_text(encoding="utf-8")
    posture = compliance[compliance.index("## Compliance & Security Posture"):]
    assert "### CloudTrail data events" in posture
    assert "priced at us-east-1 (unmultiplied)" in posture
    factors = cache.split("## Target-Region factors", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(factors.split())
    assert "CloudTrail data events" in flat
    assert "priced at us-east-1 with the mismatch stated" in flat
    # It is not a measured region factor of its own (no family/line entry names cloudtrail).
    m = _mult()
    assert "cloudtrail_data_events" not in m.get("lines", {})
    assert not any("cloudtrail" in k for k in m["line_factors"]["us-east-1"])
