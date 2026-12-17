"""Contract: storage, I/O and per-GB rates take a measured line factor, not a borrowed family factor.

`region_multipliers.factors` are family factors measured on a basket of hourly instance rates.
Applied to every line of a family they overstate some lines and understate others: for
ap-southeast-1 Aurora storage and I/O are x1.10 against a database factor of 1.57, EBS gp3 is
x1.20 and was left at us-east-1, and NAT per GB is x1.31 against a networking factor of 1.22.
`region_multipliers.lines`, `line_factors` and `_line_evidence` carry the measured ratios;
`tools/region-line-rates.py` produces them from the AWS Price List API and these tests recompute
every factor from the recorded rates, so a hand edit cannot drift.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
PRICING = SKILLS / "shared" / "pricing" / "aws-infra-pricing.json"
SCRIPT = PLUGIN_ROOT / "tools" / "region-line-rates.py"
SCHEMA = SKILLS / "shared" / "estimate" / "estimation-infra.schema.json"
RENDER_SCHEMA = SKILLS / "render-to-aws" / "references" / "shared" / "schema-render-estimation-infra.json"
PRICING_MODE = SKILLS / "shared" / "estimate" / "pricing-mode.md"
GCP_CACHE = SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md"
BASIS = "us-east-1"


def _data() -> dict:
    return json.loads(PRICING.read_text(encoding="utf-8"))


def _mult() -> dict:
    return _data()["region_multipliers"]


def _script():
    spec = importlib.util.spec_from_file_location("region_line_rates", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _lookup(data: dict, dotted: str):
    node = data
    for part in dotted.split("."):
        node = node[part]
    return node


def test_line_factors_are_recomputed_from_the_recorded_rates() -> None:
    m = _mult()
    evidence, factors = m["_line_evidence"], m["line_factors"]
    assert set(evidence) == set(factors) == set(m["factors"]), "every Region with a family factor has line evidence"
    base = evidence[BASIS]
    assert set(base) == set(m["lines"])
    for region, rates in evidence.items():
        assert set(rates) == set(m["lines"]), region
        for line, rate in rates.items():
            assert round(rate / base[line], 2) == factors[region][line], (region, line)
            assert 0.9 <= factors[region][line] <= 2.5, (region, line)
    assert all(v == 1.0 for v in factors[BASIS].values())


def test_each_line_names_real_pricing_keys_and_its_basis_rate_is_the_files_own() -> None:
    data = _data()
    base = data["region_multipliers"]["_line_evidence"][BASIS]
    for line, keys in data["region_multipliers"]["lines"].items():
        assert keys, line
        for key in keys:
            _lookup(data, key)  # KeyError when a key was renamed in the pricing file
        # the first key is the measured rate itself; later keys are estimates derived from it
        assert _lookup(data, keys[0]) == base[line], (line, keys[0], _lookup(data, keys[0]), base[line])


def test_a_line_with_a_factor_is_not_also_listed_as_unmultiplied() -> None:
    m = _mult()
    unmultiplied = m["unmultiplied"].split(":")[0]
    names = {n.strip() for n in unmultiplied.split(",")}
    for keys in m["lines"].values():
        for key in keys:
            parts = key.split(".")
            section = parts[1] if parts[0] == "fast_path_services" else parts[0]
            assert section not in names, (key, section)


def test_the_borrowed_family_factor_is_not_what_storage_and_io_lines_get() -> None:
    """The case this exists for: Singapore Aurora storage is x1.10, not the database factor 1.57."""
    m = _mult()
    sg, fam = m["line_factors"]["ap-southeast-1"], m["factors"]["ap-southeast-1"]
    assert sg["aurora_postgresql_storage"] == 1.10 and fam["database"] == 1.57
    assert sg["aurora_postgresql_io"] == 1.10
    assert sg["rds_postgresql_storage"] == 1.20
    assert sg["ebs_gp3"] == 1.20, "EBS was left at us-east-1 before"
    assert sg["nat_gateway_per_gb"] == 1.31 > fam["networking"], "NAT per GB is dearer than the NAT/ALB hour mean"


def test_the_script_catalog_matches_the_pricing_file_and_splice_reproduces_it_exactly() -> None:
    mod = _script()
    m = _mult()
    assert {line: list(spec["pricing_keys"]) for line, spec in mod.LINES.items()} == m["lines"]
    raw = PRICING.read_text(encoding="utf-8")
    # The committed blocks are the script's own output for the committed evidence.
    assert mod.splice(raw, m["_line_evidence"]) == raw
    # Splicing again is idempotent and touches nothing before region_multipliers.
    again = mod.splice(mod.splice(raw, m["_line_evidence"]), m["_line_evidence"])
    assert again == raw
    head = raw[: raw.index('"region_multipliers"')]
    assert again.startswith(head)


def test_splice_refuses_a_file_where_region_multipliers_is_not_last() -> None:
    mod = _script()
    broken = _data()
    broken["trailing_key"] = {}
    text = json.dumps(broken, indent=2) + "\n"
    try:
        mod.splice(text, _mult()["_line_evidence"])
    except RuntimeError as exc:
        assert "last key" in str(exc)
    else:
        raise AssertionError("splice() must not guess where to insert")


def test_pricing_mode_and_both_schemas_carry_line_factors() -> None:
    pm = PRICING_MODE.read_text(encoding="utf-8")
    assert "region_multipliers.lines" in pm and "region_multipliers.line_factors" in pm
    assert '"line_factors": {line: factor}' in pm
    shared = json.loads(SCHEMA.read_text(encoding="utf-8"))["properties"]["pricing_source"]
    lf = shared["properties"]["region_factor"]["properties"]["line_factors"]
    assert lf["type"] == "object" and lf["additionalProperties"]["maximum"] == 3
    render = json.loads(RENDER_SCHEMA.read_text(encoding="utf-8"))["properties"]["pricing_source"]
    assert render == shared, "render mirrors the shared pricing_source schema"
    for skill in ("azure-to-aws", "heroku-to-aws", "render-to-aws"):
        assert (SKILLS / skill / "references" / "vendored" / "estimate" / "pricing-mode.md").read_bytes() == PRICING_MODE.read_bytes()
        vendored = SKILLS / skill / "references" / "vendored" / "pricing" / "aws-infra-pricing.json"
        assert vendored.read_bytes() == PRICING.read_bytes(), skill


def test_gcp_pricing_cache_line_table_equals_the_shared_line_factors() -> None:
    """gcp-to-aws does not vendor the pricing file; its Line factors table must equal line_factors."""
    cache = GCP_CACHE.read_text(encoding="utf-8")
    section = cache.split("## Target-Region factors", 1)[1].split("\n## ", 1)[0]
    second = section.split("**Line factors** (second table", 1)[1]
    rows = re.findall(r"^\| `([a-z0-9-]+)` \| ([0-9.]+) \| ([0-9.]+) \| ([0-9.]+) \| ([0-9.]+) \| ([0-9.]+) \| ([0-9.]+) \|$", second, re.M)
    columns = ["aurora_postgresql_storage", "aurora_postgresql_io", "rds_postgresql_storage", "ebs_gp3", "nat_gateway_per_gb", "s3_standard_storage"]
    table = {r[0]: dict(zip(columns, map(float, r[1:]))) for r in rows}
    expected = {region: {c: lf[c] for c in columns} for region, lf in _mult()["line_factors"].items()}
    assert table == expected
    gcp = (SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra.md").read_text(encoding="utf-8") + (SKILLS / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate-infra-region-rates.md").read_text(encoding="utf-8")
    assert "Line factors" in gcp and "region_factor.line_factors" in gcp


def test_no_surface_still_describes_only_family_factors() -> None:
    """Stale-form sweep: every skill-side description of Step 0c now says family and line factors."""
    surfaces = [
        "shared/workshop/workshop-invariants.md",
        "heroku-to-aws/references/phases/workshop/workshop-sheet.md",
        "heroku-to-aws/references/phases/workshop/workshop-compare.md",
        "gcp-to-aws/references/phases/workshop/workshop-sheet.md",
        "gcp-to-aws/references/shared/schema-workshop-scenarios.md",
        "azure-to-aws/references/phases/workshop/workshop-sheet.md",
        "azure-to-aws/references/shared/schema-workshop-scenarios.md",
        "azure-to-aws/references/phases/estimate/estimate.md",
        "render-to-aws/references/phases/workshop/workshop-sheet.md",
        "render-to-aws/references/phases/workshop/workshop-compare.md",
        "render-to-aws/references/phases/estimate/estimate-infra.md",
        "heroku-to-aws/SKILL.md",
    ]
    for rel in surfaces:
        text = " ".join((SKILLS / rel).read_text(encoding="utf-8").split())
        assert "line factor" in text or "line or family factor" in text, rel
        assert "family factor" not in text.replace("line or family factor", ""), rel
    report_surfaces = [
        "heroku-to-aws/references/phases/generate/generate-report.md",
        "gcp-to-aws/references/phases/generate/generate-artifacts-report.md",
        "azure-to-aws/references/phases/generate/generate-artifacts-report.md",
        "render-to-aws/references/phases/generate/generate-artifacts-report.md",
        "render-to-aws/references/shared/report-decision-core.md",
        "gcp-to-aws/references/shared/report-decision-core.md",
    ]
    for rel in report_surfaces:
        text = (SKILLS / rel).read_text(encoding="utf-8")
        assert "with the recorded factors" not in text, rel
        assert "recorded family and line factors" in text, rel
    core = (SKILLS / "shared" / "report" / "report-decision-core.md").read_text(encoding="utf-8")
    assert "any line factors the artifact recorded" in core


def test_the_gcp_unmultiplied_bullet_names_the_s3_rows_that_have_no_line_factor_and_not_the_ones_that_do() -> None:
    """S3 Standard storage and EBS have line factors, so the bullet may not list them. Every other S3 row has no rule
    of its own, so the bullet must name it, or it falls under no Region rule at all."""
    cache = GCP_CACHE.read_text(encoding="utf-8")
    bullet = next(line for line in cache.splitlines() if line.startswith("- **Unmultiplied**"))
    assert not re.search(r"\bEBS\b", bullet), "EBS has a line factor but is listed as unmultiplied"
    listed = bullet.replace("only S3 Standard storage has a line factor", "")
    assert not re.search(r"S3 Standard (storage|\()", listed), "S3 Standard storage has a line factor but is listed as unmultiplied"
    for row in ("S3 requests", "Standard-IA", "Glacier", "retrieval"):
        assert row in bullet, f"{row} has no Region rule: it is neither a line factor nor named as unmultiplied"
    s3 = cache[cache.index("### S3"):cache.index("## Networking")]
    for row in ("Standard (first 50 TB)", "Standard-IA", "Glacier Flexible Retrieval", "PUT per 1K", "GET per 1K", "S3-IA retrieval per GB", "Glacier retrieval per GB"):
        assert row in s3, row


def test_update_refuses_a_partial_run_that_would_rewrite_line_factors_for_only_some_regions() -> None:
    tool = _script()
    regions = tool.factor_regions()
    full = {r: {line: {} for line in tool.LINES} for r in regions}
    assert tool.incomplete(full, regions) == []
    problems = tool.incomplete({r: full[r] for r in regions[:2]}, regions)
    assert problems and "no evidence for" in problems[0] and regions[-1] in problems[0]
    assert any(tool.BASIS in p for p in tool.incomplete({r: full[r] for r in regions if r != tool.BASIS}, regions))
    short = {**full, regions[1]: {k: v for k, v in full[regions[1]].items() if k != next(iter(tool.LINES))}}
    assert any("lacks" in p for p in tool.incomplete(short, regions))
    # the other direction: a Region outside the factor table, or a line the catalog does not define, is refused too
    extra = {**full, "cn-north-1": {line: {} for line in tool.LINES}}
    assert any("outside region_multipliers.factors" in p and "cn-north-1" in p for p in tool.incomplete(extra, regions))
    stray = {**full, tool.BASIS: {**full[tool.BASIS], "made_up_line": {}}}
    assert any("lines the catalog does not define" in p and "made_up_line" in p for p in tool.incomplete(stray, regions))
    assert tool.incomplete({**full, "cn-north-1": full[regions[0]]}, regions) != []
