"""Text + schema contract: NAT data processing is priced from a stated, visible quantity.

gcp, azure and heroku estimates priced "a data processing estimate" for the NAT gateway without
saying what volume they assumed, so the per-GB meter (the usual first-bill surprise after a PaaS
migration) was invisible in the report. The shared estimation schema gains `usage_assumptions[]`,
the shared report renders it under exec-assumptions, the three skills state the 100 GB/month
default and write the entry, and render (whose rules forbid assumed quantities) names the meter
as a `no_quantity` line instead.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
SHARED_SCHEMA = SKILLS / "shared" / "estimate" / "estimation-infra.schema.json"
RENDER_SCHEMA = SKILLS / "render-to-aws" / "references" / "shared" / "schema-render-estimation-infra.json"
REPORT_CORE = SKILLS / "shared" / "report" / "report-decision-core.md"
DEFAULT_SKILLS = {
    "gcp-to-aws": SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md",
    "azure-to-aws": SKILLS / "azure-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md",
    "heroku-to-aws": SKILLS / "heroku-to-aws" / "references" / "phases" / "estimate" / "estimate-cost-engine.md",
}


def _usage_schema(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["properties"]["usage_assumptions"]


@pytest.mark.parametrize("path", [SHARED_SCHEMA, RENDER_SCHEMA])
def test_usage_assumptions_schema_shape(path: Path) -> None:
    ua = _usage_schema(path)
    item = ua["items"]
    assert set(item["required"]) == {"line", "metric", "value", "unit", "source"}
    assert item["additionalProperties"] is False
    assert item["properties"]["source"]["enum"] == ["measured", "user", "default"]
    assert item["properties"]["value"]["type"] == "number"


def test_render_schema_keeps_shared_definition_verbatim() -> None:
    assert _usage_schema(RENDER_SCHEMA) == _usage_schema(SHARED_SCHEMA)


def test_schema_accepts_the_default_nat_entry_and_rejects_bad_source() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SHARED_SCHEMA.read_text(encoding="utf-8"))
    good = {"phase": "estimate", "pricing_source": {"status": "cached"}, "complexity_tier": "low",
            "recommendation": "x", "projected_costs": {"aws_monthly_premium": 1, "aws_monthly_balanced": 1, "aws_monthly_optimized": 1},
            "usage_assumptions": [{"line": "nat_gateway", "metric": "data_processed", "value": 100, "unit": "GB/month", "source": "default", "note": "n"}]}
    validator = jsonschema.Draft202012Validator(schema) if hasattr(jsonschema, "Draft202012Validator") else jsonschema.Draft7Validator(schema)
    errs = [e for e in validator.iter_errors(good) if "usage_assumptions" in list(map(str, e.absolute_path))]
    assert not errs, [e.message for e in errs]
    bad = json.loads(json.dumps(good)); bad["usage_assumptions"][0]["source"] = "guess"
    assert any("usage_assumptions" in list(map(str, e.absolute_path)) for e in validator.iter_errors(bad))


def test_gcp_fenced_example_carries_the_entry() -> None:
    text = (SKILLS / "gcp-to-aws" / "references" / "shared" / "schema-estimate-infra.md").read_text(encoding="utf-8")
    i = text.index("## estimation-infra.json schema")
    block = re.search(r"```json\n(.*?)```", text[i:], re.S).group(1)
    data = json.loads(block)
    entry = data["usage_assumptions"][0]
    assert entry["line"] == "nat_gateway" and entry["metric"] == "data_processed" and entry["source"] == "default"


@pytest.mark.parametrize("skill", sorted(DEFAULT_SKILLS))
def test_skill_estimate_states_the_nat_default_and_writes_the_entry(skill: str) -> None:
    text = DEFAULT_SKILLS[skill].read_text(encoding="utf-8")
    nat_rows = [ln for ln in text.splitlines() if "100 GB/month per NAT gateway" in ln]
    assert len(nat_rows) == 1, f"{skill}: NAT row must state the default exactly once"
    row = nat_rows[0]
    assert "`usage_assumptions[]`" in row and '`line: "nat_gateway"`' in row and '`metric: "data_processed"`' in row
    assert 'source: "default"' in row and "measured or user-stated" in row


def test_render_attaches_the_meter_to_the_vpc_owning_line_not_a_default() -> None:
    text = (SKILLS / "render-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8")
    assert "There is no separate NAT line." in text
    assert "`render.project` mapping when present, else the public web service" in text
    assert '"component": "NAT Gateway data processing", "exclusion_reason": "no_quantity", "evidence_sufficient": false' in text
    assert "never assumed" in text
    assert "100 GB/month" not in text, "render must not take the default; its rules forbid assumed quantities"


def test_render_nat_bearing_line_shape_passes_the_pricing_coverage_rules() -> None:
    """The representation above is legal under render's own line rules (tests/test_render_pricing_coverage.py)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("rpc", PLUGIN_ROOT / "tests" / "test_render_pricing_coverage.py")
    rpc = importlib.util.module_from_spec(spec); spec.loader.exec_module(rpc)
    scenario = {"unpriced_line_ids": [], "is_floor": True}
    line = {"line_id": "line-project", "source_resource_id": "rr-project",
            "aws_service": "AWS account and VPC environment strategy + NAT Gateway",
            "monthly_amount": 32.85, "pricing_source": "cached", "confidence": "deterministic",
            "exclusion_reason": None, "evidence_sufficient": True,
            "unpriced_components": [{"component": "NAT Gateway data processing", "exclusion_reason": "no_quantity", "evidence_sufficient": False}]}
    assert rpc.null_line_errors(line, scenario, {"pricing", "no_cost"}) == []
    assert rpc.null_line_errors({**line, "unpriced_components": []}, {"unpriced_line_ids": [], "is_floor": False}, {"pricing", "no_cost"}) == []
    assert rpc.null_line_errors({**line, "unpriced_components": [{"component": "NAT Gateway data processing", "exclusion_reason": "no_rate", "evidence_sufficient": False}]}, scenario, {"pricing", "no_cost"})
    assert "NAT Gateway" in rpc.RATE_MAP["components"] or any("NAT Gateway" in k for k in rpc.RATE_MAP.get("components", {})), "rate map must price the NAT Gateway component"




def test_render_nat_only_design_projects_component_into_every_floor() -> None:
    """A NAT-only design must remain a floor after estimate projection."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("render_pipeline_harness", PLUGIN_ROOT / "tests" / "render_pipeline_harness.py")
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    design = {"mappings": [{
        "source_resource_id": "rr-project",
        "render_kind": "render.project",
        "aws_service": "AWS account and VPC environment strategy",
        "confidence": "deterministic",
    }]}
    estimate = harness.estimate_from_design(design)
    for scenario in estimate["scenarios"].values():
        assert scenario["is_floor"] is True
        assert scenario["unpriced_line_ids"] == []
        assert scenario["unpriced_components"] == [{
            "component": "NAT Gateway data processing",
            "exclusion_reason": "no_quantity",
            "evidence_sufficient": False,
        }]


def test_report_core_renders_usage_assumptions_and_is_vendored() -> None:
    text = REPORT_CORE.read_text(encoding="utf-8")
    sec = text[text.index("## What this assessment rests on"):text.index("## Readability")]
    assert "**Usage assumed behind metered lines**" in sec and "`usage_assumptions[]`" in sec
    assert "Line · Assumed · Source · Why it matters" in sec
    assert "`no_quantity` line instead" in sec, "render's path must be named so the two rules do not contradict"
    for skill in ("gcp-to-aws", "azure-to-aws", "heroku-to-aws", "render-to-aws"):
        vendored = SKILLS / skill / "references" / "vendored" / "report" / "report-decision-core.md"
        assert vendored.read_bytes() == REPORT_CORE.read_bytes(), skill


def test_heroku_assembler_carries_usage_assumptions_through() -> None:
    """heroku's assembler lists the cost-engine fields it preserves; an unlisted field is dropped."""
    text = (SKILLS / "heroku-to-aws" / "references" / "phases" / "estimate" / "estimate-assemble.md").read_text(encoding="utf-8")
    assert "`usage_assumptions[]` array unchanged" in text
