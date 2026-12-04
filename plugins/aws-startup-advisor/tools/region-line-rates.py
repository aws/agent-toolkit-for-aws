#!/usr/bin/env python3
"""region-line-rates.py — measure per-line us-east-1 vs target-Region rates for the pricing file.

WHY: `region_multipliers.factors` in `skills/shared/pricing/aws-infra-pricing.json` are family
factors measured on a small basket of hourly instance rates (Fargate vCPU-hour, t3.medium,
RDS db.t4g.medium Multi-AZ, a cache node, NAT and ALB hours). Step 0c applies a family factor to
every line of its family, including lines the basket never measured: RDS and Aurora storage,
Aurora I/O, NAT per GB, EBS gp3, S3 storage. Measured for Singapore these ratios are 1.20, 1.10,
1.10, 1.31, 1.20 and 1.09 against a database factor of 1.57 and a networking factor of 1.22, so
the borrowed factor overstates some lines and understates others. This tool measures each such
line directly so `region_multipliers.line_factors` is derived data, not a judgment.

It calls the AWS Price List API through `aws pricing get-products` (credentials needed; the
Pricing API is served from us-east-1). CI never runs it: the committed `_line_evidence` rows are
its output, and `tests/test_region_line_factors.py` recomputes the factors from those rows.

Usage:
    python3 tools/region-line-rates.py                      # all Regions in the factor table, JSON to stdout
    python3 tools/region-line-rates.py --regions ap-southeast-1 us-east-1
    python3 tools/region-line-rates.py --update             # measure, then rewrite lines, line_factors and _line_evidence
    python3 tools/region-line-rates.py --from run.json --update   # reuse a saved run

Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PRICING = PLUGIN_ROOT / "skills" / "shared" / "pricing" / "aws-infra-pricing.json"
BASIS = "us-east-1"

# line id -> (service code, TERM_MATCH filters, usagetype regex, volumeType/extra match)
# Each line is one measured rate. `pricing_keys` are the pricing-file keys the estimator prices from it.
LINES: dict[str, dict] = {
    "ebs_gp3": {
        "pricing_keys": ["ebs.gp3_per_gb_month"],
        "service": "AmazonEC2",
        "filters": {"productFamily": "Storage", "volumeApiName": "gp3"},
        "usagetype": r"^(?:[A-Z0-9]+-)?EBS:VolumeUsage\.gp3$",
    },
    "rds_postgresql_storage": {
        "pricing_keys": ["rds_postgresql.storage_per_gb_month"],
        "service": "AmazonRDS",
        "filters": {
            "productFamily": "Database Storage",
            "databaseEngine": "PostgreSQL",
            "deploymentOption": "Multi-AZ",
            "volumeType": "General Purpose-GP3",
        },
        "usagetype": r"^(?:[A-Z0-9]+-)?RDS:Multi-AZ-GP3-Storage$",
    },
    "aurora_postgresql_storage": {
        "pricing_keys": ["aurora_postgresql.storage_per_gb_month"],
        "service": "AmazonRDS",
        "filters": {"productFamily": "Database Storage", "databaseEngine": "Aurora PostgreSQL"},
        "usagetype": r"^(?:[A-Z0-9]+-)?Aurora:StorageUsage$",
    },
    "aurora_postgresql_io": {
        "pricing_keys": ["aurora_postgresql.io_per_million"],
        "service": "AmazonRDS",
        "filters": {"productFamily": "System Operation", "databaseEngine": "Aurora PostgreSQL"},
        "usagetype": r"^(?:[A-Z0-9]+-)?Aurora:StorageIOUsage$",
        "per_million": True,
    },
    "nat_gateway_per_gb": {
        "pricing_keys": ["nat_gateway.per_gb_processed"],
        "service": "AmazonEC2",
        "filters": {"productFamily": "NAT Gateway"},
        "usagetype": r"^(?:[A-Z0-9]+-)?NatGateway-Bytes$",
    },
    "s3_standard_storage": {
        # monthly_baseline_est is "~50GB + light requests" with storage_per_gb_month as its rate basis, so it scales with the rate
        "pricing_keys": ["fast_path_services.s3.storage_per_gb_month", "fast_path_services.s3.monthly_baseline_est"],
        "service": "AmazonS3",
        "filters": {"productFamily": "Storage", "volumeType": "Standard"},
        "usagetype": r"^(?:[A-Z0-9]+-)?TimedStorage-ByteHrs$",
        "first_tier": True,
    },
}


def get_products(service: str, region: str, filters: dict[str, str]) -> list[dict]:
    """Run `aws pricing get-products` for one Region and return the decoded products."""
    args = [
        "aws", "pricing", "get-products", "--service-code", service, "--region", "us-east-1",
        "--max-results", "100", "--output", "json",
        "--filters", f"Type=TERM_MATCH,Field=regionCode,Value={region}",
    ]
    for field, value in filters.items():
        args += [f"Type=TERM_MATCH,Field={field},Value={value}"]
    out: list[dict] = []
    token = None
    while True:
        cmd = list(args) + (["--starting-token", token] if token else [])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            raise RuntimeError(f"{' '.join(cmd[:6])} failed for {region}: {proc.stderr.strip()[:300]}")
        page = json.loads(proc.stdout)
        out.extend(json.loads(item) for item in page.get("PriceList", []))
        token = page.get("NextToken")
        if not token:
            return out


def _usd(product: dict, first_tier: bool) -> float:
    terms = product["terms"]["OnDemand"]
    dims = [d for term in terms.values() for d in term["priceDimensions"].values()]
    if first_tier:
        dims = [d for d in dims if d.get("beginRange") == "0"]
    prices = {float(d["pricePerUnit"]["USD"]) for d in dims}
    if len(prices) != 1:
        raise RuntimeError(f"expected one price, got {sorted(prices)}")
    return prices.pop()


def measure(region: str, line: str) -> float:
    spec = LINES[line]
    pattern = re.compile(spec["usagetype"])
    matches = [
        p for p in get_products(spec["service"], region, spec["filters"])
        if pattern.match(p["product"]["attributes"].get("usagetype", ""))
    ]
    if len(matches) != 1:
        usage = sorted(p["product"]["attributes"].get("usagetype", "?") for p in matches)
        raise RuntimeError(f"{line} in {region}: expected one product, got {len(matches)} {usage}")
    price = _usd(matches[0], bool(spec.get("first_tier")))
    # The pricing file states I/O per million requests; the API states it per request.
    return round(price * 1_000_000, 6) if spec.get("per_million") else price


def factor_regions() -> list[str]:
    data = json.loads(PRICING.read_text(encoding="utf-8"))
    return list(data["region_multipliers"]["factors"])


def incomplete(evidence: dict, regions: list[str]) -> list[str]:
    """What stops a run that does not match the factor table from replacing line_factors: a Region or line missing,
    or a Region or line the table and the catalog do not have (which would leave line_factors and factors disagreeing)."""
    problems = []
    expected = [BASIS] + [r for r in regions if r != BASIS]
    missing = [r for r in expected if r not in evidence]
    if missing:
        problems.append("no evidence for " + ", ".join(missing))
    extra = [r for r in evidence if r not in expected]
    if extra:
        problems.append("evidence for Regions outside region_multipliers.factors: " + ", ".join(extra))
    for region, rows in evidence.items():
        absent = [line for line in LINES if line not in rows]
        if absent:
            problems.append(f"{region} lacks " + ", ".join(absent))
        unknown = [line for line in rows if line not in LINES]
        if unknown:
            problems.append(f"{region} has lines the catalog does not define: " + ", ".join(unknown))
    return problems


def _inline(mapping: dict) -> str:
    """One object on one line, the way the pricing file writes its per-Region rows."""
    return json.dumps(mapping, ensure_ascii=False)


def _block(name: str, rows: dict) -> str:
    lines = [f'    "{name}": {{']
    items = list(rows.items())
    for i, (key, value) in enumerate(items):
        comma = "," if i < len(items) - 1 else ""
        body = _inline(value) if isinstance(value, dict) else json.dumps(value, ensure_ascii=False)  # lists render inline
        lines.append(f"      {json.dumps(key)}: {body}{comma}")
    lines.append("    }")
    return "\n".join(lines)


MARKERS = ('    "lines": {', '    "line_factors": {', '    "_line_evidence": {')
TAIL = "\n  }\n}\n"  # closes region_multipliers and the file; the line before it closes _evidence or our last block


def splice(raw: str, evidence: dict[str, dict[str, float]]) -> str:
    """Return the pricing file text with lines, line_factors and _line_evidence rewritten.

    The file keeps compact per-Region rows and unescaped dashes, so it is edited as text:
    a JSON round-trip would reformat about 300 unrelated lines. region_multipliers must be the
    last top-level key, which is how the file is written.
    """
    # Check the layout BEFORE cutting: with the blocks present mid-file, cutting first would
    # delete any key that follows region_multipliers and then pass the check on what is left.
    if not raw.endswith("    }" + TAIL):
        raise RuntimeError("region_multipliers is no longer the last key of the pricing file; update splice()")
    cut = min((raw.index("," + chr(10) + m) for m in MARKERS if ("," + chr(10) + m) in raw), default=None)
    if cut is not None:
        raw = raw[:cut] + TAIL
    base = evidence[BASIS]
    lines = {line: list(spec["pricing_keys"]) for line, spec in LINES.items()}
    factors = {
        region: {line: round(rates[line] / base[line], 2) for line in LINES} for region, rates in evidence.items()
    }
    add = ",\n".join([_block("lines", lines), _block("line_factors", factors), _block("_line_evidence", evidence)])
    return raw[: -len(TAIL)] + ",\n" + add + TAIL


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--regions", nargs="*", help="Regions to measure (default: every Region in region_multipliers.factors)")
    ap.add_argument("--from", dest="source", help="read a previous run's JSON instead of calling the Price List API")
    ap.add_argument("--update", action="store_true", help="rewrite lines, line_factors and _line_evidence in the pricing file")
    args = ap.parse_args()

    if args.source:
        evidence = json.loads(Path(args.source).read_text(encoding="utf-8"))
    else:
        regions = args.regions or factor_regions()
        if BASIS not in regions:
            regions = [BASIS] + regions
        evidence = {}
        for region in regions:
            evidence[region] = {line: measure(region, line) for line in LINES}
            print(f"measured {region}", file=sys.stderr)

    if not args.update:
        print(json.dumps(evidence, indent=2))
        return 0

    problems = incomplete(evidence, factor_regions())
    if problems:
        raise SystemExit("refusing to update: " + "; ".join(problems) + " (measure every Region in region_multipliers.factors, or do not use --update)")
    PRICING.write_text(splice(PRICING.read_text(encoding="utf-8"), evidence), encoding="utf-8")
    print(f"updated {PRICING}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
