"""Read the endpoint quota headroom of the account before a deployment creates an endpoint.

For "does the account's quota cover this endpoint?" (references/endpoint-quota.md).

Usage:
    python3 model-deployment/scripts/check_endpoint_quota.py --region <region> \
        --instance-types <type>[,<type>...] [--instance-count <n>]

Give the instance types the endpoint can run on: the chosen type first, then its fallback instance
types. The script is read-only. In the region it calls:

  * Service Quotas: `list-service-quotas`, then `list-aws-default-service-quotas` for a quota the
    first listing does not name. It reads each type's `<instance-type> for endpoint usage` quota and
    the account's `Number of instances across active endpoints` quota.
  * SageMaker: `list-endpoints`, `describe-endpoint` and `describe-endpoint-config`, to count the
    instances that the account's endpoints hold, for each instance type and in total.
  * CloudWatch `get-metric-data`, only when the endpoint count failed (an error, or the deadline
    USAGE_DEADLINE passed before the read of an endpoint): the usage metric that each quota names
    (`AWS/Usage`, `ResourceCount`).

Prints one JSON object:

  * `instance_count`: the instances asked for.
  * `instance_types`: one row for each type, in the order given, with `instance_type`,
    `quota_name`, `quota_code`, `quota`, `in_use`, `headroom` (`quota` minus `in_use`, never less
    than 0) and `fits` (the headroom covers --instance-count). A row that does not fit also has
    `increase_to`, the lowest quota value that fits (with a null `in_use`, the lowest it can be).
  * `account_total`: the same fields, without `instance_type`, for the instances across all the
    account's endpoints.
  * `all_fit`: true only when `fits` is true on every row and on `account_total`.
  * `usage`: where `in_use` came from. `source` is `endpoints` (a count of the live endpoints),
    `usage_metric` (from CloudWatch, whose newest datapoint can be more than an hour old, with its
    time in `as_of`), or null (no source gave it). `detail` says why the script could not read the
    endpoints or the metric.

A value that the script could not read is null, never 0. With a null `quota`, `fits` is null. With
a null `in_use`, `fits` is false when the quota alone is less than --instance-count, else null. A
row with a null `quota` has `detail`: the AWS error code and the start of its message, or that
Service Quotas lists no such quota.

`in_use` counts the instances of every endpoint that is not Failed or OutOfService, shadow variants
included. For a variant with instance pools it is each pool's current count. Instances the variant
still waits for count on its first pool.

A quota is permission to launch instances, not capacity. A type that fits can still fail with
InsufficientInstanceCapacity.

Exits 0 whenever it printed a result, 2 on bad arguments.
"""

import argparse
import collections
import json
import os
import sys
import time
from typing import Any, NamedTuple, Optional

# Isolated mode (`python3 -I`) keeps the directory of the script off the module path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import quota_headroom as headroom  # noqa: E402

ENDPOINT_QUOTA_SUFFIX = " for endpoint usage"
TOTAL_QUOTA_NAME = "Number of instances across active endpoints"
ENDPOINT_PAGE_SIZE = 100
# An endpoint in one of these statuses holds no instance.
IDLE_ENDPOINT_STATUSES = ("Failed", "OutOfService")
LAST_POOL_PRIORITY = float("inf")  # the sort key of a pool with no declared priority


class UnreadableVariantError(Exception):
    """A variant holds instances, and the response names no instance type for them."""


class EndpointCount(NamedTuple):
    """One count of the instances that the account's endpoints hold."""

    instances: Optional[collections.Counter]  # by instance type. None: the count failed.
    detail: Optional[str]  # why the count failed


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--region", required=True, type=headroom.region_name)
    parser.add_argument(
        "--instance-types",
        required=True,
        type=headroom.instance_type_list,
        help="the chosen instance type, then its fallback instance types",
    )
    parser.add_argument("--instance-count", type=int, default=1)
    return parser


def endpoint_quota_name(instance_type):
    return instance_type + ENDPOINT_QUOTA_SUFFIX


def _is_missing_endpoint(error):
    fields = (getattr(error, "response", None) or {}).get("Error", {})
    return fields.get("Code") == "ValidationException" and "Could not find" in (
        fields.get("Message") or ""
    )


def _pool_priority(pool):
    """The sort key of an instance pool: its declared `Priority` (1 is first), and last with none."""
    priority = pool.get("Priority")
    return LAST_POOL_PRIORITY if priority is None else priority


def _pool_instances(pools, variant_count):
    """The instances of a variant with instance pools, by instance type.

    The instances the variant still waits for count on its first pool: SageMaker provisions from the
    highest-priority pool first, and the response does not promise the pools in priority order.
    """
    counts = collections.Counter(
        {pool["InstanceType"]: pool.get("CurrentInstanceCount") or 0 for pool in pools}
    )
    pending = variant_count - sum(counts.values())
    if pending > 0:
        first_pool = min(pools, key=_pool_priority)
        counts[first_pool["InstanceType"]] += pending
    return counts


def _variants(description):
    return (description.get("ProductionVariants") or []) + (
        description.get("ShadowProductionVariants") or []
    )


def _configured_type(variant):
    """The instance type a configured variant starts on: its own, else its first instance pool's."""
    pools = sorted(variant.get("InstancePools") or [], key=_pool_priority)
    return variant.get("InstanceType") or (pools[0]["InstanceType"] if pools else None)


def _typed_instances(instance_type, count):
    """A variant's instances on its instance type.

    Raises UnreadableVariantError for instances with no instance type. A boto3 release that does not
    know instance pools drops them from the response. A count without them reads as headroom.
    """
    if not count:
        return collections.Counter()
    if not instance_type:
        raise UnreadableVariantError(
            "a variant holds instances, and the response names no instance type for them"
        )
    return collections.Counter({instance_type: count})


def _prioritized(pools, variant):
    """The summary's pools, each with the `Priority` its configured pool declares (the summary carries none)."""
    priorities = {
        pool["InstanceType"]: pool.get("Priority") for pool in variant.get("InstancePools") or []
    }
    return [{**pool, "Priority": priorities.get(pool["InstanceType"])} for pool in pools]


def _described_endpoint(sagemaker, endpoint_name):
    """The description of an endpoint, or None for an endpoint deleted after the listing."""
    try:
        return sagemaker.describe_endpoint(EndpointName=endpoint_name)
    except (
        Exception
    ) as error:  # noqa: BLE001 - the count skips only an endpoint deleted after the listing
        if _is_missing_endpoint(error):
            return None
        raise


def _endpoint_instances(sagemaker, endpoint_name):
    """The instances one endpoint holds, by instance type.

    A live endpoint whose endpoint configuration is gone raises the AWS error. Its instance type is
    then unknown, and a count without it reads as headroom.
    """
    endpoint = _described_endpoint(sagemaker, endpoint_name)
    if endpoint is None:
        return collections.Counter()
    config = sagemaker.describe_endpoint_config(EndpointConfigName=endpoint["EndpointConfigName"])
    configured = {variant.get("VariantName"): variant for variant in _variants(config)}
    summaries = _variants(endpoint)
    counts: collections.Counter[Any] = collections.Counter()
    if not summaries:
        # No variant is up yet: the endpoint asks for what its configuration names.
        for variant in configured.values():
            counts.update(
                _typed_instances(
                    _configured_type(variant), variant.get("InitialInstanceCount") or 0
                )
            )
        return counts
    for summary in summaries:
        variant_count = max(
            summary.get("CurrentInstanceCount") or 0, summary.get("DesiredInstanceCount") or 0
        )
        variant = configured.get(summary.get("VariantName"), {})
        pools = _prioritized(summary.get("InstancePools") or [], variant)
        if pools:
            counts.update(_pool_instances(pools, variant_count))
            continue
        counts.update(_typed_instances(_configured_type(variant), variant_count))
    return counts


def count_endpoint_instances(sagemaker, deadline):
    """The instances that the account's endpoints hold, by instance type.

    Raises `headroom.UsageTimeoutError` once `deadline` (a time.monotonic() value) passes, and the
    AWS error of a call that failed: a partial count reads as headroom that the account does not have.
    """
    counts: collections.Counter[Any] = collections.Counter()
    pages = sagemaker.get_paginator("list_endpoints").paginate(
        PaginationConfig={"PageSize": ENDPOINT_PAGE_SIZE}
    )
    for page in pages:
        for endpoint in page.get("Endpoints", []):
            if endpoint.get("EndpointStatus") in IDLE_ENDPOINT_STATUSES:
                continue
            if time.monotonic() > deadline:
                raise headroom.UsageTimeoutError(
                    "the deadline passed before the read of each endpoint"
                )
            counts.update(_endpoint_instances(sagemaker, endpoint["EndpointName"]))
    return counts


def count_endpoints(client_for):
    """One count of the endpoints' instances, with the reason when it failed."""
    try:
        counts = count_endpoint_instances(
            client_for("sagemaker"), time.monotonic() + headroom.USAGE_DEADLINE
        )
    except Exception as error:  # noqa: BLE001 - the usage metric is the second source
        return EndpointCount(None, f"endpoints: {headroom.error_detail(error)}")
    return EndpointCount(counts, None)


def endpoint_usage(count, names):
    """The usage of the quotas of `names` from one count of the endpoints."""
    if count.instances is None:
        return headroom.Usage({}, None, None, count.detail)
    held = count.instances
    in_use = {
        quota_name: held.get(instance_type, 0)
        for instance_type, quota_name in names.by_type.items()
    }
    in_use[names.total] = sum(held.values())
    return headroom.Usage(in_use, headroom.UsageSource.ENDPOINTS, None, None)


def count_usage(client_for, names):
    """The usage counted from the endpoints, or the reason that the count failed."""
    return endpoint_usage(count_endpoints(client_for), names)


def run(args, client_for):
    by_type = {
        instance_type: endpoint_quota_name(instance_type) for instance_type in args.instance_types
    }
    names = headroom.QuotaNames(by_type, TOTAL_QUOTA_NAME)
    quota_read, usages = headroom.read_quotas_and_usage(
        client_for, [headroom.UsageGroup(names, count_usage)], ()
    )
    usage = usages[0]
    rows = headroom.type_rows(names, quota_read, usage, args.instance_count)
    total = headroom.headroom_row(TOTAL_QUOTA_NAME, quota_read, usage, args.instance_count)
    return {
        "region": args.region,
        "instance_count": args.instance_count,
        "instance_types": rows,
        "account_total": total,
        "all_fit": all(row["fits"] is True for row in [*rows, total]),
        "usage": headroom.usage_summary(usage),
    }


def main(argv=None, client_for=None):
    args = build_parser().parse_args(argv)
    if args.instance_count < 1:
        print("--instance-count must be at least 1", file=sys.stderr)
        return 2
    if not args.instance_types:
        print("--instance-types must name at least one instance type", file=sys.stderr)
        return 2
    print(json.dumps(run(args, client_for or headroom.default_client_for(args.region)), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
