#!/usr/bin/env python3
"""region_availability.py — the reference derivation behind region-availability.json.

The skills are markdown an agent follows, so the agent derives each service's status from the
raw `get_regional_availability` answers by the rules in
`skills/shared/region/region-availability.md`. This module is the same rules as code. It is not
run during a migration; `tests/test_region_availability.py` uses it to recompute every count,
status, reason and verdict in the committed fixtures from their raw `signals`, so a row that
says `available` on evidence that does not support it fails a test instead of reaching a user.

Why the rules are not "any available means available":

  * A `cfn` signal says the CloudFormation resource type exists. It returned `isAvailableIn` in
    every Region tried, including ap-southeast-6 where the product "Amazon DocumentDB" is
    `isBeingPlannedIn`. It is recorded, never sufficient.
  * A `product` signal is the only one that can say no. `Not Found` is not a no: AWS Fargate
    returns it in ap-southeast-1. It means this granularity has no row for the name.
  * Sibling product names for one service can disagree. That is `unverified`
    (`conflicting_signals`), not a block and not a pass: a person resolves it.

Stdlib only.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
CATALOG = PLUGIN_ROOT / "skills" / "shared" / "region" / "region-availability-catalog.json"

AVAILABLE = "isAvailableIn"
NEGATIVE = frozenset({"isNotAvailableIn", "isPlannedIn", "isBeingPlannedIn", "isNotExpandingIn"})
NO_ANSWER = "Not Found"


def load_catalog() -> dict[str, Any]:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def resolve(aws_service: str, catalog: dict[str, Any]) -> tuple[str, str | None]:
    """Return (kind, catalog_key) for a design `aws_service` string.

    kind is one of "row" (a catalog row), "regionless", "excluded" or "unknown". Matching is exact
    and case-sensitive on the listed aliases: a spelling the catalog does not list is "unknown",
    which the derivation reports as `no_catalog_row` instead of guessing.
    """
    for key, row in catalog["services"].items():
        if aws_service in row["aliases"]:
            return "row", key
    if aws_service in catalog["regionless"]["aliases"]:
        return "regionless", None
    if aws_service in catalog["excluded"]["aliases"]:
        return "excluded", None
    return "unknown", None


def counts(signals: list[dict[str, Any]]) -> tuple[int, int, int]:
    """(product_available, product_negative, weak_available) from raw signals."""
    pa = sum(1 for s in signals if s["granularity"] == "product" and s["raw_status"] == AVAILABLE)
    pn = sum(1 for s in signals if s["granularity"] == "product" and s["raw_status"] in NEGATIVE)
    wa = sum(1 for s in signals if s["granularity"] == "cfn" and s["raw_status"] == AVAILABLE)
    return pa, pn, wa


def derive_service(signals: list[dict[str, Any]]) -> tuple[str, str]:
    """(status, reason) for a service that has a catalog row and a lookup that ran."""
    pa, pn, wa = counts(signals)
    if pa and pn:
        return "unverified", "conflicting_signals"
    if pa:
        return "available", "product_available"
    if pn:
        return "blocked", "product_negative"
    if wa:
        return "unverified", "only_weak_signals"
    return "unverified", "no_answer"


def derive_verdict(statuses: list[str]) -> str:
    if "blocked" in statuses:
        return "blocked"
    if "unverified" in statuses:
        return "unverified"
    return "ok"


def recompute(artifact: dict[str, Any], catalog: dict[str, Any] | None = None) -> list[str]:
    """Return every disagreement between a region-availability.json and its own signals."""
    catalog = catalog or load_catalog()
    errors: list[str] = []
    statuses: list[str] = []
    blocked: list[str] = []
    unverified: list[str] = []
    for row in artifact["services"]:
        name = row["aws_service"]
        kind, key = resolve(name, catalog)
        pa, pn, wa = counts(row["signals"])
        if (row["product_available"], row["product_negative"], row["weak_available"]) != (pa, pn, wa):
            errors.append(f"{name}: counts {(row['product_available'], row['product_negative'], row['weak_available'])} != signals {(pa, pn, wa)}")
        if kind == "regionless":
            expected = ("not_applicable", "regionless")
        elif kind in ("unknown", "excluded"):
            expected = ("unverified", "no_catalog_row")
        elif artifact["source"] == "unavailable":
            expected = ("unverified", "mcp_unavailable")
        else:
            expected = derive_service(row["signals"])
        if (row["status"], row["reason"]) != expected:
            errors.append(f"{name}: status/reason {(row['status'], row['reason'])} != derived {expected}")
        if kind == "row":
            allowed = {("product", n) for n in catalog["services"][key]["product"]} | {("cfn", n) for n in catalog["services"][key]["cfn"]}
            for s in row["signals"]:
                if (s["granularity"], s["name"]) not in allowed:
                    errors.append(f"{name}: signal {s['granularity']}:{s['name']} is not a catalog name for {key}")
        elif row["signals"]:
            errors.append(f"{name}: has signals but no catalog row ({kind})")
        statuses.append(row["status"])
        if row["status"] == "blocked":
            blocked.append(name)
        if row["status"] == "unverified":
            unverified.append(name)
    if artifact["region_verdict"] != derive_verdict(statuses):
        errors.append(f"verdict {artifact['region_verdict']} != derived {derive_verdict(statuses)}")
    if sorted(artifact.get("blocked_services", [])) != sorted(blocked):
        errors.append(f"blocked_services {artifact.get('blocked_services')} != {blocked}")
    if sorted(artifact.get("unverified_services", [])) != sorted(unverified):
        errors.append(f"unverified_services {artifact.get('unverified_services')} != {unverified}")
    return errors


if __name__ == "__main__":  # pragma: no cover
    import sys

    problems = recompute(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    print("\n".join(problems) if problems else "OK")
    sys.exit(1 if problems else 0)
