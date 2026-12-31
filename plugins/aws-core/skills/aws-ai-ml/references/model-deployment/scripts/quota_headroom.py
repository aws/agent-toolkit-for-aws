"""Quota headroom of a SageMaker account: the reads that each quota check of this skill shares.

`check_endpoint_quota.py`, `../../training-jobs/scripts/check_training_quota.py` and
`../../model-evaluation/scripts/check_evaluation_quota.py` import this module. It reads quotas from
Service Quotas, takes a count of what is in use from the calling script, and builds one row for each
quota: `quota_name`, `quota_code`, `quota`, `in_use`, `headroom` (`quota` minus `in_use`, never less
than 0) and `fits`. A row that does not fit also has `increase_to`, the lowest quota value that fits
(with a null `in_use`, the lowest it can be).

When the count of the calling script fails, the usage metric that each quota names (`AWS/Usage`,
`ResourceCount`) is the second source. Its newest datapoint can be more than an hour old.

A value that a script could not read is null, never 0. With a null `quota`, `fits` is null. With a null
`in_use`, `fits` is false when the quota alone is less than the number asked for, else null.

The module imports `boto3`. It makes read-only calls only.
"""

import argparse
import datetime
import enum
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, NamedTuple, Optional

import boto3
from botocore.config import Config

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

APPLIED_QUOTA_LISTING = "list_service_quotas"  # the quotas with a value applied to the account
DEFAULT_QUOTA_LISTING = "list_aws_default_service_quotas"  # the AWS default of each quota
QUOTA_PAGE_SIZE = 100
USAGE_DEADLINE = 25.0  # seconds that a count gets before the script reads the usage metric instead
METRIC_WINDOW = datetime.timedelta(hours=3)
METRIC_PERIOD_SECONDS = 300
METRIC_COMPLETE = (
    "Complete"  # the StatusCode of a CloudWatch result that holds each datapoint of the window
)
METRIC_MAX_PAGES = (
    10  # the datapoints of one window fit in one page: the limit ends a read that gets more
)
DETAIL_MAX = 300


class Quota(NamedTuple):
    code: str
    value: Optional[float]
    usage_metric: Optional[dict]


class QuotaRead(NamedTuple):
    quotas: dict  # quota name -> Quota
    detail: Optional[str]  # the error that stopped a listing before its end


class UsageSource(enum.Enum):
    """Where the instances in use came from."""

    ENDPOINTS = "endpoints"  # a count of the instances of the live endpoints
    TRAINING_JOBS = "training_jobs"  # a count of the instances of the training jobs that run
    RECOMMENDATION_JOBS = "recommendation_jobs"  # a count of the AI recommendation jobs that run
    USAGE_METRIC = "usage_metric"  # the CloudWatch usage metric of each quota, which can lag


class QuotaNames(NamedTuple):
    """The quotas that one count gives the usage of."""

    by_type: dict  # instance type -> the name of its quota
    total: str  # the name of the quota for the sum across the types

    def all(self):
        return [*self.by_type.values(), self.total]


class Usage(NamedTuple):
    in_use: (
        dict  # quota name -> instances. An absent name is a value that the script could not read.
    )
    source: Optional[UsageSource]
    as_of: Optional[str]
    detail: Optional[str]


class UsageGroup(NamedTuple):
    """Quotas, and the count that gives their usage."""

    names: QuotaNames
    count: Callable  # count(client_for, names) returns a Usage with a null source when it fails


class UsageTimeoutError(Exception):
    """The deadline passed before the count ended."""


def region_name(value):
    """The region of a `--region` argument. An empty value is a bad argument: no AWS client takes it."""
    region = value.strip()
    if not region:
        raise argparse.ArgumentTypeError("the region is empty")
    return region


def instance_type_list(value):
    """The instance types of a comma-separated list, each once, in the order given, with the `ml.` prefix."""
    names = [item.strip().lower() for item in value.split(",") if item.strip()]
    return list(dict.fromkeys(name if name.startswith("ml.") else "ml." + name for name in names))


def error_detail(error):
    """The AWS error code and the start of its message."""
    fields = (getattr(error, "response", None) or {}).get("Error", {})
    code = fields.get("Code") or type(error).__name__
    message = fields.get("Message") or str(error)
    return f"{code}: {message}"[:DETAIL_MAX]


def _listed_quotas(client, operation):
    """Each quota of one Service Quotas listing, one page at a time."""
    pages = client.get_paginator(operation).paginate(
        ServiceCode="sagemaker", PaginationConfig={"PageSize": QUOTA_PAGE_SIZE}
    )
    for page in pages:
        yield from page.get("Quotas", [])


def _scan_quota_listing(client, operation, wanted):
    """The wanted quotas that one Service Quotas listing names, and the error that stopped it early."""
    found = {}
    try:
        for quota in _listed_quotas(client, operation):
            name = quota.get("QuotaName")
            if name in wanted and name not in found and quota.get("QuotaCode"):
                found[name] = Quota(
                    quota["QuotaCode"], quota.get("Value"), quota.get("UsageMetric")
                )
            if len(found) == len(wanted):
                break
    except Exception as error:  # noqa: BLE001 - a listing that failed leaves its quotas unknown
        return QuotaRead(found, error_detail(error))
    return QuotaRead(found, None)


def _scan_quota_family(client, operation, selects):
    """Each quota of one full Service Quotas listing whose name `selects` accepts, and the error that stopped it."""
    found = {}
    try:
        for quota in _listed_quotas(client, operation):
            name = quota.get("QuotaName") or ""
            if selects(name) and name not in found and quota.get("QuotaCode"):
                found[name] = Quota(
                    quota["QuotaCode"], quota.get("Value"), quota.get("UsageMetric")
                )
    except Exception as error:  # noqa: BLE001 - a listing that failed leaves its quotas unknown
        return QuotaRead(found, error_detail(error))
    return QuotaRead(found, None)


def read_quotas(client, names):
    """The named quotas: the account's applied value, else the AWS default.

    The function reads the default only for a name that the full applied listing does not hold. A
    listing that stopped early says nothing about the names it did not get to, so they stay unknown:
    a default of 0 must not stand in for an applied quota that the listing did not give.
    """
    applied = _scan_quota_listing(client, APPLIED_QUOTA_LISTING, set(names))
    missing = set(names) - set(applied.quotas)
    if applied.detail or not missing:
        return applied
    defaults = _scan_quota_listing(client, DEFAULT_QUOTA_LISTING, missing)
    return QuotaRead({**applied.quotas, **defaults.quotas}, defaults.detail)


def read_quota_family(client_for, selects):
    """Each quota whose name `selects` accepts: the account's applied value, else the AWS default.

    The applied listing does not say which quotas it lacks, so the function reads the two listings in
    full, at the same time. An applied value wins. After a listing that stopped early, the result has a
    `detail`, and its quotas are not the full family.
    """
    with ThreadPoolExecutor(max_workers=2) as executor:
        listings = [
            executor.submit(_scan_quota_family, client_for("service-quotas"), operation, selects)
            for operation in (APPLIED_QUOTA_LISTING, DEFAULT_QUOTA_LISTING)
        ]
        applied, defaults = (listing.result() for listing in listings)
    return QuotaRead({**defaults.quotas, **applied.quotas}, applied.detail or defaults.detail)


def _metric_query(index, usage_metric):
    dimensions = [
        {"Name": name, "Value": value}
        for name, value in sorted(usage_metric["MetricDimensions"].items())
    ]
    metric = {
        "Namespace": usage_metric["MetricNamespace"],
        "MetricName": usage_metric["MetricName"],
        "Dimensions": dimensions,
    }
    statistic = usage_metric.get("MetricStatisticRecommendation") or "Maximum"
    return {
        "Id": f"usage{index}",
        "ReturnData": True,
        "MetricStat": {"Metric": metric, "Period": METRIC_PERIOD_SECONDS, "Stat": statistic},
    }


def _metric_results(cloudwatch, request):
    """The result of each metric query by its `Id`, from the pages of one `get-metric-data` read.

    The pages come newest datapoint first. A later page can hold more datapoints of a query, and its
    `StatusCode` replaces the one of the page before it. A read that stops at the page limit leaves
    the queries of the pages after it with no `Complete` result.
    """
    results: dict = {}
    token: dict = {}
    for _ in range(METRIC_MAX_PAGES):
        page = cloudwatch.get_metric_data(**request, **token)
        for result in page.get("MetricDataResults", []):
            merged = results.setdefault(result["Id"], {"Values": [], "Timestamps": []})
            merged["Values"].extend(result.get("Values") or [])
            merged["Timestamps"].extend(result.get("Timestamps") or [])
            merged["StatusCode"] = result.get("StatusCode", METRIC_COMPLETE)
        if not page.get("NextToken"):
            break
        token = {"NextToken": page["NextToken"]}
    return results


def read_usage_metrics(cloudwatch, quotas, now):
    """Each quota's usage from the CloudWatch metric it names, with the time of the oldest newest datapoint.

    A quota with no datapoint in the window has nothing in use: the metric has a datapoint only
    while something counts against the quota. A query with no result, or with a result that is not
    `Complete`, leaves its quota unread. The returned usage has no entry for a quota that names no
    usage metric.
    """
    # Read from the metrics of two accounts, for an endpoint instance quota, the serverless job
    # quota and the AI recommendation job quota. Each metric ends a period of use with a datapoint
    # of 0, and has no datapoint after it.
    names = [name for name, quota in sorted(quotas.items()) if quota.usage_metric]
    if not names:
        return Usage({}, None, None, "the quotas name no usage metric")
    queries = [_metric_query(index, quotas[name].usage_metric) for index, name in enumerate(names)]
    request = {
        "MetricDataQueries": queries,
        "StartTime": now - METRIC_WINDOW,
        "EndTime": now,
        "ScanBy": "TimestampDescending",
    }
    results = _metric_results(cloudwatch, request)
    in_use = {}
    newest = []
    for index, name in enumerate(names):
        result = results.get(f"usage{index}")
        if result is None or result["StatusCode"] != METRIC_COMPLETE:
            continue
        in_use[name] = int(result["Values"][0]) if result["Values"] else 0
        newest.extend(result["Timestamps"][:1])
    as_of = min(newest).isoformat() if newest else None
    return Usage(in_use, UsageSource.USAGE_METRIC, as_of, None)


def metric_usage(client_for, quotas, count_detail):
    """The usage from the quotas' CloudWatch metrics, for a failed count. `count_detail` says why it failed."""
    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        metrics = read_usage_metrics(client_for("cloudwatch"), quotas, now)
    except Exception as error:  # noqa: BLE001 - usage unknown: the rows carry null, never 0
        return Usage({}, None, None, f"{count_detail} | usage metric: {error_detail(error)}")
    detail = " | ".join(part for part in (count_detail, metrics.detail) if part)
    return metrics._replace(detail=detail)


def counted_or_metric(client_for, quota_read, counted):
    """The counted usage of some quotas, or their usage metric when the count failed.

    `counted` is the names of the quotas and the usage that the count gave for them.
    """
    names, usage = counted
    if usage.source is not None:
        return usage
    quotas = {name: quota_read.quotas[name] for name in names if name in quota_read.quotas}
    return metric_usage(client_for, quotas, usage.detail)


def read_quotas_and_usage(client_for, groups, other_names):
    """One quota read for the quotas of `groups` and for `other_names`, and the usage of each group.

    The quota listing and the counts are independent reads, so they run at the same time.
    """
    names = [name for group in groups for name in group.names.all()] + list(other_names)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending_quotas = executor.submit(read_quotas, client_for("service-quotas"), names)
        counted = [(group.names.all(), group.count(client_for, group.names)) for group in groups]
        quota_read = pending_quotas.result()
    return quota_read, [counted_or_metric(client_for, quota_read, pair) for pair in counted]


def quota_number(value):
    """A quota value as an integer when it is whole."""
    return int(value) if float(value).is_integer() else value


def headroom_row(quota_name, quota_read, usage, instance_count):
    """One quota's row: its value, the instances in use, the headroom, and whether the request fits."""
    quota = quota_read.quotas.get(quota_name)
    in_use = usage.in_use.get(quota_name)
    row = {
        "quota_name": quota_name,
        "quota_code": quota.code if quota else None,
        "quota": None,
        "in_use": in_use,
        "headroom": None,
        "fits": None,
    }
    if quota is None:
        row["detail"] = quota_read.detail or f"Service Quotas lists no quota named '{quota_name}'"
        return row
    if quota.value is None:
        row["detail"] = f"Service Quotas gives no value for '{quota_name}'"
        return row
    row["quota"] = quota_number(quota.value)
    if in_use is None:
        if quota.value < instance_count:
            row.update(fits=False, increase_to=instance_count)
        return row
    row["headroom"] = quota_number(max(quota.value - in_use, 0))
    row["fits"] = quota.value - in_use >= instance_count
    if not row["fits"]:
        row["increase_to"] = in_use + instance_count
    return row


def type_rows(names, quota_read, usage, instance_count):
    """One headroom row for each instance type of `names`, in their order."""
    return [
        {
            "instance_type": instance_type,
            **headroom_row(quota_name, quota_read, usage, instance_count),
        }
        for instance_type, quota_name in names.by_type.items()
    ]


def usage_summary(usage):
    """The `usage` object of a result: where `in_use` came from."""
    return {
        "source": usage.source.value if usage.source else None,
        "as_of": usage.as_of,
        "detail": usage.detail,
    }


def default_client_for(region):
    config = Config(
        connect_timeout=5, read_timeout=15, retries={"max_attempts": 5, "mode": "adaptive"}
    )
    # A session per client: sessions are not thread-safe, and the quota read and the count run at the
    # same time.
    return lambda service: boto3.session.Session().client(
        service, region_name=region, config=config
    )
