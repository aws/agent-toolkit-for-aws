"""Per-Region measured price rows (skills/shared/pricing/regions/<region>.json).

The files are output of tools/region-price-rows.py. CI never calls the Price List API, so these tests
pin what can be checked offline: the us-east-1 entry reproduces the pricing file (which is what
proves each query selects the right SKU), every other entry has the same shape, every Region a
region map can send a user to is present, and Step 0c and both schemas say what the data does.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
PRICING = SKILLS / "shared" / "pricing" / "aws-infra-pricing.json"
REGION_DIR = SKILLS / "shared" / "pricing" / "regions"
SKILLS_WITH_PRICING = ("azure-to-aws", "gcp-to-aws", "heroku-to-aws", "render-to-aws")


def _tool():
    spec = importlib.util.spec_from_file_location("region_price_rows", PLUGIN_ROOT / "tools" / "region-price-rows.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["region_price_rows"] = module
    spec.loader.exec_module(module)
    return module


tool = _tool()
pricing = json.loads(PRICING.read_text())
index = json.loads((REGION_DIR / "index.json").read_text())
regions = {p.stem: json.loads(p.read_text()) for p in sorted(REGION_DIR.glob("*.json")) if p.stem != "index"}


def leaves(tree, prefix=()):
    for key, value in tree.items():
        if isinstance(value, dict):
            yield from leaves(value, prefix + (key,))
        else:
            yield prefix + (key,), value


def at(tree, path):
    for part in path:
        tree = tree[part]
    return tree


# --------------------------------------------------------------------------- the data
def test_every_region_a_region_map_can_send_a_user_to_is_measured() -> None:
    wanted = set(tool.target_regions(pricing))
    assert wanted <= set(regions), sorted(wanted - set(regions))
    assert index["regions"] == sorted(regions)


def test_the_us_east_1_entry_reproduces_the_pricing_file_which_proves_each_query() -> None:
    basis = regions["us-east-1"]
    assert basis["unresolved"] == {}
    mismatched = []
    for path, value in leaves(basis["rates"]):
        expected = at(pricing, path)
        if abs(value - expected) > max(1e-9, abs(expected) * 0.0015):
            mismatched.append((".".join(path), expected, value))
    assert mismatched == []
    assert {p for p, _ in leaves(basis["rates"])} == set(tool.pricing_paths(pricing))


def test_every_region_file_names_itself_and_its_basis_and_date() -> None:
    for region, entry in regions.items():
        assert entry["region"] == region
        assert entry["basis_region"] == "us-east-1"
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["measured_on"]), region
        assert entry["source"].startswith("AWS Price List API")
    assert index["measured_on"] >= max(e["measured_on"] for e in regions.values())
    assert index["as_of"] == min(e["measured_on"] for e in regions.values())
    assert isinstance(index["max_age_days"], int) and index["max_age_days"] > 0


def test_the_staleness_lint_watches_the_region_files() -> None:
    spec = importlib.util.spec_from_file_location("pricing_staleness", PLUGIN_ROOT / "tools" / "pricing-staleness.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert Path("skills/shared/pricing/regions/index.json") in module.CACHES
    last, window, error = module.read_contract(REGION_DIR / "index.json")
    assert error is None and last == index["as_of"] and window == index["max_age_days"]


def test_every_measured_path_is_a_numeric_row_of_the_pricing_file_that_the_tool_knows() -> None:
    known = set(tool.pricing_paths(pricing))
    for region, entry in regions.items():
        for path, value in leaves(entry["rates"]):
            assert path in known, (region, path)
            assert isinstance(at(pricing, path), (int, float)), (region, path)
            assert isinstance(value, (int, float)) and value >= 0, (region, path)


def test_an_unresolved_row_is_a_known_row_and_never_also_measured() -> None:
    known = {".".join(p) for p in tool.pricing_paths(pricing)}
    for region, entry in regions.items():
        measured = {".".join(p) for p, _ in leaves(entry["rates"])}
        assert set(entry["unresolved"]) <= known, region
        assert not (set(entry["unresolved"]) & measured), region
        assert set(entry["unresolved"].values()) <= {"none", "ambiguous"}, region


def test_a_measured_rate_is_within_a_plausible_band_of_the_basis_rate() -> None:
    """A unit slip (per month for per hour, per request for per million) lands far outside this band."""
    basis = regions["us-east-1"]["rates"]
    outliers = []
    for region, entry in regions.items():
        for path, value in leaves(entry["rates"]):
            base = at(basis, path)
            if base == 0:
                if value != 0:
                    outliers.append((region, ".".join(path), base, value))
            elif not 0.4 <= value / base <= 4.0:
                outliers.append((region, ".".join(path), base, value))
    assert outliers == []


def test_most_rows_resolve_in_every_region_so_a_region_is_not_quietly_mostly_unmeasured() -> None:
    total = len(tool.pricing_paths(pricing))
    for region, entry in regions.items():
        assert len(entry["unresolved"]) <= total * 0.35, (region, len(entry["unresolved"]), total)


def test_every_pricing_section_with_a_rate_is_measured_or_named_as_not_measured() -> None:
    measured = {p[0] for p in tool.pricing_paths(pricing)}
    named = {re.split(r"[.\s(]", key)[0] for key in tool.NOT_MEASURED}
    assert named <= set(pricing), sorted(named - set(pricing))
    gaps = []
    for section, node in pricing.items():
        if section.startswith("_") or section == "region_multipliers":
            continue
        if not any(isinstance(v, (int, float)) for _, v in leaves({section: node})):
            continue
        if section not in measured and section not in named:
            gaps.append(section)
    assert gaps == [], f"sections neither measured nor named in NOT_MEASURED: {gaps}"
    assert index["not_measured"] == tool.NOT_MEASURED


def test_the_six_storage_lines_stay_with_line_factors_and_are_not_measured_twice() -> None:
    lines = pricing["region_multipliers"]["lines"]
    keys = {key for pricing_keys in lines.values() for key in pricing_keys}
    assert len(lines) == 6 and "ebs.gp3_per_gb_month" in keys, "the line list moved; revisit which rows each mechanism owns"
    measured = {".".join(p) for p in tool.pricing_paths(pricing)}
    assert not (keys & measured), sorted(keys & measured)


# --------------------------------------------------------------------------- the selection logic, offline
def _product(usage: str, desc: str, *prices: tuple[str, str]) -> dict:
    dims = {f"d{i}": {"beginRange": begin, "pricePerUnit": {"USD": usd}} for i, (begin, usd) in enumerate(prices)}
    return {"product": {"attributes": {"usagetype": usage, "groupDescription": desc}}, "terms": {"OnDemand": {"t": {"priceDimensions": dims}}}}


ALB = "LoadBalancer hourly usage by Application Load Balancer"
TS_ALB = "TS hourly usage by Application Load Balancer"


def test_select_takes_the_one_price_and_scales_it() -> None:
    products = [_product("APS1-LoadBalancerUsage", ALB, ("0", "0.0252000000"))]
    assert tool.select(products, "LoadBalancerUsage", f"^{ALB}$", "0", 730) == ("ok", 18.396)


def test_select_refuses_a_second_sku_at_a_different_price_instead_of_picking_one() -> None:
    products = [_product("LoadBalancerUsage", ALB, ("0", "0.0225")), _product("TS-LoadBalancerUsage", TS_ALB, ("0", "0.005"))]
    assert tool.select(products, "LoadBalancerUsage", r"by Application Load Balancer$", "0", 730)[0] == "ambiguous"
    assert tool.select(products, "LoadBalancerUsage", f"^{ALB}$", "0", 730)[0] == "ok"


def test_select_reports_none_when_the_row_is_not_offered() -> None:
    assert tool.select([], "BoxUsage:t3.micro", None, "0", 1) == ("none", None)
    assert tool.select([_product("APS1-BoxUsage:t3.small", "", ("0", "0.1"))], "BoxUsage:t3\\.micro", None, "0", 1)[0] == "none"


def test_select_reads_the_named_tier() -> None:
    products = [_product("Requests-Tier1", "", ("0", "0.0"), ("1000000", "0.0000005"))]
    assert tool.select(products, "Requests-Tier1", None, "0", 1e6) == ("ok", 0.0)
    assert tool.select(products, "Requests-Tier1", None, "1000000", 1e6) == ("ok", 0.5)


def test_the_region_prefix_is_optional_because_us_east_1_skus_often_have_none() -> None:
    for prefix in ("", "USE1-", "APS1-", "EUC1-", "SAE1-"):
        assert tool.select([_product(f"{prefix}NatGateway-Hours", "", ("0", "0.05"))], "NatGateway-Hours", None, "0", 1)[0] == "ok", prefix
    assert tool.select([_product("Outposts-NatGateway-Hours", "", ("0", "0.05"))], "NatGateway-Hours", None, "0", 1)[0] == "none"


def test_the_real_load_balancer_queries_ignore_the_traffic_steering_sku_with_the_same_usagetype_tail() -> None:
    """TS-LoadBalancerUsage matches a loose description; the shipped specs must not."""
    nlb = "LoadBalancer hourly usage by Network Load Balancer"
    ts_nlb = "TSM hourly usage by Network Load Balancer"
    # us-east-1 SKUs carry no Region prefix, so "TS-" is read as the prefix and the SKU matches the usage tail
    for prefix, price in (("", "0.0225"), ("APS1-", "0.0252")):
        products = [
            _product(f"{prefix}LoadBalancerUsage", ALB, ("0", price)),
            _product(f"{prefix}LoadBalancerUsage", nlb, ("0", price)),
            _product(f"{prefix}TS-LoadBalancerUsage" if prefix else "TS-LoadBalancerUsage", TS_ALB, ("0", "0.005")),
            _product("TS-LoadBalancerUsage", ts_nlb, ("0", "0.005")),
            _product(f"{prefix}Outposts-LoadBalancerUsage", ALB + " on Outposts", ("0", price)),
        ]
        expected = float(f"{float(price) * 730:.10g}")
        for path in ("alb.monthly_fixed", "nlb.monthly_fixed"):
            q = tool.SINGLES[path]
            assert tool.select(products, q["usage"], q["desc"], q["begin"], q["scale"]) == ("ok", expected), (prefix, path)


def test_every_single_row_spec_pins_a_usage_tail_and_the_tiered_ones_name_their_tier() -> None:
    for path, q in tool.SINGLES.items():
        assert q["usage"] and q["service"], path
        node = pricing
        for part in path.split("."):
            node = node[part]
        assert isinstance(node, (int, float)), path
    assert tool.SINGLES["sns.per_million_publishes"]["begin"] == "1000000"
    assert tool.SINGLES["lambda.per_gb_second_x86_over_6b"]["begin"] == "6000000000"


def test_rds_rows_are_chosen_by_instance_type_because_usagetype_shortens_sizes() -> None:
    products = [_product("Multi-AZUsage:db.m6g.xl", "", ("0", "0.636"))]
    assert tool.select(products, tool.TABLES["rds_postgresql.instances"]["usage"], None, "0", 1) == ("ok", 0.636)
    unused = [_product("UnusedBox:db.r6g.xl", "", ("0", "0.519")), _product("InstanceUsageIOOptimized:db.r6g.xl", "", ("0", "0.675"))]
    assert tool.select(unused, tool.TABLES["aurora_postgresql.instances"]["usage"], None, "0", 1)[0] == "none"


# --------------------------------------------------------------------------- the text that uses the data
def _text(rel: str) -> str:
    return (SKILLS / rel).read_text(encoding="utf-8")


def test_step_0c_names_the_regions_file_and_orders_measured_rows_first() -> None:
    text = _text("shared/estimate/pricing-mode.md")
    start = text.index("## Step 0c")
    step = text[start: text.index("## Pricing hierarchy")]
    assert "regions/<target_region>.json" in step or "regions/<region>.json" in step
    order = [step.index(marker) for marker in ("**Measured row.**", "**Line factor.**", "**Family factor.**", "**Basis rate.**")]
    assert order == sorted(order)
    for field in ("measured_rows", "rows_at_basis", "measured_on"):
        assert field in step, field


def test_rule_4_owns_the_unmultiplied_services_so_rows_at_basis_counts_them() -> None:
    text = _text("shared/estimate/pricing-mode.md")
    step = text[text.index("## Step 0c"): text.index("## Pricing hierarchy")]
    rule3 = step[step.index("3. **Family factor.**"): step.index("4. **Basis rate.**")]
    rule4 = step[step.index("4. **Basis rate.**"): step.index("Record it on the artifact")]
    assert "unmultiplied" not in rule3
    assert "region_multipliers.unmultiplied" in rule4 and "`rows_at_basis` counts" in rule4


STALE_FORMS = (
    "a Region the table does not list",
    "A Region the table does not list",
    "an unlisted Region stays",
    "an unlisted Region's totals",
    "when the Region is listed",
    "A region not listed is priced",
    '"unlisted_region"',  # render estimate-defaults key; azure-region-map's "_unlisted_region" is a different rule
    '"listed_region"',
)


def test_no_surface_still_says_an_unlisted_region_stays_on_us_east_1() -> None:
    """Step 0c now measures a Region before it factors it, so a Region without factors can still be priced.
    The stale forms below each survived one sweep; grep every textual form, in every skill and the pricing file."""
    hits = []
    for path in sorted(SKILLS.rglob("*")):
        if not path.is_file() or path.suffix not in {".md", ".json"} or "node_modules" in path.parts or ".venv" in path.parts:
            continue
        if path.parts[-3:-1] == ("pricing", "regions"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for form in STALE_FORMS:
            if form in text:
                hits.append((str(path.relative_to(SKILLS)), form))
    assert hits == [], hits


@pytest.mark.parametrize("schema", [
    "shared/estimate/estimation-infra.schema.json",
    "render-to-aws/references/shared/schema-render-estimation-infra.json",
])
def test_both_estimation_schemas_carry_the_new_region_factor_fields(schema: str) -> None:
    def find(node):
        if isinstance(node, dict):
            if "region_factor" in node:
                return node["region_factor"]
            for value in node.values():
                found = find(value)
                if found:
                    return found
        return None

    props = find(json.loads(_text(schema)))["properties"]
    assert props["measured_rows"]["type"] == "integer" and props["measured_rows"]["minimum"] == 0
    assert props["rows_at_basis"]["type"] == "integer" and props["rows_at_basis"]["minimum"] == 0
    assert props["measured_on"]["type"] == "string"


@pytest.mark.parametrize("schema", [
    "shared/estimate/estimation-infra.schema.json",
    "render-to-aws/references/shared/schema-render-estimation-infra.json",
])
def test_a_measured_region_factor_validates_and_a_malformed_one_does_not(schema: str) -> None:
    jsonschema = pytest.importorskip("jsonschema")

    def find(node):
        if isinstance(node, dict):
            if "region_factor" in node:
                return node["region_factor"]
            for value in node.values():
                found = find(value)
                if found:
                    return found
        return None

    sub = find(json.loads(_text(schema)))
    good = {"target_region": "eu-south-2", "basis_region": "us-east-1", "applied": True, "measured_rows": 14, "rows_at_basis": 3,
            "measured_on": "2026-12-03", "factors": {}, "line_factors": {}}
    jsonschema.validate(good, sub)
    for bad in ({**good, "measured_rows": -1}, {**good, "rows_at_basis": 1.5}, {**good, "measured_on": 20261203},
                {**good, "invented": 1}, {k: v for k, v in good.items() if k != "applied"}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, sub)


@pytest.mark.parametrize("skill", SKILLS_WITH_PRICING)
def test_every_region_file_is_vendored_byte_identically_into_each_skill_that_prices(skill: str) -> None:
    vend = SKILLS / skill / "references" / "vendored" / "pricing" / "regions"
    assert sorted(p.stem for p in vend.glob("*.json")) == sorted(regions)
    readme = (SKILLS / skill / "references" / "vendored" / "README.md").read_text()
    for region in regions:
        assert (vend / f"{region}.json").read_bytes() == (REGION_DIR / f"{region}.json").read_bytes(), region
        assert f"`pricing/regions/{region}.json`" in readme, region
    assert not (vend / "index.json").exists()  # tools and tests read the index; skills read one Region file


# --------------------------------------------------------------------------- gcp's own tables
GCP_CACHE = SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md"
GCP_TABLES = {  # heading in pricing-cache.md -> (overlay table path, first column is the row name)
    "### EC2 (On-Demand, Linux, x86)": ("ec2", "instances"),
    "### Aurora PostgreSQL (On-Demand)": ("aurora_postgresql", "instances"),
    "### RDS PostgreSQL (On-Demand, Multi-AZ)": ("rds_postgresql", "instances"),
    "### ElastiCache Valkey (On-Demand)": ("elasticache", "nodes"),
}


def _gcp_rows(heading: str) -> dict[str, float]:
    text = GCP_CACHE.read_text()
    block = text[text.index(heading):].split("\n### ", 1)[0].split("\n## ", 1)[0]
    rows = {}
    for line in block.splitlines():
        m = re.match(r"\|\s*([a-z0-9.]+)\s*\|\s*\$?([0-9.]+)\s*\|", line)
        if m and m.group(1) not in ("Instance", "Node"):
            rows[m.group(1)] = float(m.group(2))
    return rows


@pytest.mark.parametrize("heading", sorted(GCP_TABLES))
def test_gcp_cache_rows_equal_the_us_east_1_measurement_of_the_row_they_are_mapped_to(heading: str) -> None:
    """Its rows are looked up by name in the measured files, so a row must be the same SKU at the same rate."""
    section, table = GCP_TABLES[heading]
    measured = regions["us-east-1"]["rates"][section][table]
    rows = _gcp_rows(heading)
    assert rows, heading
    compared = 0
    for name, rate in rows.items():
        if name in measured:
            compared += 1
            assert abs(rate - measured[name]) <= max(1e-9, measured[name] * 0.0015), (heading, name, rate, measured[name])
    assert compared >= 3, (heading, compared)


def test_gcp_mapping_table_names_only_paths_that_exist_in_the_measured_files() -> None:
    section = (SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-regions.md").read_text()
    table_rows = [line for line in section.splitlines() if line.startswith("|")]
    paths = re.findall(r"`([a-z0-9_]+\.[a-z0-9_<>.]+)`", "\n".join(table_rows))
    rates = regions["us-east-1"]["rates"]
    checked = 0
    for path in paths:
        if "<" in path or path.startswith("references"):
            continue
        node = rates
        for part in path.split("."):
            assert isinstance(node, dict) and part in node, path
            node = node[part]
        checked += 1
    assert checked >= 22
