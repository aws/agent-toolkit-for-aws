"""Measured Region rates for a signed-in user (skills/shared/pricing/region-rates.md and region-rates-lookup.py).

The lookup script runs inside the AWS MCP Server tool `aws___run_script`, against the live AWS Price List API, so CI
cannot call it. These tests pin what can be checked offline:

- the script is exactly what tools/region-price-rows.py renders from the query catalog and the pricing file, stays
  inside the tool's limits (API calls per script, no imports), and is vendored unchanged;
- executed against a fake `call_boto3`, it measures every row, follows pagination, and turns a wrong us-east-1 answer,
  a missing row, an ambiguous SKU or a failed request into an unresolved row and never into a rate;
- the recorded result of a real run (fixtures/region-rates/measured-eu-south-2) fits the contract and the catalog;
- Step 0c, gcp-to-aws's own rule and both schemas say what the data does, and no surface still names the per-Region
  data files an earlier design shipped.
"""
from __future__ import annotations

import ast
import asyncio
import datetime
import importlib.util
import json
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
PRICING = SKILLS / "shared" / "pricing" / "aws-infra-pricing.json"
LOOKUP = SKILLS / "shared" / "pricing" / "region-rates-lookup.py"
PROCEDURE = SKILLS / "shared" / "pricing" / "region-rates.md"
FIXTURES = PLUGIN_ROOT / "fixtures" / "region-rates"
SCHEMA = PLUGIN_ROOT / "scripts" / "contracts" / "region-rates.schema.json"
SKILLS_WITH_PRICING = ("azure-to-aws", "gcp-to-aws", "heroku-to-aws", "render-to-aws")


def _tool():
    spec = importlib.util.spec_from_file_location("region_price_rows", PLUGIN_ROOT / "tools" / "region-price-rows.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["region_price_rows"] = module
    spec.loader.exec_module(module)
    return module


tool = _tool()
pricing = json.loads(PRICING.read_text(encoding="utf-8"))
PATHS = tool.pricing_paths(pricing)
measured_fixture = json.loads((FIXTURES / "measured-eu-south-2" / "region-rates.json").read_text(encoding="utf-8"))


def basis_of(path: str) -> float:
    for table in tool.TABLES:
        if path.startswith(table + "."):
            return tool.table_rows(pricing, table)[path[len(table) + 1:]]
    node = pricing
    for part in path.split("."):
        node = node[part]
    return node


# --------------------------------------------------------------------------- the factor table (the fallback)
def test_every_region_a_region_map_can_send_a_user_to_has_factors() -> None:
    """A user who does not sign in still gets a Region-adjusted estimate: no target Region is priced at us-east-1."""
    m = pricing["region_multipliers"]
    wanted = set(tool.target_regions(pricing))
    assert wanted == set(m["factors"]), sorted(wanted ^ set(m["factors"]))
    assert set(m["line_factors"]) == set(m["factors"]) == set(m["_evidence"]) == set(m["_line_evidence"])
    assert len(m["factors"]) == 32


def test_every_region_map_target_has_factors_or_is_under_the_non_commercial_rule() -> None:
    """The maps are read by value, so a GovCloud target (four-part code) is seen. Such a target has no factors and no
    Price List lookup: the procedure makes no offer for it and the completion checks do not ask for the file."""
    targets = tool.map_targets()
    assert {"us-gov-east-1", "us-gov-west-1"} <= targets, "the Azure map sends Azure Government to GovCloud"
    factors = set(pricing["region_multipliers"]["factors"])
    unhandled = sorted(r for r in targets if r not in factors and tool.is_commercial(r))
    assert unhandled == [], unhandled
    assert not [r for r in factors if not tool.is_commercial(r)]
    # every textual Region code in a map is one the structural read found
    for path in sorted(SKILLS.glob("*/knowledge/design/*-region-map.json")):
        for code in re.findall(r'"(?:aws|aws_region)":\s*"([a-z0-9-]+)"', path.read_text(encoding="utf-8")):
            assert code in targets, (path.name, code)
    # the script's own Region check refuses a non-commercial code, and the contract has no file for one
    pattern = re.search(r're\.match\(r"(\^[^"]+)", TARGET_REGION\)', LOOKUP.read_text(encoding="utf-8")).group(1)
    assert not re.match(pattern, "us-gov-west-1")
    for code in ("us-gov-west-1", "cn-north-1"):
        with pytest.raises(ValueError, match="set TARGET_REGION"):
            _run(code=LOOKUP.read_text(encoding="utf-8").replace(f'TARGET_REGION = "{tool.PLACEHOLDER}"', f'TARGET_REGION = "{code}"'))
    when = _flat(PROCEDURE.read_text(encoding="utf-8").split("## When to run it", 1)[1].split("## Step 1", 1)[0])
    assert "The target Region is not a commercial AWS Region: do nothing, and write no file" in when
    assert "us-east-1 itself is commercial and gets the offer" in when
    assert "A commercial Region code has exactly three parts and does not start with `cn-`" in when


NOT_COMMERCIAL = ("us-gov-west-1", "us-gov-east-1", "us-iso-east-1", "us-isob-east-1", "eu-isoe-west-1", "cn-north-1", "cn-northwest-1")


def test_commercial_region_has_one_definition_on_every_surface() -> None:
    """The offer, the completion checks, the lookup and the contract must agree on which Regions they cover. If one
    called a typed us-iso-east-1 commercial, the check would require a file the contract and the lookup reject."""
    script_pattern = re.search(r're\.match\(r"(\^[^"]+)", TARGET_REGION\)', LOOKUP.read_text(encoding="utf-8")).group(1)
    assert script_pattern == tool.COMMERCIAL_REGION
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))["properties"]["region"]
    for code in NOT_COMMERCIAL:
        assert not tool.is_commercial(code), code
        with pytest.raises(ValueError, match="set TARGET_REGION"):
            _run(code=LOOKUP.read_text(encoding="utf-8").replace(f'TARGET_REGION = "{tool.PLACEHOLDER}"', f'TARGET_REGION = "{code}"'))
        assert not re.match(schema["pattern"], code) or re.match(schema["not"]["pattern"], code), code
    for code in pricing["region_multipliers"]["factors"]:
        assert tool.is_commercial(code) and re.match(schema["pattern"], code), code
    # the prose surfaces state the same definition and name the partitions it leaves out
    when = _flat(PROCEDURE.read_text(encoding="utf-8").split("## When to run it", 1)[1].split("## Step 1", 1)[0])
    for code in ("us-gov-west-1", "us-iso-east-1", "us-isob-east-1", "eu-isoe-west-1", "cn-north-1"):
        assert f"`{code}`" in when, code
    definition = "a three-part code such as eu-south-2 or us-east-1 that does not start with cn-; us-gov-west-1 and us-iso-east-1 are not commercial"
    for skill in ("azure-to-aws", "heroku-to-aws", "render-to-aws", "gcp-to-aws"):
        text = _text(f"{skill}/references/phases/estimate/estimate.md").replace("`", "")
        assert definition in text, skill
    for path in sorted(SKILLS.rglob("*.md")):
        if "node_modules" not in path.parts:
            assert "does not start with us-gov- or cn-" not in path.read_text(encoding="utf-8", errors="ignore").replace("`", ""), path


# --------------------------------------------------------------------------- the generated script
def test_the_lookup_script_is_what_the_tool_renders_from_the_catalog_and_the_pricing_file() -> None:
    assert LOOKUP.read_text(encoding="utf-8") == tool.render_lookup(pricing), "run tools/region-price-rows.py --write-lookup, then tools/sync-vendored.py"
    check = subprocess.run([sys.executable, str(PLUGIN_ROOT / "tools" / "region-price-rows.py"), "--check-lookup"], capture_output=True, text=True)
    assert check.returncode == 0, check.stderr


def test_the_lookup_script_carries_every_row_and_its_us_east_1_rate() -> None:
    ns = _namespace(lambda **_: {"PriceList": []})
    exec(compile(LOOKUP.read_text(encoding="utf-8").split("\nPFX = ", 1)[0], "head", "exec"), ns)  # the data lines only
    carried = {path: q["basis"] for path, q in ns["SINGLES"].items()}
    for table, spec in ns["TABLES"].items():
        carried.update({f"{table}.{name}": rate for name, rate in spec["rows"].items()})
    assert carried == {path: basis_of(path) for path in PATHS}
    assert len(carried) == 167
    assert ns["TARGET_REGION"] == tool.PLACEHOLDER and ns["TOLERANCE"] == tool.TOLERANCE


def test_the_lookup_stays_inside_the_tools_api_call_limit() -> None:
    """aws___run_script refuses the 101st API call of a script (measured 2026-12-05: a per-row version failed at 100).
    A request whose answer has more than 1,000 products costs one more call per page; four did in the live runs."""
    planned = tool.planned_requests(pricing)
    assert len(planned) + 15 <= tool.MAX_API_CALLS, len(planned)
    ec2 = [filters for service, filters in planned if service == "AmazonEC2" and dict(filters).get("productFamily") == "Compute Instance"]
    assert all("instanceType" in dict(f) for f in ec2), "one EC2 page for a whole table is larger than a script call may return"
    whole_table = [s for s in ("AmazonRDS", "AmazonElastiCache", "AmazonMSK", "AWSDatabaseMigrationSvc")
                   if any(service == s and "instanceType" not in dict(f) for service, f in planned)]
    assert len(whole_table) == 4, "a table other than EC2 must stay one request, or the call budget is spent on rows"


def test_the_lookup_uses_only_what_the_tool_provides() -> None:
    """The sandbox blocks imports outside its allow-list and rejects a regex with a nested quantifier."""
    code = LOOKUP.read_text(encoding="utf-8")
    tree = compile(code, "region-rates-lookup.py", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT | ast.PyCF_ONLY_AST)
    assert not [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    provided = {"asyncio", "datetime", "json", "re", "call_boto3"}
    defined = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    defined |= {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    defined |= {a.arg for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for a in n.args.args}
    defined |= {n.name for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.name}
    builtins_used = {"abs", "dict", "float", "isinstance", "len", "max", "min", "range", "repr", "set", "sorted", "str", "tuple", "type",
                     "Exception", "RuntimeError", "ValueError", "None", "True", "False"}
    assert used - provided - defined - builtins_used == set(), sorted(used - provided - defined - builtins_used)
    patterns = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("^")]
    assert patterns and not [p for p in patterns if re.search(r"\)[+*]", p) and re.search(r"[+*]\)", p)], patterns


@pytest.mark.parametrize("skill", SKILLS_WITH_PRICING)
def test_the_procedure_and_the_script_are_vendored_unchanged_into_each_skill_that_prices(skill: str) -> None:
    vend = SKILLS / skill / "references" / "vendored" / "pricing"
    readme = (SKILLS / skill / "references" / "vendored" / "README.md").read_text(encoding="utf-8")
    for name in ("region-rates.md", "region-rates-lookup.py"):
        assert (vend / name).read_bytes() == (SKILLS / "shared" / "pricing" / name).read_bytes(), name
        assert f"| `pricing/{name}` | `skills/shared/pricing/{name}` |" in readme, name
    assert not (vend / "regions").exists(), "the per-Region data files are gone; rates are measured for the run"


# --------------------------------------------------------------------------- running the script offline
class _Asyncio(types.SimpleNamespace):
    """asyncio as the script uses it, with sleep made instant so retries do not slow the tests."""


def _namespace(call_boto3):
    async def no_sleep(_seconds):
        return None

    return {"asyncio": _Asyncio(Semaphore=asyncio.Semaphore, ensure_future=asyncio.ensure_future, gather=asyncio.gather, sleep=no_sleep),
            "datetime": datetime, "json": json, "re": re, "call_boto3": call_boto3}


def _concrete(usage: str, name: str | None) -> str:
    """A usagetype the row's own pattern matches: the catalog's regex with its one wildcard filled in."""
    text = usage.replace("[^:]+", name or "x").replace("\\.", ".").replace("\\-", "-")
    assert not re.search(r"[\[\]()*+?^$|]", text), usage
    return text


def _product(region: str, usage: str, price: float, *, desc: str = "", instance: str | None = None, begin: str = "0", prefix: str = "") -> dict:
    attrs = {"regionCode": region, "usagetype": prefix + usage, "groupDescription": desc}
    if instance:
        attrs["instanceType"] = instance
    dims = {"d": {"beginRange": begin, "pricePerUnit": {"USD": repr(price)}}}
    return {"product": {"attributes": attrs}, "terms": {"OnDemand": {"t": {"priceDimensions": dims}}}}


def _price_book(region: str, ratio: float) -> dict[tuple, list[dict]]:
    """request key -> products of `region` that answer every catalog row at basis × ratio (unscaled back to API units)."""
    book: dict[tuple, list[dict]] = {}
    seen: set[tuple] = set()  # ec2.instances and eks.node_rates_monthly read the same EC2 product
    prefix = "" if region == "us-east-1" else "EUS2-"
    for path, q in tool.SINGLES.items():
        key = (q["service"], tuple(sorted(q["filters"].items())))
        desc = (q["desc"] or "").strip("^$")
        book.setdefault(key, []).append(_product(region, _concrete(q["usage"], None), basis_of(path) * ratio / q["scale"], desc=desc, begin=q["begin"], prefix=prefix))
    for table, spec in tool.TABLES.items():
        for name, basis in tool.table_rows(pricing, table).items():
            instance, usage_name = tool._row_names(spec, name)
            filters = dict(spec["filters"])
            if spec.get("per_row_request"):
                filters["instanceType"] = instance
            key = (spec["service"], tuple(sorted(filters.items())))
            usage = _concrete(spec["usage"].replace("{x}", usage_name), usage_name)
            if (key, usage, instance) in seen:
                continue
            seen.add((key, usage, instance))
            book.setdefault(key, []).append(_product(region, usage, basis * ratio / spec["scale"], instance=instance, prefix=prefix))
    return book


def _run(region: str = "eu-south-2", *, ratio: float = 1.1, mutate=None, fail=None, page_size: int | None = None, code: str | None = None):
    """Execute the lookup script against a fake Price List. Returns (result, calls)."""
    books = {"us-east-1": _price_book("us-east-1", 1.0), region: _price_book(region, ratio)}
    if mutate:
        mutate(books)
    calls: list[dict] = []

    async def call_boto3(*, service_name, operation_name, region_name=None, params=None):
        calls.append(params)
        assert (service_name, operation_name, region_name) == ("pricing", "GetProducts", "us-east-1")
        filters = {f["Field"]: f for f in params["Filters"]}
        wanted = filters.pop("regionCode")
        assert wanted["Type"] == "ANY_OF" and set(wanted["Value"].split(",")) == {"us-east-1", region}
        assert all(f["Type"] == "TERM_MATCH" for f in filters.values())
        key = (params["ServiceCode"], tuple(sorted((f, v["Value"]) for f, v in filters.items())))
        failure = fail(key, len(calls)) if fail else None
        if failure:
            raise RuntimeError(failure)
        items = [json.dumps(p) for r in dict.fromkeys(("us-east-1", region)) for p in books[r].get(key, [])]
        if page_size:
            start = int(params.get("NextToken", "0"))
            out = {"PriceList": items[start:start + page_size]}
            if start + page_size < len(items):
                out["NextToken"] = str(start + page_size)
            return out
        return {"PriceList": items}

    source = code if code is not None else LOOKUP.read_text(encoding="utf-8").replace(f'TARGET_REGION = "{tool.PLACEHOLDER}"', f'TARGET_REGION = "{region}"')
    ns = _namespace(call_boto3)
    compiled = compile(source, "region-rates-lookup.py", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

    async def main():
        await eval(compiled, ns)

    asyncio.run(main())
    return ns["result"], calls


def test_a_run_measures_every_row_with_one_request_per_planned_request() -> None:
    result, calls = _run(ratio=1.1)
    assert result["status"] == "measured" and result["region"] == "eu-south-2" and result["basis_region"] == "us-east-1"
    assert result["rows_total"] == len(PATHS) == 167 and result["unresolved"] == {}
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", result["measured_on"]) and result["source"].startswith("AWS Price List API")
    assert set(result["rates"]) == set(PATHS)
    for path, rate in result["rates"].items():
        # an EKS node row is the EC2 hourly rate × 730, which the pricing file rounds to the cent
        assert rate == pytest.approx(basis_of(path) * 1.1, rel=2e-3 if path.startswith("eks.node_rates_monthly.") else 1e-6), path
    assert len(calls) == len(tool.planned_requests(pricing)) <= tool.MAX_API_CALLS


def test_a_row_whose_query_does_not_reproduce_the_us_east_1_rate_is_unresolved_never_a_rate() -> None:
    """The self-check: a query that picks the wrong SKU, or a script altered on the way to the tool, loses the row."""
    def off_by_one_percent(books):
        key = ("AmazonECS", ())
        for product in books["us-east-1"][key]:
            if product["product"]["attributes"]["usagetype"] == "Fargate-vCPU-Hours:perCPU":
                product["terms"]["OnDemand"]["t"]["priceDimensions"]["d"]["pricePerUnit"]["USD"] = repr(basis_of("fargate.per_vcpu_hour") * 1.01)

    result, _ = _run(mutate=off_by_one_percent)
    assert "fargate.per_vcpu_hour" not in result["rates"]
    assert result["unresolved"]["fargate.per_vcpu_hour"].startswith("self_check_failed: ")
    assert len(result["rates"]) == 166 and result["rows_total"] == 167

    altered = LOOKUP.read_text(encoding="utf-8").replace(f'TARGET_REGION = "{tool.PLACEHOLDER}"', 'TARGET_REGION = "eu-south-2"')
    assert altered.count('"basis": 0.04048') == 1
    result, _ = _run(code=altered.replace('"basis": 0.04048', '"basis": 0.05048'))
    assert result["unresolved"]["fargate.per_vcpu_hour"].startswith("self_check_failed: ")


def test_a_row_the_region_does_not_list_is_unresolved_and_two_prices_are_ambiguous() -> None:
    def drop_and_double(books):
        key = ("AmazonRDS", (("databaseEngine", "PostgreSQL"), ("deploymentOption", "Multi-AZ")))
        target = books["eu-south-2"][key]
        books["eu-south-2"][key] = [p for p in target if p["product"]["attributes"]["instanceType"] != "db.m6i.large"]
        alb = ("AWSELB", ())
        books["eu-south-2"][alb].append(_product("eu-south-2", "LoadBalancerUsage", 0.5, desc="LoadBalancer hourly usage by Application Load Balancer", prefix="EUS2-"))

    result, _ = _run(mutate=drop_and_double)
    assert result["unresolved"]["rds_postgresql.instances.db.m6i.large"] == "no_price_row"
    assert result["unresolved"]["alb.monthly_fixed"] == "ambiguous"
    assert "nlb.monthly_fixed" in result["rates"] and "rds_postgresql.instances.db.t4g.medium" in result["rates"]
    assert set(result["rates"]) | set(result["unresolved"]) == set(PATHS) and not set(result["rates"]) & set(result["unresolved"])


def test_pagination_is_followed_so_a_row_on_a_later_page_is_still_measured() -> None:
    whole, _ = _run()
    paged, calls = _run(page_size=7)
    assert paged["rates"] == whole["rates"] and paged["unresolved"] == {}
    assert any("NextToken" in c for c in calls)


def test_a_run_with_a_failed_request_is_not_a_measurement() -> None:
    """A lookup_failed row inside a `measured` answer would be read as "the Region does not list it" and would keep the
    offer from being made again for 30 days. Any failed request makes the whole answer `lookup_failed`."""
    result, calls = _run(fail=lambda key, n: "ThrottlingException: Rate exceeded" if key[0] == "AmazonMSK" else None)
    assert result["status"] == "lookup_failed" and "rates" not in result and "unresolved" not in result
    assert result["region"] == "eu-south-2" and result["rows_total"] == 167
    assert result["rows_failed"] == len([p for p in PATHS if p.startswith("msk.brokers.")]) and result["rows_measured"] == 167 - result["rows_failed"]
    assert result["error"].startswith("RuntimeError ThrottlingException")
    assert sum(1 for c in calls if c["ServiceCode"] == "AmazonMSK") == 5, "a failed request is retried, a bounded number of times"

    # every request denied: no permission, or credentials that expired
    denied = "AccessDeniedException: User is not authorized to perform: pricing:GetProducts"
    result, _ = _run(fail=lambda key, n: denied)
    assert result["status"] == "lookup_failed" and result["rows_measured"] == 0 and result["rows_failed"] == 167
    assert "pricing:GetProducts" in result["error"] and "rates" not in result

    # a Region code that exists nowhere on the Price List measures nothing
    result, _ = _run(region="xx-nowhere-1", mutate=lambda books: books.__setitem__("xx-nowhere-1", {}))
    assert result["status"] == "lookup_failed" and result["rows_failed"] == 0 and "no row has a price in xx-nowhere-1" in result["error"]

    # a throttled request that then succeeds loses nothing
    seen: dict[tuple, int] = {}

    def once(key, _n):
        seen[key] = seen.get(key, 0) + 1
        return "ThrottlingException: Rate exceeded" if key[0] == "AmazonEKS" and seen[key] == 1 else None

    result, _ = _run(fail=once)
    assert result["status"] == "measured" and result["unresolved"] == {}

    # the tool's call limit is not retried: retrying would only spend more of it
    result, calls = _run(fail=lambda key, n: "Maximum number of tool calls (100) exceeded." if key[0] == "AmazonEFS" else None)
    assert sum(1 for c in calls if c["ServiceCode"] == "AmazonEFS") == 1
    assert result["status"] == "lookup_failed" and "Maximum number of tool calls" in result["error"]


@pytest.mark.parametrize("region", [tool.PLACEHOLDER, "eu south 2", "EU-SOUTH-2", ""])
def test_the_script_refuses_to_run_without_a_real_target_region(region: str) -> None:
    code = LOOKUP.read_text(encoding="utf-8").replace(f'TARGET_REGION = "{tool.PLACEHOLDER}"', f'TARGET_REGION = "{region}"')
    with pytest.raises(ValueError, match="set TARGET_REGION"):
        _run(code=code)


def _reprice_fargate_vcpu(books) -> None:
    """The live us-east-1 Fargate vCPU rate is 2% above the pricing file's."""
    for product in books["us-east-1"][("AmazonECS", ())]:
        if product["product"]["attributes"]["usagetype"] == "Fargate-vCPU-Hours:perCPU":
            product["terms"]["OnDemand"]["t"]["priceDimensions"]["d"]["pricePerUnit"]["USD"] = repr(basis_of("fargate.per_vcpu_hour") * 1.02)


def test_a_us_east_1_target_is_measured_against_itself_with_one_region_per_request() -> None:
    result, calls = _run("us-east-1", ratio=1.0)
    assert result["status"] == "measured" and result["region"] == result["basis_region"] == "us-east-1"
    assert result["rows_total"] == len(PATHS) == 167 and result["unresolved"] == {}
    assert set(result["rates"]) == set(PATHS)
    for path, rate in result["rates"].items():
        assert rate == pytest.approx(basis_of(path), rel=2e-3 if path.startswith("eks.node_rates_monthly.") else 1e-6), path
    assert len(calls) == len(tool.planned_requests(pricing)) <= tool.MAX_API_CALLS
    assert {f["Value"] for c in calls for f in c["Filters"] if f["Field"] == "regionCode"} == {"us-east-1"}


def test_a_us_east_1_row_whose_live_price_differs_is_measured_at_the_live_price_and_named() -> None:
    """The estimate uses the current price for a row that moved, and `price_changes` names the row with both numbers."""
    result, _ = _run("us-east-1", ratio=1.0, mutate=_reprice_fargate_vcpu)
    live = basis_of("fargate.per_vcpu_hour") * 1.02
    assert result["rates"]["fargate.per_vcpu_hour"] == pytest.approx(live, rel=1e-6)
    assert result["price_changes"] == {"fargate.per_vcpu_hour": {"live": pytest.approx(live, rel=1e-6), "cached": basis_of("fargate.per_vcpu_hour")}}
    assert result["unresolved"] == {} and len(result["rates"]) == 167 and result["rows_total"] == 167
    # no row moved: no price_changes key at all
    unchanged, _ = _run("us-east-1", ratio=1.0)
    assert "price_changes" not in unchanged
    # another Region's differing row is still a failed self-check, not drift
    other, _ = _run("eu-south-2", mutate=_reprice_fargate_vcpu)
    assert other["unresolved"]["fargate.per_vcpu_hour"].startswith("self_check_failed: ")


def test_a_us_east_1_row_with_no_live_price_row_is_a_failed_check_not_drift() -> None:
    def drop_fargate_vcpu(books):
        key = ("AmazonECS", ())
        books["us-east-1"][key] = [p for p in books["us-east-1"][key] if p["product"]["attributes"]["usagetype"] != "Fargate-vCPU-Hours:perCPU"]

    result, _ = _run("us-east-1", ratio=1.0, mutate=drop_fargate_vcpu)
    assert result["unresolved"]["fargate.per_vcpu_hour"].startswith("self_check_failed: ")


def _scale_fargate_vcpu(factor: float):
    def mutate(books) -> None:
        for product in books["us-east-1"][("AmazonECS", ())]:
            if product["product"]["attributes"]["usagetype"] == "Fargate-vCPU-Hours:perCPU":
                product["terms"]["OnDemand"]["t"]["priceDimensions"]["d"]["pricePerUnit"]["USD"] = repr(basis_of("fargate.per_vcpu_hour") * factor)
    return mutate


def test_a_us_east_1_difference_inside_the_tolerance_is_rounding_so_the_cached_rate_stands_and_nothing_goes_unlisted() -> None:
    """A 0.1% difference (a monthly rate rounded from an hourly one) is not a move: the row keeps its cached rate, not an unlisted live one."""
    result, _ = _run("us-east-1", ratio=1.0, mutate=_scale_fargate_vcpu(1.001))
    assert result["rates"]["fargate.per_vcpu_hour"] == basis_of("fargate.per_vcpu_hour")
    assert "price_changes" not in result
    # just outside the tolerance it is a move: priced live and named
    moved, _ = _run("us-east-1", ratio=1.0, mutate=_scale_fargate_vcpu(1.003))
    assert set(moved["price_changes"]) == {"fargate.per_vcpu_hour"}
    assert moved["rates"]["fargate.per_vcpu_hour"] == moved["price_changes"]["fargate.per_vcpu_hour"]["live"] != basis_of("fargate.per_vcpu_hour")


@pytest.mark.parametrize("factor", [0.4, 0.49, 2.01, 10.0])
def test_a_us_east_1_price_far_from_the_pricing_file_is_a_failed_self_check_not_a_price_change(factor: float) -> None:
    """A query that starts matching a different product returns a price nothing like the cached one; it must not be priced."""
    result, _ = _run("us-east-1", ratio=1.0, mutate=_scale_fargate_vcpu(factor))
    assert result["unresolved"]["fargate.per_vcpu_hour"].startswith("self_check_failed: ")
    assert "fargate.per_vcpu_hour" not in result["rates"] and "fargate.per_vcpu_hour" not in result.get("price_changes", {})


@pytest.mark.parametrize("factor", [0.5, 0.75, 1.5, 2.0])
def test_a_us_east_1_price_inside_the_band_is_accepted_at_the_live_price(factor: float) -> None:
    result, _ = _run("us-east-1", ratio=1.0, mutate=_scale_fargate_vcpu(factor))
    assert result["rates"]["fargate.per_vcpu_hour"] == pytest.approx(basis_of("fargate.per_vcpu_hour") * factor, rel=1e-6)
    assert result["price_changes"]["fargate.per_vcpu_hour"]["live"] == result["rates"]["fargate.per_vcpu_hour"]


def test_every_price_change_is_a_measured_rate_at_its_live_price() -> None:
    """The contract cannot express this, so the test does: price_changes keys are rates, equal to their live price."""
    result, _ = _run("us-east-1", ratio=1.05)
    assert result["price_changes"] and all(result["rates"][path] == change["live"] for path, change in result["price_changes"].items())


def test_a_us_east_1_run_where_every_price_moved_names_each_changed_row_and_not_the_free_one() -> None:
    result, _ = _run("us-east-1", ratio=1.05)
    free = {p for p in PATHS if basis_of(p) == 0}
    assert free and set(result["rates"]) == set(PATHS) and result["unresolved"] == {}
    assert set(result["price_changes"]) == set(PATHS) - free
    for path, change in result["price_changes"].items():
        assert change["cached"] == basis_of(path) and result["rates"][path] == change["live"] != change["cached"], path


def test_a_measured_us_east_1_answer_passes_the_contract_with_and_without_a_drift_row(tmp_path: Path) -> None:
    for mutate in (None, _reprice_fargate_vcpu):
        result, _ = _run("us-east-1", ratio=1.0, mutate=mutate)
        assert result["status"] == "measured"
        checked = _validate(result, tmp_path)
        assert checked.returncode == 0, checked.stdout[-600:]


def test_every_factor_region_passes_the_scripts_region_check() -> None:
    pattern = re.search(r're\.match\(r"(\^[^"]+)", TARGET_REGION\)', LOOKUP.read_text(encoding="utf-8")).group(1)
    for region in pricing["region_multipliers"]["factors"]:
        assert re.match(pattern, region), region


# --------------------------------------------------------------------------- the selection logic, in both copies
def _script_select():
    ns = _namespace(None)
    ns.update(TARGET_REGION="eu-south-2", BASIS_REGION="us-east-1")
    head, _, rest = LOOKUP.read_text(encoding="utf-8").partition("\nPFX = ")
    body = "PFX = " + rest.split("\njobs = []", 1)[0]
    exec(compile(body, "runtime", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT), ns)
    return ns["select"]


SELECTS = {"tool": tool.select, "script": _script_select()}
ALB = "LoadBalancer hourly usage by Application Load Balancer"
TS_ALB = "TS hourly usage by Application Load Balancer"


def _p(usage: str, desc: str, *prices: tuple[str, str], instance: str | None = None) -> dict:
    dims = {f"d{i}": {"beginRange": begin, "pricePerUnit": {"USD": usd}} for i, (begin, usd) in enumerate(prices)}
    attrs = {"usagetype": usage, "groupDescription": desc}
    if instance:
        attrs["instanceType"] = instance
    return {"product": {"attributes": attrs}, "terms": {"OnDemand": {"t": {"priceDimensions": dims}}}}


@pytest.mark.parametrize("impl", sorted(SELECTS))
def test_select_takes_the_one_price_scales_it_and_reads_the_named_tier(impl: str) -> None:
    select = SELECTS[impl]
    assert select([_p("APS1-LoadBalancerUsage", ALB, ("0", "0.0252000000"))], "LoadBalancerUsage", f"^{ALB}$", "0", 730) == ("ok", 18.396)
    tiered = [_p("Requests-Tier1", "", ("0", "0.0"), ("1000000", "0.0000005"))]
    assert select(tiered, "Requests-Tier1", None, "0", 1e6) == ("ok", 0.0)
    assert select(tiered, "Requests-Tier1", None, "1000000", 1e6) == ("ok", 0.5)


@pytest.mark.parametrize("impl", sorted(SELECTS))
def test_select_refuses_a_second_sku_at_a_different_price_and_reports_a_missing_row(impl: str) -> None:
    select = SELECTS[impl]
    products = [_p("LoadBalancerUsage", ALB, ("0", "0.0225")), _p("TS-LoadBalancerUsage", TS_ALB, ("0", "0.005"))]
    assert select(products, "LoadBalancerUsage", r"by Application Load Balancer$", "0", 730)[0] == "ambiguous"
    assert select(products, "LoadBalancerUsage", f"^{ALB}$", "0", 730)[0] == "ok"
    assert select([], "BoxUsage:t3.micro", None, "0", 1) == ("none", None)
    assert select([_p("APS1-BoxUsage:t3.small", "", ("0", "0.1"))], "BoxUsage:t3\\.micro", None, "0", 1)[0] == "none"


@pytest.mark.parametrize("impl", sorted(SELECTS))
def test_the_region_prefix_is_optional_because_us_east_1_skus_often_have_none(impl: str) -> None:
    select = SELECTS[impl]
    for prefix in ("", "USE1-", "APS1-", "EUC1-", "SAE1-"):
        assert select([_p(f"{prefix}NatGateway-Hours", "", ("0", "0.05"))], "NatGateway-Hours", None, "0", 1)[0] == "ok", prefix
    assert select([_p("Outposts-NatGateway-Hours", "", ("0", "0.05"))], "NatGateway-Hours", None, "0", 1)[0] == "none"


@pytest.mark.parametrize("impl", sorted(SELECTS))
def test_the_real_load_balancer_queries_ignore_the_traffic_steering_sku_with_the_same_usagetype_tail(impl: str) -> None:
    """TS-LoadBalancerUsage matches a loose description; the shipped specs must not."""
    select = SELECTS[impl]
    nlb = "LoadBalancer hourly usage by Network Load Balancer"
    # us-east-1 SKUs carry no Region prefix, so "TS-" is read as the prefix and the SKU matches the usage tail
    for prefix, price in (("", "0.0225"), ("APS1-", "0.0252")):
        products = [
            _p(f"{prefix}LoadBalancerUsage", ALB, ("0", price)),
            _p(f"{prefix}LoadBalancerUsage", nlb, ("0", price)),
            _p(f"{prefix}TS-LoadBalancerUsage" if prefix else "TS-LoadBalancerUsage", TS_ALB, ("0", "0.005")),
            _p("TS-LoadBalancerUsage", "TSM hourly usage by Network Load Balancer", ("0", "0.005")),
            _p(f"{prefix}Outposts-LoadBalancerUsage", ALB + " on Outposts", ("0", price)),
        ]
        expected = float(f"{float(price) * 730:.10g}")
        for path in ("alb.monthly_fixed", "nlb.monthly_fixed"):
            q = tool.SINGLES[path]
            assert select(products, q["usage"], q["desc"], q["begin"], q["scale"]) == ("ok", expected), (prefix, path)


@pytest.mark.parametrize("impl", sorted(SELECTS))
def test_a_table_row_is_chosen_by_instance_type_because_rds_shortens_sizes_in_usagetype(impl: str) -> None:
    """One request now returns a whole table, so the row is picked from it by the instanceType attribute."""
    select = SELECTS[impl]
    usage = tool.TABLES["rds_postgresql.instances"]["usage"]
    table = [_p("Multi-AZUsage:db.m6g.xl", "", ("0", "0.636"), instance="db.m6g.xlarge"),
             _p("Multi-AZUsage:db.m6g.2xl", "", ("0", "1.272"), instance="db.m6g.2xlarge")]
    assert select(table, usage, None, "0", 1, "db.m6g.xlarge") == ("ok", 0.636)
    assert select(table, usage, None, "0", 1, "db.m6g.2xlarge") == ("ok", 1.272)
    assert select(table, usage, None, "0", 1, "db.m6g.4xlarge") == ("none", None)
    assert select(table, usage, None, "0", 1)[0] == "ambiguous", "without the instance the two rows are two prices"
    unused = [_p("UnusedBox:db.r6g.xl", "", ("0", "0.519"), instance="db.r6g.xlarge"),
              _p("InstanceUsageIOOptimized:db.r6g.xl", "", ("0", "0.675"), instance="db.r6g.xlarge")]
    assert select(unused, tool.TABLES["aurora_postgresql.instances"]["usage"], None, "0", 1, "db.r6g.xlarge")[0] == "none"


def test_every_single_row_spec_pins_a_usage_tail_and_the_tiered_ones_name_their_tier() -> None:
    for path, q in tool.SINGLES.items():
        assert q["usage"] and q["service"], path
        assert isinstance(basis_of(path), (int, float)), path
    assert tool.SINGLES["sns.per_million_publishes"]["begin"] == "1000000"
    assert tool.SINGLES["lambda.per_gb_second_x86_over_6b"]["begin"] == "6000000000"


def test_every_pricing_section_with_a_rate_is_measured_or_named_as_not_measured() -> None:
    def numeric(node) -> bool:
        return isinstance(node, (int, float)) and not isinstance(node, bool) or isinstance(node, dict) and any(numeric(v) for v in node.values())

    measured = {p.split(".")[0] for p in PATHS}
    named = {re.split(r"[.\s(]", key)[0] for key in tool.NOT_MEASURED}
    assert named <= set(pricing), sorted(named - set(pricing))
    gaps = [section for section, node in pricing.items()
            if not section.startswith("_") and section != "region_multipliers" and numeric(node) and section not in measured and section not in named]
    assert gaps == [], f"sections neither measured nor named in NOT_MEASURED: {gaps}"


def test_the_six_storage_lines_stay_with_line_factors_and_are_not_measured_twice() -> None:
    lines = pricing["region_multipliers"]["lines"]
    keys = {key for pricing_keys in lines.values() for key in pricing_keys}
    assert len(lines) == 6 and "ebs.gp3_per_gb_month" in keys, "the line list moved; revisit which rows each mechanism owns"
    assert not (keys & set(PATHS)), sorted(keys & set(PATHS))


# --------------------------------------------------------------------------- the recorded run and the contract
def test_the_recorded_live_run_fits_the_catalog() -> None:
    """fixtures/region-rates/measured-eu-south-2 is the unedited result of the script through the AWS MCP Server."""
    doc = measured_fixture
    assert doc["status"] == "measured" and doc["region"] == "eu-south-2" and doc["basis_region"] == "us-east-1"
    assert doc["rows_total"] == len(doc["rates"]) + len(doc["unresolved"]) == len(PATHS)
    assert set(doc["rates"]) | set(doc["unresolved"]) == set(PATHS) and not set(doc["rates"]) & set(doc["unresolved"])
    assert set(doc["unresolved"].values()) == {"no_price_row"}
    outliers = [(p, basis_of(p), v) for p, v in doc["rates"].items()
                if (v != 0 if basis_of(p) == 0 else not 0.4 <= v / basis_of(p) <= 4.0)]
    assert outliers == [], "a unit slip (per month for per hour, per request for per million) lands outside this band"
    # the basket rows the factor table records for this Region are the same measurement
    evidence = pricing["region_multipliers"]["_evidence"]["eu-south-2"]
    assert doc["rates"]["ec2.instances.t3.medium"] == evidence["ec2_t3_medium"]
    assert doc["rates"]["rds_postgresql.instances.db.t4g.medium"] == evidence["rds_pg_t4g_medium_multiaz"]


def _validate(doc: dict, tmp_path: Path) -> subprocess.CompletedProcess:
    (tmp_path / "region-rates.json").write_text(json.dumps(doc), encoding="utf-8")
    return subprocess.run([sys.executable, str(PLUGIN_ROOT / "scripts" / "validate-artifacts.py"), "--run-dir", str(tmp_path), "--skill", "azure-to-aws"],
                          capture_output=True, text=True)


@pytest.mark.parametrize("name", ["measured-eu-south-2", "declined", "unavailable-not-signed-in"])
def test_each_answer_the_procedure_can_record_passes_the_contract(name: str, tmp_path: Path) -> None:
    doc = json.loads((FIXTURES / name / "region-rates.json").read_text(encoding="utf-8"))
    result = _validate(doc, tmp_path)
    assert result.returncode == 0, result.stdout[-600:]


BAD = {
    "a retired cache_drift reason": lambda d: {**d, "unresolved": {**d["unresolved"], "sqs.fifo_per_million_requests": "cache_drift: the live price is 1 and the pricing file has 2"}},
    "price changes on a measured answer for another Region": lambda d: {**d, "price_changes": {"alb.per_lcu_hour": {"live": 1, "cached": 2}}},
    "a price change with no cached price": lambda d: {**d, "price_changes": {"alb.per_lcu_hour": {"live": 1}}},
    "negative rate": lambda d: {**d, "rates": {**d["rates"], "alb.per_lcu_hour": -1}},
    "unknown reason": lambda d: {**d, "unresolved": {**d["unresolved"], "sqs.fifo_per_million_requests": "whatever"}},
    "a failed request inside a measured answer": lambda d: {**d, "unresolved": {**d["unresolved"], "sqs.fifo_per_million_requests": "lookup_failed: RuntimeError AccessDenied"}},
    "measured with no rates": lambda d: {**d, "rates": {}, "unresolved": {p: "no_price_row" for p in list(d["rates"]) + list(d["unresolved"])}},
    "a GovCloud region": lambda d: {"status": "declined", "region": "us-gov-west-1", "basis_region": "us-east-1", "asked_on": "2026-12-05"},
    "a China region": lambda d: {"status": "declined", "region": "cn-north-1", "basis_region": "us-east-1", "asked_on": "2026-12-05"},
    "an isolated-partition region": lambda d: {"status": "declined", "region": "us-iso-east-1", "basis_region": "us-east-1", "asked_on": "2026-12-05"},
    "extra key": lambda d: {**d, "invented": 1},
    "no date": lambda d: {k: v for k, v in d.items() if k != "measured_on"},
    "unknown status": lambda d: {**d, "status": "skipped"},
    "declined with rates": lambda d: {"status": "declined", "region": "eu-west-3", "basis_region": "us-east-1", "asked_on": "2026-12-05", "rates": {}},
    "unavailable without a reason": lambda d: {"status": "unavailable", "region": "eu-west-3", "basis_region": "us-east-1", "asked_on": "2026-12-05"},
    "unavailable with an unknown reason": lambda d: {"status": "unavailable", "region": "eu-west-3", "basis_region": "us-east-1", "asked_on": "2026-12-05", "reason": "busy"},
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_a_malformed_answer_fails_the_contract(case: str, tmp_path: Path) -> None:
    result = _validate(BAD[case](measured_fixture), tmp_path)
    assert result.returncode == 1 and "SCHEMA_VIOLATION" in result.stdout, (case, result.stdout[-400:])


def test_the_contract_is_registered_for_every_skill() -> None:
    manifest = json.loads((PLUGIN_ROOT / "scripts" / "artifact-contracts.json").read_text(encoding="utf-8"))
    assert manifest["shared"]["region-rates.json"] == {"json_schema": "scripts/contracts/region-rates.schema.json"}
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert schema["properties"]["status"]["enum"] == ["measured", "declined", "unavailable"]


# --------------------------------------------------------------------------- the procedure text
def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_procedure_offers_once_helps_with_sign_in_and_never_blocks() -> None:
    text = PROCEDURE.read_text(encoding="utf-8")
    flat = _flat(text)
    order = [text.index(h) for h in ("## When to run it", "## Step 1: Offer it, once", "## Step 2: Check the sign-in, and help with it",
                                     "## Step 3: Measure", "## Step 4: Record the answer")]
    assert order == sorted(order)
    assert "It never blocks the estimate" in flat and "Run it in the main window" in flat
    offer = text[text.index("## Step 1"):text.index("## Step 2")]
    assert "A) Sign in and use measured `<region>` prices" in offer and "B) Continue with the adjusted us-east-1 prices" in offer
    assert "reads public prices only, and changes nothing in your account" in _flat(offer)
    sign_in = _flat(text[text.index("## Step 2"):text.index("## Step 3")])
    assert "aws login" in sign_in and "no restart is needed" in sign_in and "`pricing:GetProducts`" in sign_in
    assert "Never ask for an access key or a password in the chat, and never write credentials to a file" in sign_in
    assert 'result = {"signed_in": True}' in text and "`Authentication failed`" in sign_in
    # one more check after the user signs in, then fall back: no loop
    assert "run the check again, once" in sign_in and "write the `unavailable` record with reason `not_signed_in` and continue" in sign_in


def test_the_procedure_runs_the_shipped_script_unchanged_and_accepts_only_a_complete_answer() -> None:
    flat = _flat(PROCEDURE.read_text(encoding="utf-8"))
    assert "`references/vendored/pricing/region-rates-lookup.py`" in flat
    assert f'replace `TARGET_REGION = "{tool.PLACEHOLDER}"` with the target Region' in flat
    assert "Do not shorten, reformat or rewrite the script" in flat
    assert "`aws___get_tasks`" in flat and "`aws___run_script`" in flat
    assert f"`rows_total` is {len(PATHS)}" in flat and f"Measured N of {len(PATHS)} price rows" in flat
    # a lookup that failed is recorded as unavailable with the script's error, never as measured, and is offered again
    assert "Its `detail` is the returned object's `error` when its `status` is `lookup_failed`" in flat
    assert "A lookup that failed is never recorded as measured, so it is offered again on the next Estimate run" in flat
    assert "When the `detail` names `pricing:GetProducts` or says access is denied, tell the user that permission is missing" in flat
    step4 = flat[flat.index("## Step 4: Record the answer"):flat.index("## How Estimate uses the file")]
    for line in ("- `measured`, a Region other than us-east-1:", "- `measured`, us-east-1:", "- `declined`:", "- `unavailable`, `not_signed_in`:", "- `unavailable`, `lookup_failed`:", "- `unavailable`, `aws_mcp_not_connected`:"):
        assert line in step4, line
    assert "The price lookup failed (`<detail>`)" in step4
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    reasons = schema["oneOf"][2]["properties"]["reason"]["enum"]
    for reason in reasons:
        assert f"reason `{reason}`" in flat, reason
    assert "<" + " | ".join(reasons) + ">" in flat
    for status in schema["properties"]["status"]["enum"]:
        assert f"`{status}`" in flat, status


def test_the_procedure_does_not_ask_again_for_a_region_it_already_has_an_answer_for() -> None:
    when = _flat(PROCEDURE.read_text(encoding="utf-8").split("## When to run it", 1)[1].split("## Step 1", 1)[0])
    assert "The target Region is not a commercial AWS Region" in when
    assert "what-if workshop reprice: do not offer" in when
    assert "`measured_on` is at most 30 days old" in when and "its `status` is `declined`: it is current. Do not ask again" in when
    assert "`status` `unavailable`" in when, "an unavailable answer is offered again: the user may have signed in since"


def test_us_east_1_gets_its_own_offer_and_prices_a_changed_row_at_its_live_rate() -> None:
    """A signed-in us-east-1 run checks the cached rates against the current price list. A row that moved is priced at the
    live rate and named with both prices, so the user sees every number that differs from the pricing file."""
    flat = _flat(PROCEDURE.read_text(encoding="utf-8"))
    assert "For `us-east-1`, ask this instead" in flat
    assert "> A) Sign in and check the prices against the current AWS Price List" in flat
    assert "Checked N of 167 cached price rows against the current us-east-1 price list" in flat
    assert "Name each row under `price_changes`" in flat
    assert "priced at the live rate" in flat
    rules = _flat(_text("shared/estimate/pricing-mode.md"))
    assert "Same Region as the file (us-east-1): rules 2 to 4 do not apply" in rules
    assert "rule 1 then prices a row found in `rates` at that rate" in rules
    assert "a row under `price_changes` is priced at its live rate" in rules
    assert "there is no factor and no `pricing_source.region_factor`" in rules


# --------------------------------------------------------------------------- the text that uses the data
def _text(rel: str) -> str:
    return (SKILLS / rel).read_text(encoding="utf-8")


def test_step_0c_runs_the_offer_first_and_orders_measured_rows_first() -> None:
    text = _text("shared/estimate/pricing-mode.md")
    step = text[text.index("## Step 0c"): text.index("## Pricing hierarchy")]
    flat = _flat(step)
    assert "When it is a commercial AWS Region, us-east-1 included, load `references/vendored/pricing/region-rates.md` first and follow it" in flat
    assert "It is the only live price lookup in Estimate, and it measures only rows this pricing file already has" in flat
    assert "`$MIGRATION_DIR/region-rates.json`, only when its `status` is `measured` and its `region` is the target Region" in flat
    assert "whose `status` is `declined` or `unavailable`, no row is measured" in flat
    assert step.index("region-rates.md") < step.index("**Measured row.**")
    order = [step.index(marker) for marker in ("**Measured row.**", "**Line factor.**", "**Family factor.**", "**Basis rate.**")]
    assert order == sorted(order)
    for field in ("measured_rows", "rows_at_basis", "measured_on"):
        assert field in step, field


def test_gcp_runs_the_offer_in_its_own_step_0_and_prices_from_the_runs_file() -> None:
    orchestrator = _text("gcp-to-aws/references/phases/estimate/estimate.md")
    step = orchestrator[orchestrator.index("### Step 0c: Region rates"):orchestrator.index("### Pricing Hierarchy")]
    assert "is a commercial AWS Region, us-east-1 included, and an infrastructure estimate will run (outer Estimate; an inner workshop reprice makes no offer), load `references/vendored/pricing/region-rates.md` and follow it before any sub-estimate file" in step
    infra = _text("gcp-to-aws/references/phases/estimate/estimate-infra-region-rates.md")
    rule = infra[infra.index("**Target-Region pricing.**"):].split("\n", 1)[0]
    assert "`$MIGRATION_DIR/region-rates.json` has `status` `measured` for that Region" in rule and "pricing-regions.md" in rule
    mapping = _text("gcp-to-aws/references/shared/pricing-regions.md")
    assert "`$MIGRATION_DIR/region-rates.json` has `status` `measured` for the target Region" in mapping and "us-east-1 included" in mapping
    assert "has `status` `declined` or `unavailable`, skip this section" in mapping


@pytest.mark.parametrize("skill", ["azure-to-aws", "heroku-to-aws", "render-to-aws"])
def test_estimate_cannot_complete_for_another_region_without_a_recorded_answer_to_the_offer(skill: str) -> None:
    """The offer is an instruction in prose; the completion check is what stops a run that skipped it."""
    text = _text(f"{skill}/references/phases/estimate/estimate.md")
    front = text[4:text.index("\n---\n", 4)]
    post = front[front.index("_postconditions:"):]
    asserts = [line for line in post.splitlines() if "region-rates.json exists in $MIGRATION_DIR" in line]
    assert len(asserts) == 1, skill
    line = asserts[0]
    assert "its region is that target Region" in line
    # outer run only: region-rates.md makes no offer in a what-if workshop, so a Region what-if must not need the file
    assert "this is the outer Estimate run (not a what-if workshop reprice)" in line
    # commercial Regions only: a GovCloud target has no offer, no factors and no file
    assert ("the design's target Region is a commercial AWS Region, us-east-1 included (a three-part code such as eu-south-2 or us-east-1 that does not start "
            "with cn-; us-gov-west-1 and us-iso-east-1 are not commercial)") in line
    assert "its status is one of {measured, declined, unavailable}" in line
    assert "it never asks the user, calls a tool, or writes the file" in line, "a gate reads; the procedure does the work"
    assert post[post.index(line) + len(line):].lstrip().startswith("_on_failure: _halt_and_inform")


def test_gcp_estimate_gate_checks_the_recorded_answer_and_names_the_recovery() -> None:
    text = _text("gcp-to-aws/references/phases/estimate/estimate.md")
    gate = text[text.index("## Completion Handoff Gate"):text.index("### Inner workshop reprice")]
    assert ("- Outer Estimate only (an inner workshop reprice skips this check), when `design_constraints.target_region` is a commercial AWS Region, "
            "us-east-1 included (a three-part code such as `eu-south-2` or `us-east-1` that does not start with `cn-`; `us-gov-west-1` and `us-iso-east-1` are not "
            "commercial): `$MIGRATION_DIR/region-rates.json` exists, its `region` is that Region, "
            "and its `status` ∈ `{measured, declined, unavailable}`") in gate
    step = text[text.index("### Step 0c: Region rates"):text.index("### Pricing Hierarchy")]
    assert "(outer Estimate; an inner workshop reprice makes no offer)" in step
    assert "Read the file only; do not ask, look up or write here." in gate
    assert "or Step 0c of this file when the failing field is `region-rates.json`" in gate
    procedure = _flat(PROCEDURE.read_text(encoding="utf-8"))
    assert "When that check fails, the offer was skipped: run this procedure, then re-run Estimate" in procedure
    assert "It applies to the outer Estimate run only: a what-if workshop reprice is not checked, because this procedure makes no offer there" in procedure
    assert "requires this file for any commercial target Region, us-east-1 included" in procedure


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
    # the per-Region data files of the earlier design: rates are now measured for the run
    "pricing/regions/",
    "regions/<region>.json",
    "regions/<target_region>.json",
    "aws-infra-pricing-regions.json",
    "the Region file",
    "the regions file",
    "no measured file",
    "measured files",
)


def test_no_surface_still_names_the_removed_region_files_or_says_an_unlisted_region_stays_on_us_east_1() -> None:
    """Grep every textual form, in every skill, the tools and the contracts. Each stale form survived one sweep."""
    hits = []
    roots = [SKILLS, PLUGIN_ROOT / "tools", PLUGIN_ROOT / "scripts" / "contracts"]
    for root in roots:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix not in {".md", ".json", ".py"} or "node_modules" in path.parts or ".venv" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            hits += [(str(path.relative_to(PLUGIN_ROOT)), form) for form in STALE_FORMS if form in text]
    assert hits == [], hits


def test_region_rates_fragment_loads_for_any_non_us_east_1_target_including_non_commercial() -> None:
    """A non-commercial target (e.g. a GovCloud Region) never gets a measured region-rates.json, because
    estimate.md Step 0c offers measured rates for commercial Regions only. The load trigger must therefore
    fire for ANY Region other than us-east-1, not just commercial ones; otherwise such a target falls into
    the plain us-east-1 branch and loses the widened band and region_factor the base rule records."""
    pointer = (_text("gcp-to-aws/references/phases/estimate/estimate-infra.md")
               .split("**Target-Region pricing.**", 1)[1].split("\n", 1)[0])
    assert "any Region other than us-east-1" in pointer
    assert "commercial Region other than us-east-1" not in pointer
    assert "load `estimate-infra-region-rates.md`" in pointer


def test_observability_fragment_is_unconditional_on_the_infra_estimate_route() -> None:
    """Part 2B observability cost depends on per-service custom metrics, alert policies, billing log/trace
    volume and detected tracing — inputs no resource-type list captures (EKS was also absent). The fragment
    must load on every infrastructure estimate, never gated to a resource-type set that can record a false $0,
    so it sits on the main estimate route rather than a conditional one."""
    part2b = (_text("gcp-to-aws/references/phases/estimate/estimate-infra.md")
              .split("## Part 2B", 1)[1].split("## Part 2C", 1)[0])
    assert "Load `estimate-infra-observability.md`" in part2b
    assert "run it on every infrastructure estimate" in part2b
    assert "log-, metric-, or trace-emitting resource" not in part2b  # the removed resource-type gate
    assert "record the `observability` entry as $0" not in part2b  # the removed $0 shortcut
    routes = json.loads((SKILLS / "gcp-to-aws" / "references" / "phase-load-manifest.json")
                        .read_text(encoding="utf-8"))["routes"]
    assert "references/phases/estimate/estimate-infra-observability.md" in routes["estimate (infra route)"]["files"]
    assert "estimate: observability" not in routes


def _region_factor(node):
    if isinstance(node, dict):
        if "region_factor" in node:
            return node["region_factor"]
        for value in node.values():
            found = _region_factor(value)
            if found:
                return found
    return None


@pytest.mark.parametrize("schema", [
    "shared/estimate/estimation-infra.schema.json",
    "render-to-aws/references/shared/schema-render-estimation-infra.json",
])
def test_both_estimation_schemas_carry_the_region_factor_fields_and_name_the_runs_file(schema: str) -> None:
    props = _region_factor(json.loads(_text(schema)))["properties"]
    assert props["measured_rows"]["type"] == "integer" and props["measured_rows"]["minimum"] == 0
    assert props["rows_at_basis"]["type"] == "integer" and props["rows_at_basis"]["minimum"] == 0
    assert props["measured_on"]["type"] == "string"
    assert "region-rates.json" in props["measured_rows"]["description"] and "region-rates.json" in props["measured_on"]["description"]


@pytest.mark.parametrize("schema", [
    "shared/estimate/estimation-infra.schema.json",
    "render-to-aws/references/shared/schema-render-estimation-infra.json",
])
def test_a_measured_region_factor_validates_and_a_malformed_one_does_not(schema: str) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    sub = _region_factor(json.loads(_text(schema)))
    good = {"target_region": "eu-south-2", "basis_region": "us-east-1", "applied": True, "measured_rows": 14, "rows_at_basis": 3,
            "measured_on": "2026-12-03", "factors": {}, "line_factors": {}}
    jsonschema.validate(good, sub)
    for bad in ({**good, "measured_rows": -1}, {**good, "rows_at_basis": 1.5}, {**good, "measured_on": 20261203},
                {**good, "invented": 1}, {k: v for k, v in good.items() if k != "applied"}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, sub)


# --------------------------------------------------------------------------- gcp's own tables
GCP_CACHE = SKILLS / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md"
GCP_TABLES = {  # heading in pricing-cache.md -> the pricing-file table its rows are looked up in
    "### EC2 (On-Demand, Linux, x86)": "ec2.instances",
    "### Aurora PostgreSQL (On-Demand)": "aurora_postgresql.instances",
    "### RDS PostgreSQL (On-Demand, Multi-AZ)": "rds_postgresql.instances",
    "### ElastiCache Valkey (On-Demand)": "elasticache.nodes",
}


def _gcp_rows(heading: str) -> dict[str, float]:
    text = GCP_CACHE.read_text(encoding="utf-8")
    block = text[text.index(heading):].split("\n### ", 1)[0].split("\n## ", 1)[0]
    rows = {}
    for line in block.splitlines():
        m = re.match(r"\|\s*([a-z0-9.]+)\s*\|\s*\$?([0-9.]+)\s*\|", line)
        if m and m.group(1) not in ("Instance", "Node"):
            rows[m.group(1)] = float(m.group(2))
    return rows


@pytest.mark.parametrize("heading", sorted(GCP_TABLES))
def test_gcp_cache_rows_equal_the_pricing_file_row_they_are_mapped_to(heading: str) -> None:
    """gcp-to-aws looks its table rows up by name in the measured rates, so a row must be the same SKU at the same
    us-east-1 rate as the row the lookup script checks its query against."""
    basis = tool.table_rows(pricing, GCP_TABLES[heading])
    rows = _gcp_rows(heading)
    assert rows, heading
    compared = 0
    for name, rate in rows.items():
        if name in basis:
            compared += 1
            assert abs(rate - basis[name]) <= max(1e-9, basis[name] * 0.0015), (heading, name, rate, basis[name])
    assert compared >= 3, (heading, compared)


def test_gcp_mapping_table_names_only_keys_the_lookup_can_return() -> None:
    section = _text("gcp-to-aws/references/shared/pricing-regions.md")
    table_rows = [line for line in section.splitlines() if line.startswith("|")]
    names = re.findall(r"`([a-z0-9_]+\.[a-z0-9_<>.]+)`", "\n".join(table_rows))
    checked = 0
    for name in names:
        if name.startswith("references"):
            continue
        if "<" in name:
            assert name.split(".<", 1)[0] in tool.TABLES, name
        else:
            assert name in PATHS, name
        checked += 1
    assert checked >= 22


# --------------------------------------------------------------------------- a us-east-1 check reaches every skill's estimate and report
def _skill_text(*parts: str) -> str:
    return (PLUGIN_ROOT / "skills" / Path(*parts)).read_text(encoding="utf-8")


def test_gcp_to_aws_prices_a_measured_us_east_1_file_and_records_the_check() -> None:
    """gcp-to-aws prices through its own files, so its rule is pinned here: price_changes rows take the live rate and are recorded."""
    estimate = _skill_text("gcp-to-aws", "references", "phases", "estimate", "estimate-infra-region-rates.md")
    rule = estimate[estimate.index("**Target-Region pricing.**"):].split("\n", 1)[0]
    for needed in ("When the target is us-east-1 and", "has `status` `measured` for it", "a row under `price_changes` is priced at its live rate",
                   "`pricing_source.live_check = { checked_rows, measured_rows, measured_on, price_changes }` (not `region_factor`"):
        assert needed in rule, needed
    assert "us-east-1 included" in _skill_text("gcp-to-aws", "references", "shared", "pricing-regions.md").split("\n", 3)[2]
    assert "a row under its `price_changes` takes its live rate" in _skill_text("gcp-to-aws", "references", "shared", "pricing-cache.md")
    assert "they equal the cached rates, except the rows under `price_changes`" in _skill_text("gcp-to-aws", "references", "phases", "estimate", "estimate.md")


@pytest.mark.parametrize("schema", [("shared", "estimate", "estimation-infra.schema.json"),
                                    ("render-to-aws", "references", "shared", "schema-render-estimation-infra.json")])
def test_both_estimation_infra_schemas_define_the_us_east_1_live_check(schema) -> None:
    pricing_source = json.loads(_skill_text(*schema))["properties"]["pricing_source"]["properties"]
    live = pricing_source["live_check"]
    assert live["required"] == ["checked_rows", "measured_rows", "measured_on", "price_changes"] and live["additionalProperties"] is False
    assert set(live["properties"]["price_changes"]["additionalProperties"]["required"]) == {"live", "cached"}
    assert live["properties"]["checked_rows"]["minimum"] == 1 and live["properties"]["measured_rows"]["minimum"] == 0


@pytest.mark.parametrize("schema", [("shared", "estimate", "estimation-infra.schema.json"),
                                    ("heroku-to-aws", "references", "vendored", "estimate", "estimation-infra.schema.json"),
                                    ("render-to-aws", "references", "shared", "schema-render-estimation-infra.json")])
def test_live_check_validates_when_the_design_prices_no_row_and_rejects_a_missing_checked_count(schema) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    live = json.loads(_skill_text(*schema))["properties"]["pricing_source"]["properties"]["live_check"]
    good = {"checked_rows": 167, "measured_rows": 0, "measured_on": "2026-12-03", "price_changes": {}}
    jsonschema.validate(good, live)
    jsonschema.validate({**good, "measured_rows": 6, "price_changes": {"fargate.vcpu_hour": {"live": 0.05, "cached": 0.04048}}}, live)
    for bad in ({k: v for k, v in good.items() if k != "checked_rows"}, {**good, "checked_rows": 0}, {**good, "measured_rows": -1}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, live)


def test_live_check_reports_the_checked_count_and_lists_only_priced_changes() -> None:
    mode = " ".join(_skill_text("shared", "estimate", "pricing-mode.md").split())
    for needed in ("`checked_rows` is the number of rows in the file's `rates`", "`measured_rows` the number of those rows this estimate prices (0 when the design uses none)",
                   "`price_changes` only the file's `price_changes` entries for rows this estimate prices"):
        assert needed in mode, needed


@pytest.mark.parametrize("doc", [("heroku-to-aws", "references", "phases", "generate", "generate-report.md"),
                                 ("gcp-to-aws", "references", "phases", "generate", "generate-artifacts-report.md"),
                                 ("azure-to-aws", "references", "phases", "generate", "generate-artifacts-report.md"),
                                 ("render-to-aws", "references", "phases", "generate", "generate-artifacts-report.md"),
                                 ("shared", "report", "report-decision-core.md")])
def test_every_report_names_the_rows_a_us_east_1_check_changed(doc) -> None:
    text = _skill_text(*doc)
    assert "`pricing_source.live_check`" in text and "`price_changes`" in text
    assert "<checked_rows> cached rows checked against the AWS Price List" in text and "<measured_rows> cached rows" not in text


def test_the_procedure_does_not_promise_a_wrong_rate_is_impossible_for_us_east_1() -> None:
    procedure = " ".join(_skill_text("shared", "pricing", "region-rates.md").split())
    assert "cannot return a wrong rate there" in procedure and "can still return a wrong rate inside that band" in procedure
    assert procedure.count("cannot return a wrong rate") == 1
