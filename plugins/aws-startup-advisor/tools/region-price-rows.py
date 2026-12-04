#!/usr/bin/env python3
"""region-price-rows.py: measure the pricing file's rate rows in a target Region.

WHY: `skills/shared/pricing/aws-infra-pricing.json` holds us-east-1 rates. Step 0c of
`pricing-mode.md` used to scale them with a family factor measured on a few hourly rates. A factor
is wrong for rows it never measured and cannot say whether a row is offered in the Region at all.
This tool measures the rows themselves on the AWS Price List API and writes them to
`skills/shared/pricing/regions/<region>.json`, one small file per Region, keyed by the same path the pricing file uses
(`fargate.per_vcpu_hour`, `rds_postgresql.instances.db.t4g.medium`). A row present for a Region is
used as is; a row absent for it falls back to the factor.

THE CHECK THAT KEEPS THE MAPPING HONEST: every row is also measured in the basis Region, us-east-1,
and `tests/test_region_price_rows.py` requires the measured value to equal the pricing file's
value. A query that selects the wrong SKU shows up as a mismatch there, so a row is only published
for a Region when its query reproduces the committed us-east-1 rate.

It calls `aws pricing get-products` (credentials needed; the Pricing API is served from
us-east-1). CI never runs it: the committed file is its output.

Usage:
    python3 tools/region-price-rows.py --regions us-east-1 ap-southeast-1   # print JSON, write nothing
    python3 tools/region-price-rows.py --all --write                         # every Region in the factor table
    python3 tools/region-price-rows.py --regions eu-south-2 --write          # add or refresh one Region
Stdlib only.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PRICING = PLUGIN_ROOT / "skills" / "shared" / "pricing" / "aws-infra-pricing.json"
OUT_DIR = PLUGIN_ROOT / "skills" / "shared" / "pricing" / "regions"
BASIS = "us-east-1"
HOURS = 730
PFX = r"^(?:[A-Z0-9]+-)?"  # the Region prefix on a usagetype: USE1-, APS1-, none for us-east-1 on some SKUs

_spec = importlib.util.spec_from_file_location("region_line_rates", PLUGIN_ROOT / "tools" / "region-line-rates.py")
line_rates = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(line_rates)  # reuse the six storage lines measured for the line factors


def S(service: str, usage: str, *, desc: str | None = None, begin: str = "0", scale: float = 1.0, **filters: str) -> dict:
    return {"service": service, "usage": usage, "desc": desc, "begin": begin, "scale": scale, "filters": filters}


# pricing-file path -> query. `usage` is matched after the Region prefix; `desc` against groupDescription.
SINGLES: dict[str, dict] = {
    "fargate.per_vcpu_hour": S("AmazonECS", r"Fargate-vCPU-Hours:perCPU"),
    "fargate.per_gb_mem_hour": S("AmazonECS", r"Fargate-GB-Hours"),
    "fargate.per_vcpu_hour_arm64": S("AmazonECS", r"Fargate-ARM-vCPU-Hours:perCPU"),
    "fargate.per_gb_mem_hour_arm64": S("AmazonECS", r"Fargate-ARM-GB-Hours"),
    "alb.monthly_fixed": S("AWSELB", r"LoadBalancerUsage", desc=r"^LoadBalancer hourly usage by Application Load Balancer$", scale=HOURS),
    "alb.per_lcu_hour": S("AWSELB", r"LCUUsage", desc=r"^Used Application Load Balancer capacity units-hr$"),
    "nlb.monthly_fixed": S("AWSELB", r"LoadBalancerUsage", desc=r"^LoadBalancer hourly usage by Network Load Balancer$", scale=HOURS),
    "nlb.per_lcu_hour": S("AWSELB", r"LCUUsage", desc=r"^Used Network Load Balancer capacity units-hr$"),
    "nat_gateway.monthly_fixed": S("AmazonEC2", r"NatGateway-Hours", scale=HOURS, productFamily="NAT Gateway"),
    "eks.control_plane_monthly": S("AmazonEKS", r"AmazonEKS-Hours:perCluster", scale=HOURS),
    "sqs.standard_per_million_requests": S("AWSQueueService", r"Requests-RBP", scale=1e6),
    "sqs.fifo_per_million_requests": S("AWSQueueService", r"Requests-FIFO-RBP", scale=1e6),
    "sns.per_million_publishes": S("AmazonSNS", r"Requests-Tier1", begin="1000000", scale=1e6),
    "sns.sqs_delivery_per_million": S("AmazonSNS", r"DeliveryAttempts-SQS", scale=1e6),
    "sns.http_delivery_per_million": S("AmazonSNS", r"DeliveryAttempts-HTTP", begin="100000", scale=1e6),
    "cloudwatch.log_ingestion_per_gb": S("AmazonCloudWatch", r"DataProcessing-Bytes", desc=r"^Existing system, application, and custom log files$"),
    "cloudwatch.log_storage_per_gb_month": S("AmazonCloudWatch", r"TimedStorage-ByteHrs", desc=r"Amazon CloudWatch Logs Storage"),
    "cloudwatch.custom_metric_month": S("AmazonCloudWatch", r"CW:MetricMonitorUsage"),
    "cloudwatch.standard_alarm_month": S("AmazonCloudWatch", r"CW:AlarmMonitorUsage", desc=r"^CloudWatch Alarms$"),
    "cloudwatch.xray_per_million_traces": S("AWSXRay", r"XRay-TracesStored", scale=1e6),
    "lambda.per_request": S("AWSLambda", r"Request"),
    "lambda.per_gb_second_x86_first_6b": S("AWSLambda", r"Lambda-GB-Second"),
    "lambda.per_gb_second_x86_over_6b": S("AWSLambda", r"Lambda-GB-Second", begin="6000000000"),
    "lambda.per_gb_second_arm64_first_6b": S("AWSLambda", r"Lambda-GB-Second-ARM"),
    "lambda.per_gb_second_arm64_over_6b": S("AWSLambda", r"Lambda-GB-Second-ARM", begin="7500000000"),
    "efs.standard_per_gb_month": S("AmazonEFS", r"TimedStorage-ByteHrs"),
    "efs.infrequent_access_per_gb_month": S("AmazonEFS", r"IATimedStorage-ET-ByteHrs"),
    "efs.infrequent_access_legacy_throughput_per_gb_month": S("AmazonEFS", r"IATimedStorage-ByteHrs"),
    "efs.provisioned_throughput_per_mibps_month": S("AmazonEFS", r"ProvisionedTP-MiBpsHrs"),
    "ecr.storage_per_gb_month": S("AmazonECR", r"TimedStorage-ByteHrs"),
}

EC2_FILTERS = {"productFamily": "Compute Instance", "operatingSystem": "Linux", "tenancy": "Shared",
               "capacitystatus": "Used", "preInstalledSw": "NA"}
# table path -> (service, filters, usage template with {x}, scale)
TABLES: dict[str, dict] = {
    # `usage` is matched after the Region prefix. `{x}` is the row name, regex-escaped. RDS shortens sizes in
    # usagetype (db.m6g.xl, db.r6g.2xl), so the row is chosen by the instanceType filter and `usage` only picks the SKU kind.
    "ec2.instances": {"service": "AmazonEC2", "filters": EC2_FILTERS, "usage": r"BoxUsage:{x}", "scale": 1.0},
    "eks.node_rates_monthly": {"service": "AmazonEC2", "filters": EC2_FILTERS, "usage": r"BoxUsage:{x}", "scale": HOURS},
    "rds_postgresql.instances": {
        "service": "AmazonRDS", "filters": {"databaseEngine": "PostgreSQL", "deploymentOption": "Multi-AZ"},
        "usage": r"Multi-AZUsage:[^:]+", "scale": 1.0,
    },
    "aurora_postgresql.instances": {
        "service": "AmazonRDS", "filters": {"databaseEngine": "Aurora PostgreSQL", "deploymentOption": "Single-AZ"},
        "usage": r"InstanceUsage:[^:]+", "scale": 1.0,  # not InstanceUsageIOOptimized, not UnusedBox
    },
    "elasticache.nodes": {
        "service": "AmazonElastiCache", "filters": {"cacheEngine": "Valkey"}, "usage": r"NodeUsage:{x}", "scale": 1.0,
    },
    # MSK has no instanceType attribute: the broker size is only in the usagetype (USE1-Kafka.m5.large)
    "msk.brokers": {"service": "AmazonMSK", "filters": {}, "usage": r"Kafka\.{x}", "scale": 1.0, "no_inst_filter": True, "strip": "kafka."},
    # DMS: the instanceType attribute drops the "dms." prefix; single-AZ is InstanceUsg
    "dms.instances": {
        "service": "AWSDatabaseMigrationSvc", "filters": {}, "usage": r"InstanceUsg:{x}", "scale": 1.0, "inst_strip": "dms.",
    },
}
# sections left on the factor, with the reason, so a reader can tell "not measured" from "forgotten"
NOT_MEASURED = {
    "ebs": "storage line: measured as a line factor (ebs.gp3_per_gb_month), not as a row",
    "route53": "the Route 53 pricing page lists one hosted-zone and query price, not one per Region",
    "waf": "regional but flat per web ACL and rule; not mapped yet",
    "waf_pricing_from_2027_02_01": "future price, not on the Price List yet",
    "step_functions": "not mapped yet",
    "eventbridge_scheduler": "not mapped yet",
    "cloud_map": "not mapped yet",
    "ssm_parameter_store": "not mapped yet",
    "elasticache_serverless": "not mapped yet",
    "cognito": "not mapped yet",
    "lambda_durable_functions": "not mapped yet",
    "rds_proxy": "no Price List row matched the query yet",
    "efs.elastic_throughput": "no Price List row matched the query yet",
    "ecr.image_signing_per_request": "no Price List row matched the query yet",
    "fast_path_services (except s3)": "SES, EventBridge, Amazon MQ, OpenSearch, CloudFront are not mapped yet",
}

# Regions a region map outside this tree can send a user to (the GCP map, which lands with its own PR). Listed so this PR's data
# does not go stale the day that map merges; target_regions() reads every map that is present as well.
EXTRA_REGIONS = ("ap-southeast-7",)

_cache: dict[tuple, list[dict]] = {}


def get_products(service: str, region: str, filters: dict[str, str]) -> list[dict]:
    key = (service, region, tuple(sorted(filters.items())))
    if key in _cache:
        return _cache[key]
    args = ["aws", "pricing", "get-products", "--service-code", service, "--region", "us-east-1", "--output", "json",
            "--filters", f"Type=TERM_MATCH,Field=regionCode,Value={region}"]
    args += [f"Type=TERM_MATCH,Field={f},Value={v}" for f, v in filters.items()]
    for attempt in range(8):
        proc = subprocess.run(args, capture_output=True, text=True, timeout=300)
        if proc.returncode == 0:
            break
        time.sleep(min(60, 3 * 2 ** attempt))  # Throttling is the usual failure; back off
    else:
        raise RuntimeError(f"get-products {service} {region} {filters}: {proc.stderr.strip()[:300]}")
    out = [json.loads(item) for item in json.loads(proc.stdout).get("PriceList", [])]
    _cache[key] = out
    return out


def _dims(product: dict) -> list[dict]:
    return [d for term in product["terms"].get("OnDemand", {}).values() for d in term["priceDimensions"].values()]


def select(products: list[dict], usage: str, desc: str | None, begin: str, scale: float) -> tuple[str, float | None]:
    """('ok', value) when exactly one distinct price is selected, else ('none'|'ambiguous', None)."""
    usage_rx = re.compile(PFX + "(?:" + usage + ")$")
    desc_rx = re.compile(desc) if desc else None
    prices: set[float] = set()
    for product in products:
        attrs = product["product"]["attributes"]
        if not usage_rx.search(attrs.get("usagetype", "")):
            continue
        if desc_rx and not desc_rx.search(attrs.get("groupDescription", "")):
            continue
        for dim in _dims(product):
            if dim.get("beginRange") == begin:
                prices.add(float(dim["pricePerUnit"]["USD"]))
    if not prices:
        return "none", None
    if len(prices) > 1:
        return "ambiguous", None
    return "ok", float(f"{prices.pop() * scale:.10g}")


def measure_single(path: str, region: str) -> tuple[str, float | None]:
    q = SINGLES[path]
    return select(get_products(q["service"], region, q["filters"]), q["usage"], q["desc"], q["begin"], q["scale"])


def measure_table_row(table: str, name: str, region: str) -> tuple[str, float | None]:
    spec = TABLES[table]
    filters = dict(spec["filters"])
    if not spec.get("no_inst_filter"):
        filters["instanceType"] = name.removeprefix(spec.get("inst_strip", ""))
    usage_name = name.removeprefix(spec.get("strip", ""))
    return select(get_products(spec["service"], region, filters), spec["usage"].replace("{x}", re.escape(usage_name)), None, "0", spec["scale"])


def pricing_paths(pricing: dict) -> list[tuple[str, ...]]:
    """Every measurable row as a tuple path into the pricing file (row names may contain dots)."""
    paths: list[tuple[str, ...]] = [tuple(p.split(".")) for p in SINGLES]
    for table in TABLES:
        node = pricing
        for part in table.split("."):
            node = node[part]
        paths += [tuple(table.split(".")) + (k,) for k in node if not k.startswith("_")]
    return paths


def _put(tree: dict, path: tuple[str, ...], value: float) -> None:
    for part in path[:-1]:
        tree = tree.setdefault(part, {})
    tree[path[-1]] = value


def _sorted(tree: Any) -> Any:
    return {k: _sorted(v) for k, v in sorted(tree.items())} if isinstance(tree, dict) else tree


def measure_region(region: str, pricing: dict) -> dict[str, Any]:
    """{'rates': nested like the pricing file, 'unresolved': {'a.b.c': why}}."""
    rates: dict[str, Any] = {}
    unresolved: dict[str, str] = {}
    tables = {tuple(t.split(".")): t for t in TABLES}

    def one(path: tuple[str, ...]):
        table = tables.get(path[:-1])
        if table:
            return path, measure_table_row(table, path[-1], region)
        return path, measure_single(".".join(path), region)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for path, (status, value) in pool.map(one, pricing_paths(pricing)):
            if status == "ok":
                _put(rates, path, value)
            else:
                unresolved[".".join(path)] = status
    return {"rates": _sorted(rates), "unresolved": dict(sorted(unresolved.items()))}


def target_regions(pricing: dict) -> list[str]:
    """Regions the skills can send a user to: the factor table plus every AWS Region a region map names."""
    found = set(pricing["region_multipliers"]["factors"]) | set(EXTRA_REGIONS)
    for path in sorted((PLUGIN_ROOT / "skills").glob("*/knowledge/design/*-region-map.json")):
        found |= set(re.findall(r'"((?:us|eu|ap|sa|ca|me|af|il|mx)-[a-z]+-\d)"', path.read_text()))
    return sorted(found)


def write_region(region: str, measured: dict[str, Any], measured_on: str) -> None:
    """One file per Region (about 6 KB), so an agent reads only the Region it needs and never a truncated whole."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    doc = {
        "_comment": (
            f"Measured {region} rates for the rows of aws-infra-pricing.json (On Demand; Linux, PostgreSQL and Valkey as the pricing "
            "file's rows define them), from tools/region-price-rows.py. `rates` mirrors the pricing file, so a row is looked up by the "
            "same path and used as is. A row in `unresolved` was not measured here (often an instance class the Region does not offer) "
            "and falls back to region_multipliers. The us-east-1 file is the proof the queries are right: it equals the pricing file."
        ),
        "region": region,
        "basis_region": BASIS,
        "measured_on": measured_on,
        "source": "AWS Price List API via aws pricing get-products",
        "rates": measured["rates"],
        "unresolved": measured["unresolved"],
    }
    (OUT_DIR / f"{region}.json").write_text(json.dumps(doc, indent=1) + "\n")


def write_index(measured_on: str) -> None:
    regions = sorted(p.stem for p in OUT_DIR.glob("*.json") if p.stem != "index")
    oldest = min(json.loads((OUT_DIR / f"{r}.json").read_text())["measured_on"] for r in regions)
    index = {
        "_comment": "Index of the per-Region files next to it. Not vendored: tools and tests read it, the skills read a Region file directly. "
                    "`as_of` is the oldest Region file's measured_on; tools/pricing-staleness.py reads it with `max_age_days`.",
        "basis_region": BASIS,
        "hours_per_month": HOURS,
        "as_of": oldest,
        "max_age_days": 30,
        "measured_on": measured_on,
        "regions": regions,
        "not_measured": NOT_MEASURED,
    }
    (OUT_DIR / "index.json").write_text(json.dumps(index, indent=1) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--regions", nargs="*", default=[])
    ap.add_argument("--all", action="store_true", help="the factor table plus every Region a region map names")
    ap.add_argument("--write", action="store_true", help="write regions/<region>.json as each Region finishes, then the index")
    ap.add_argument("--skip-existing", action="store_true", help="with --write, do not re-measure a Region whose file exists")
    ap.add_argument("--measured-on", default=time.strftime("%Y-%m-%d"))
    args = ap.parse_args()
    pricing = json.loads(PRICING.read_text())
    regions = list(args.regions)
    if args.all:
        regions += [r for r in target_regions(pricing) if r not in regions]
    if not regions:
        ap.error("give --regions or --all")
    result: dict[str, Any] = {}
    for region in regions:
        if args.skip_existing and (OUT_DIR / f"{region}.json").exists():
            continue
        result[region] = measure_region(region, pricing)
        print(f"{region}: {sum(1 for _ in _leaves(result[region]['rates']))} rows, {len(result[region]['unresolved'])} unresolved", file=sys.stderr, flush=True)
        if args.write:
            write_region(region, result[region], args.measured_on)
    if args.write:
        write_index(args.measured_on)
    else:
        json.dump(result, sys.stdout, indent=1)
    return 0


def _leaves(tree: Any):
    for value in tree.values():
        if isinstance(value, dict):
            yield from _leaves(value)
        else:
            yield value


if __name__ == "__main__":
    sys.exit(main())
