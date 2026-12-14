#!/usr/bin/env python3
"""region-price-rows.py: the query catalog for measured Region rates, and the lookup script built from it.

WHY: `skills/shared/pricing/aws-infra-pricing.json` holds us-east-1 rates. For another Region, Step 0c of
`pricing-mode.md` scales them with `region_multipliers` (a family factor from a small basket of hourly
rates, or a line factor). A factor is a basket mean, so it is off for rows the basket never measured and
cannot say whether a Region offers a row at all. A user who signs in to the AWS MCP Server can have the
rows themselves measured on the AWS Price List API, in their target Region, during Estimate.

This file is the single source of the queries that do that:

- `SINGLES` and `TABLES` map a pricing-file path (`fargate.per_vcpu_hour`,
  `rds_postgresql.instances.db.t4g.medium`) to the Price List query that selects its SKU.
- `--write-lookup` renders `skills/shared/pricing/region-rates-lookup.py` from them. That file is what a
  skill passes to the AWS MCP Server tool `aws___run_script`; it is generated, so edit this tool and
  regenerate. `--check-lookup` fails when the committed file is not what this tool renders
  (`tests/test_region_price_rows.py` runs the same comparison).
- `--regions` measures rows from a maintainer's shell with `aws pricing get-products` (credentials needed;
  the Pricing API is served from us-east-1) and prints JSON. Nothing is written. It is how the
  `region_multipliers._evidence` rows for a new Region are read, and how a query is checked by hand.

THE CHECK THAT KEEPS THE MAPPING HONEST: the lookup script carries the pricing file's us-east-1 rate for
every row and measures us-east-1 next to the target Region. For another Region a row is returned only when
its query reproduces that us-east-1 rate, so a query that selects the wrong SKU, or a script that was
altered on the way to the tool, yields an unresolved row and never a wrong rate.

A us-east-1 target has no second Region to hold the query against, so the check is weaker there: it asks
only that the query finds exactly one live price and that the price is between LIVE_RATIO_MIN and
LIVE_RATIO_MAX times the pricing file's (a real price move is accepted; a wrong SKU is almost always
further off, and is `self_check_failed`). A live price within TOLERANCE of the pricing
file's is rounding and keeps the cached rate. Any other live price is measured as the rate and listed under
`price_changes` with both numbers, so the estimate uses the current price and every row it prices differently
from the pricing file is named. Inside that band a query that matches a different product
or a script altered on the way to the tool can still return a wrong rate, which is why every changed row is
named to the user and why the pricing file is the thing to refresh.

LIMITS OF `aws___run_script` THE LOOKUP IS BUILT AROUND (measured 2026-12-05): a script may make at most
100 API calls, one call may return at most about 6.2 MB, and a page holds at most 1,000 products. So a
table is fetched with one request for both Regions, except EC2, whose page is too large and is fetched
per instance type. `planned_requests()` counts the requests; the test keeps the count under the limit.

Usage:
    python3 tools/region-price-rows.py --write-lookup                       # regenerate the lookup script
    python3 tools/region-price-rows.py --check-lookup                       # exit 1 when it is out of date
    python3 tools/region-price-rows.py --regions us-east-1 ap-southeast-1   # measure from a shell, print JSON
Stdlib only.
"""
from __future__ import annotations

import argparse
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
LOOKUP = PLUGIN_ROOT / "skills" / "shared" / "pricing" / "region-rates-lookup.py"
BASIS = "us-east-1"
HOURS = 730
TOLERANCE = 0.0015  # a measured us-east-1 rate within 0.15% of the pricing file's reproduces it
LIVE_RATIO_MIN, LIVE_RATIO_MAX = 0.5, 2.0  # a us-east-1 target accepts a live price only within this band of the pricing file's
MAX_API_CALLS = 100  # aws___run_script refuses the 101st call of a script
PFX = r"^(?:[A-Z0-9]+-)?"  # the Region prefix on a usagetype: USE1-, APS1-, none for us-east-1 on some SKUs
PLACEHOLDER = "SET_TARGET_REGION"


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
# table path -> query for its rows. `usage` is matched after the Region prefix; `{x}` is the row name,
# regex-escaped. A row is picked by its `instanceType` attribute: RDS shortens sizes in usagetype (db.m6g.xl,
# db.r6g.2xl), so `usage` there only picks the SKU kind. `per_row_request` adds the instance type to the request
# as well: one EC2 page for a whole table is larger than a script call may return.
TABLES: dict[str, dict] = {
    "ec2.instances": {"service": "AmazonEC2", "filters": EC2_FILTERS, "usage": r"BoxUsage:{x}", "scale": 1.0, "per_row_request": True},
    "eks.node_rates_monthly": {"service": "AmazonEC2", "filters": EC2_FILTERS, "usage": r"BoxUsage:{x}", "scale": HOURS, "per_row_request": True},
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
    "compliance_posture": "regime-gated additive controls, classified region_multipliers.unmultiplied: priced at us-east-1 as usage-driven typical bands and opt-in controls, not per-Region Price List rows",
}

# A commercial Region, defined once: a three-part code that does not start with "cn-". It is the lookup script's own
# Region check and the contract's `region` pattern. Everything else (us-gov-west-1, us-iso-east-1, us-isob-east-1,
# eu-isoe-west-1, cn-north-1) is outside what the Price List lookup and the factor table cover. A region map can send
# a user there (Azure Government maps to us-gov-east-1 and us-gov-west-1), and a user can type one at Clarify:
# region-rates.md makes no offer for such a Region, Estimate's completion checks do not ask for region-rates.json, and
# Step 0c prices it at us-east-1 rates with the mismatch stated.
COMMERCIAL_REGION = r"^[a-z]{2}-[a-z]+-\d$"
_REGION_CODE = re.compile(r"^[a-z]{2}(?:-gov|-iso[a-z]?)?-[a-z]+-\d$")


# --------------------------------------------------------------------------- the rows
def _node(pricing: dict, path: str) -> Any:
    node = pricing
    for part in path.split("."):
        node = node[part]
    return node


def table_rows(pricing: dict, table: str) -> dict[str, float]:
    return {k: v for k, v in _node(pricing, table).items() if not k.startswith("_")}


def pricing_paths(pricing: dict) -> list[str]:
    """Every measurable row as a dotted path into the pricing file (a table row's name may itself contain dots)."""
    paths = list(SINGLES)
    for table in TABLES:
        paths += [f"{table}.{name}" for name in table_rows(pricing, table)]
    return paths


def _row_names(spec: dict, name: str) -> tuple[str | None, str]:
    """(instanceType attribute to match or None, the name as it appears in usagetype)."""
    instance = None if spec.get("no_inst_filter") else name.removeprefix(spec.get("inst_strip", ""))
    return instance, name.removeprefix(spec.get("strip", ""))


def planned_requests(pricing: dict) -> set[tuple]:
    """The distinct (service, filters) requests the lookup script makes. Each is at least one API call; a request
    whose answer exceeds 1,000 products takes one more per further page."""
    requests = {(q["service"], tuple(sorted(q["filters"].items()))) for q in SINGLES.values()}
    for table, spec in TABLES.items():
        for name in table_rows(pricing, table):
            filters = dict(spec["filters"])
            if spec.get("per_row_request"):
                filters["instanceType"] = _row_names(spec, name)[0]
            requests.add((spec["service"], tuple(sorted(filters.items()))))
    return requests


def is_commercial(region: str) -> bool:
    return bool(re.match(COMMERCIAL_REGION, region)) and not region.startswith("cn-")


def map_targets() -> set[str]:
    """Every AWS Region a region map can send a user to, read from the maps' values (any partition), not by a
    pattern over their text: a three-part pattern misses us-gov-east-1."""
    found: set[str] = set()

    def walk(node: Any, key: str = "") -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, str) and key in ("aws", "aws_region") and _REGION_CODE.match(node):
            found.add(node)

    for path in sorted((PLUGIN_ROOT / "skills").glob("*/knowledge/design/*-region-map.json")):
        walk(json.loads(path.read_text(encoding="utf-8")))
    return found


def target_regions(pricing: dict | None = None) -> list[str]:
    """The commercial Regions a region map can send a user to. Each needs factors in the pricing file."""
    return sorted(r for r in map_targets() if is_commercial(r))


# --------------------------------------------------------------------------- the lookup script
# Everything below the two data lines of the generated file. It runs inside aws___run_script: `call_boto3`,
# `asyncio`, `datetime`, `json` and `re` are provided there, imports are restricted, and the last expression is the
# script's return value. tests/test_region_price_rows.py executes it against a fake `call_boto3`.
RUNTIME = r'''
PFX = r"^(?:[A-Z0-9]+-)?"  # the Region prefix on a usagetype: USE1-, APS1-, none for us-east-1 on some SKUs
# (no nested quantifier in this pattern: the tool's code validation rejects those)
# Commercial Regions only: a three-part code that does not start with "cn-". A GovCloud or isolated-partition code
# (us-gov-west-1, us-iso-east-1) has more parts and does not fit the pattern. us-east-1 is allowed: the target and the
# basis are then the same Region, and the check below reads as "is the pricing file's rate still the live one".
if not re.match(r"^[a-z]{2}-[a-z]+-\d$", TARGET_REGION) or TARGET_REGION.startswith("cn-"):
    raise ValueError("set TARGET_REGION to the design's target Region (a commercial Region) before running; got " + repr(TARGET_REGION))
_calls = asyncio.Semaphore(4)
_cache = {}


async def _page(params):
    """One GetProducts page, retried with backoff (throttling is the usual failure)."""
    last = None
    for attempt in range(5):
        try:
            async with _calls:
                return await call_boto3(service_name="pricing", operation_name="GetProducts", region_name="us-east-1", params=params)
        except Exception as error:
            last = error
            if "Maximum number of tool calls" in str(error):
                break
            await asyncio.sleep(min(20, 2 * 2 ** attempt))
    raise last


async def _products(service, filters):
    """Products of one service for both Regions (one, when the target is the basis), split by regionCode. Follows NextToken: a page holds at most 1,000."""
    regions = BASIS_REGION if TARGET_REGION == BASIS_REGION else BASIS_REGION + "," + TARGET_REGION
    request = [{"Type": "ANY_OF", "Field": "regionCode", "Value": regions}]
    request += [{"Type": "TERM_MATCH", "Field": f, "Value": v} for f, v in sorted(filters.items())]
    by_region = {BASIS_REGION: [], TARGET_REGION: []}
    token = None
    for _ in range(20):
        params = {"ServiceCode": service, "Filters": request}
        if token:
            params["NextToken"] = token
        response = await _page(params)
        for item in response.get("PriceList", []):
            product = json.loads(item) if isinstance(item, str) else item
            region = product["product"]["attributes"].get("regionCode")
            if region in by_region:
                by_region[region].append(product)
        token = response.get("NextToken")
        if not token:
            return by_region
    raise RuntimeError("more than 20 pages for " + service)


def products_for(service, filters):
    """One request per (service, filters), shared by every row that needs it."""
    key = (service, tuple(sorted(filters.items())))
    if key not in _cache:
        _cache[key] = asyncio.ensure_future(_products(service, filters))
    return _cache[key]


def select(products, usage, desc, begin, scale, instance=None):
    """('ok', value) when exactly one distinct price is selected, else ('none' | 'ambiguous', None)."""
    usage_rx = re.compile(PFX + "(?:" + usage + ")$")
    desc_rx = re.compile(desc) if desc else None
    prices = set()
    for product in products:
        attrs = product["product"]["attributes"]
        if not usage_rx.search(attrs.get("usagetype", "")):
            continue
        if desc_rx and not desc_rx.search(attrs.get("groupDescription", "")):
            continue
        if instance and attrs.get("instanceType") != instance:
            continue
        for term in product["terms"].get("OnDemand", {}).values():
            for dim in term["priceDimensions"].values():
                if dim.get("beginRange") == begin:
                    prices.add(float(dim["pricePerUnit"]["USD"]))
    if not prices:
        return "none", None
    if len(prices) > 1:
        return "ambiguous", None
    return "ok", float("%.10g" % (prices.pop() * scale))


async def measure(path, basis, service, filters, usage, desc, begin, scale, instance=None):
    """(path, rate, None) for a row measured in the target Region, else (path, None, why).

    Another Region: the row's query must also reproduce `basis` in us-east-1, or the row is `self_check_failed`.
    A us-east-1 target: the query must find exactly one live price within LIVE_RATIO_MIN to LIVE_RATIO_MAX times
    `basis`. A price within TOLERANCE of `basis` is the cached rate (rounding, not a move); any other price is the rate
    and is also recorded in `price_changes`, so every row whose rate differs from the pricing file's is named.
    """
    try:
        products = await products_for(service, filters)
    except Exception as error:
        return path, None, "lookup_failed: " + (type(error).__name__ + " " + str(error))[:160]
    b_status, b_value = select(products[BASIS_REGION], usage, desc, begin, scale, instance)
    if TARGET_REGION == BASIS_REGION and b_status == "ok":
        # No second Region to hold the query against: take the one live price when it is near the pricing file's, and list it when it moved.
        if b_value != basis and not (basis > 0 and LIVE_RATIO_MIN <= b_value / basis <= LIVE_RATIO_MAX):
            return path, None, "self_check_failed: the query returned %s in %s, outside %s to %s times the pricing file's %s" % (b_value, BASIS_REGION, LIVE_RATIO_MIN, LIVE_RATIO_MAX, basis)
        if abs(b_value - basis) <= max(1e-9, TOLERANCE * abs(basis)):
            return path, basis, None  # rounding noise (a monthly rate rounded from an hourly one): the cached rate stands, so no row goes unlisted
        price_changes[path] = {"live": b_value, "cached": basis}
        return path, b_value, None
    if b_status != "ok" or abs(b_value - basis) > max(1e-9, TOLERANCE * abs(basis)):
        return path, None, "self_check_failed: the query returned %s in %s and the pricing file has %s" % (b_value, BASIS_REGION, basis)
    t_status, t_value = select(products[TARGET_REGION], usage, desc, begin, scale, instance)
    if t_status != "ok":
        return path, None, "no_price_row" if t_status == "none" else "ambiguous"
    return path, t_value, None


price_changes = {}
jobs = []
for path, q in SINGLES.items():
    jobs.append(measure(path, q["basis"], q["service"], q.get("filters", {}), q["usage"], q.get("desc"), q.get("begin", "0"), q.get("scale", 1.0)))
for table, spec in TABLES.items():
    # One request per table, not per row: a script may make at most 100 API calls. `per_row_request` (EC2) is the
    # exception, because one EC2 page for a whole table is larger than a call may return.
    for name, basis in spec["rows"].items():
        instance = None if spec.get("no_inst_filter") else (name[len(spec["inst_strip"]):] if spec.get("inst_strip") and name.startswith(spec["inst_strip"]) else name)
        usage_name = name[len(spec["strip"]):] if spec.get("strip") and name.startswith(spec["strip"]) else name
        filters = dict(spec.get("filters", {}))
        if spec.get("per_row_request"):
            filters["instanceType"] = instance
        jobs.append(measure(table + "." + name, basis, spec["service"], filters, spec["usage"].replace("{x}", re.escape(usage_name)),
                            None, "0", spec.get("scale", 1.0), instance))
measured = await asyncio.gather(*jobs)

rates, unresolved = {}, {}
for path, rate, why in measured:
    if why:
        unresolved[path] = why
    else:
        rates[path] = rate
failed = sorted(why for why in unresolved.values() if why.startswith("lookup_failed: "))
if failed or not rates:
    # A request that failed (no permission, credentials that expired mid-run, throttling that outlasted the retries)
    # or a run that measured nothing is not a measurement. The caller records it as unavailable and offers again.
    result = {
        "status": "lookup_failed",
        "region": TARGET_REGION,
        "basis_region": BASIS_REGION,
        "rows_total": len(measured),
        "rows_measured": len(rates),
        "rows_failed": len(failed),
        "error": failed[0][len("lookup_failed: "):] if failed else "no row has a price in " + TARGET_REGION + "; check the Region code",
    }
else:
    result = {
        "status": "measured",
        "region": TARGET_REGION,
        "basis_region": BASIS_REGION,
        "measured_on": datetime.date.today().isoformat(),
        "source": "AWS Price List API (GetProducts) through the AWS MCP Server",
        "rows_total": len(measured),
        "rates": dict(sorted(rates.items())),
        "unresolved": dict(sorted(unresolved.items())),
    }
    if price_changes:
        result["price_changes"] = dict(sorted(price_changes.items()))
result
'''

HEADER = '''# region-rates-lookup.py: measure the pricing file's rows in one target Region, on the AWS Price List API.
#
# GENERATED by tools/region-price-rows.py --write-lookup. Do not edit this file: change the tool and regenerate.
#
# HOW TO RUN IT: pass this whole file as the `code` argument of the AWS MCP Server tool `aws___run_script`,
# unchanged except for the TARGET_REGION line below. The user must be signed in to AWS (see region-rates.md).
# It only reads public prices (pricing:GetProducts); it reads nothing from the account and changes nothing.
#
# WHAT IT RETURNS: {"status": "measured", "region", "basis_region", "measured_on", "source", "rows_total",
# "rates": {path: rate}, "unresolved": {path: why}}. `rates` is keyed by the pricing file's own dotted paths.
# For another Region, a row is in `rates` only when its query also reproduced the pricing file's us-east-1 rate
# (carried below as `basis`), so a wrong query or an altered script gives an unresolved row.
# For a us-east-1 target there is no second Region to hold the query against. A row is in `rates` at its live price when
# the query finds exactly one price and it is within LIVE_RATIO_MIN to LIVE_RATIO_MAX times `basis`; a price outside that
# band is "self_check_failed". A live price within TOLERANCE of `basis` is rounding and the rate stays `basis`; any other
# live price is the rate and is also listed under "price_changes": {path: {"live": price, "cached": price}}, present only
# when one moved, so every row priced differently from the pricing file is named. A wrong product inside the band is not caught.
# `unresolved` reasons: "no_price_row" (the Region has no Price List row for it: often an instance class the Region
# does not offer), "ambiguous", "self_check_failed: ...".
# When any request failed, or no row was measured, it returns {"status": "lookup_failed", "region", "basis_region",
# "rows_total", "rows_measured", "rows_failed", "error"} instead: that is not a measurement, and no rate is returned.
TARGET_REGION = "@@PLACEHOLDER@@"
BASIS_REGION = "us-east-1"
TOLERANCE = @@TOLERANCE@@
LIVE_RATIO_MIN, LIVE_RATIO_MAX = @@LIVE_RATIO@@
SINGLES = json.loads(r"""@@SINGLES@@""")
TABLES = json.loads(r"""@@TABLES@@""")
'''


def _compact(spec: dict, defaults: dict) -> dict:
    return {k: v for k, v in spec.items() if defaults.get(k, object()) != v}


def render_lookup(pricing: dict) -> str:
    """The lookup script: the catalog above plus each row's us-east-1 rate from the pricing file, then RUNTIME."""
    single_defaults = {"desc": None, "begin": "0", "scale": 1.0, "filters": {}}
    singles = {path: {"basis": _node(pricing, path), **_compact(q, single_defaults)} for path, q in SINGLES.items()}
    table_defaults = {"scale": 1.0, "filters": {}}
    tables = {table: {**_compact(spec, table_defaults), "rows": table_rows(pricing, table)} for table, spec in TABLES.items()}
    for blob in (singles, tables):
        text = json.dumps(blob)
        assert '"""' not in text and not text.endswith('"'), "the data would end the raw string it is embedded in"
    header = HEADER
    for token, value in (("@@PLACEHOLDER@@", PLACEHOLDER), ("@@TOLERANCE@@", str(TOLERANCE)),
                         ("@@LIVE_RATIO@@", f"{LIVE_RATIO_MIN}, {LIVE_RATIO_MAX}"),
                         ("@@SINGLES@@", json.dumps(singles)), ("@@TABLES@@", json.dumps(tables))):
        assert header.count(token) == 1, token
        header = header.replace(token, value)
    return header + RUNTIME


# --------------------------------------------------------------------------- measuring from a shell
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


def select(products: list[dict], usage: str, desc: str | None, begin: str, scale: float, instance: str | None = None) -> tuple[str, float | None]:
    """('ok', value) when exactly one distinct price is selected, else ('none'|'ambiguous', None). The lookup script
    carries the same function; the test runs both on the same products."""
    usage_rx = re.compile(PFX + "(?:" + usage + ")$")
    desc_rx = re.compile(desc) if desc else None
    prices: set[float] = set()
    for product in products:
        attrs = product["product"]["attributes"]
        if not usage_rx.search(attrs.get("usagetype", "")):
            continue
        if desc_rx and not desc_rx.search(attrs.get("groupDescription", "")):
            continue
        if instance and attrs.get("instanceType") != instance:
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
    instance, usage_name = _row_names(spec, name)
    filters = dict(spec["filters"])
    if instance:
        filters["instanceType"] = instance  # from a shell there is no call limit, so every row narrows its own request
    return select(get_products(spec["service"], region, filters), spec["usage"].replace("{x}", re.escape(usage_name)), None, "0", spec["scale"], instance)


def measure_region(region: str, pricing: dict) -> dict[str, Any]:
    """{'rates': {path: rate}, 'unresolved': {path: 'none' | 'ambiguous'}}."""
    rates: dict[str, float] = {}
    unresolved: dict[str, str] = {}

    def one(path: str):
        for table in TABLES:
            if path.startswith(table + "."):
                return path, measure_table_row(table, path[len(table) + 1:], region)
        return path, measure_single(path, region)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for path, (status, value) in pool.map(one, pricing_paths(pricing)):
            if status == "ok":
                rates[path] = value
            else:
                unresolved[path] = status
    return {"rates": dict(sorted(rates.items())), "unresolved": dict(sorted(unresolved.items()))}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write-lookup", action="store_true", help="regenerate skills/shared/pricing/region-rates-lookup.py")
    ap.add_argument("--check-lookup", action="store_true", help="exit 1 when that file is not what this tool renders")
    ap.add_argument("--regions", nargs="*", default=[], help="measure these Regions from a shell and print JSON")
    args = ap.parse_args()
    pricing = json.loads(PRICING.read_text(encoding="utf-8"))
    if args.write_lookup or args.check_lookup:
        text = render_lookup(pricing)
        if args.write_lookup:
            LOOKUP.write_text(text, encoding="utf-8")
            print(f"wrote {LOOKUP.relative_to(PLUGIN_ROOT)} ({len(text):,} characters, {len(planned_requests(pricing))} requests)")
            return 0
        if not LOOKUP.is_file() or LOOKUP.read_text(encoding="utf-8") != text:
            print(f"{LOOKUP.relative_to(PLUGIN_ROOT)} is out of date: run tools/region-price-rows.py --write-lookup, then tools/sync-vendored.py", file=sys.stderr)
            return 1
        return 0
    if not args.regions:
        ap.error("give --write-lookup, --check-lookup or --regions")
    result: dict[str, Any] = {}
    for region in args.regions:
        result[region] = measure_region(region, pricing)
        print(f"{region}: {len(result[region]['rates'])} rows, {len(result[region]['unresolved'])} unresolved", file=sys.stderr, flush=True)
    json.dump(result, sys.stdout, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
