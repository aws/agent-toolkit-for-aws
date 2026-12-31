"""Read the hosting quota headroom of the account before an evaluation job hosts its candidate.

For "do the account's quotas let the service host this candidate?" (references/evaluation-quota.md).

Usage:
    python3 model-evaluation/scripts/check_evaluation_quota.py --region <region> [--evaluations <n>]

For an open JumpStart base model or a fine-tuned model package, the service hosts the candidate on a
temporary GPU endpoint. It starts one SageMaker AI recommendation job for each evaluation, and it
selects the instance type. --evaluations is the number of such evaluations that start together. The
script is read-only. In the region it calls:

  * Service Quotas: `list-service-quotas` and `list-aws-default-service-quotas`, each in full, for
    the quota of each `<instance-type> for endpoint usage` and the two account quotas of the result.
  * SageMaker: `list-ai-recommendation-jobs`, to count the jobs that run, and `list-endpoints`,
    `describe-endpoint` and `describe-endpoint-config`, to count the instances that the account's
    endpoints hold.
  * CloudWatch `get-metric-data`, only when a count failed: the usage metric that each quota names.

Prints one JSON object:

  * `evaluations`: the evaluations asked for.
  * `recommendation_jobs`: the row of the `Maximum number of parallel AI recommendation jobs`
    quota, with `quota_name`, `quota_code`, `quota`, `in_use` (the AI recommendation jobs that are
    InProgress or Stopping), `headroom` (`quota` minus `in_use`, never less than 0) and `fits` (the
    headroom covers --evaluations). A row that does not fit also has `increase_to`, the lowest
    quota value that fits (with a null `in_use`, the lowest it can be).
  * `account_total`: the same fields for the `Number of instances across active endpoints` quota,
    where `fits` says that the headroom covers one instance for each evaluation.
  * `gpu_headroom`: each GPU instance type whose endpoint quota has headroom, with that headroom. A
    GPU instance type is a type of a family that starts with `g` or `p`.
  * `gpu_no_headroom`: one row for each GPU instance type whose endpoint quota has no headroom, with
    `instance_type`, `quota_code`, `quota`, `in_use` and `increase_to` (the lowest quota value that
    has room for one instance).
  * `gpu_types_read`: the number of GPU instance types whose row the script decided, and
    `gpu_types_unread`: the types whose quota or usage it could not read.
  * `hosting_fits`: true when `account_total` fits and a GPU instance type has headroom. False when
    `account_total` does not fit, or when the script read each GPU instance type and none has
    headroom. Null when the script could not decide: it could not read a value, or Service Quotas
    lists no endpoint quota of a GPU instance type.
  * `all_fit`: true only when `recommendation_jobs.fits` and `hosting_fits` are true.
  * `usage`: where `in_use` came from, for `recommendation_jobs` and for `endpoints`. `source` is
    `recommendation_jobs` or `endpoints` (a count), `usage_metric` (from CloudWatch, whose newest
    datapoint can be more than an hour old, with its time in `as_of`), or null (no source gave it).
    `detail` says why the script could not count or could not read the metric.
  * `quotas_detail`: the error that stopped a quota listing before its end, else null.

A value that the script could not read is null, never 0. With a null `quota`, `fits` is null. With
a null `in_use`, `fits` is false when the quota alone is less than the number asked for, else null.

A quota is permission to launch instances, not capacity. The script does not read which instance
types the service can host a model on. Thus a true `hosting_fits` does not prove that such a type
has headroom, and an evaluation whose quotas fit can still fail for capacity.

Exits 0 whenever it printed a result, 2 on bad arguments.
"""

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "model-deployment", "scripts"
    ),
)

import check_endpoint_quota as endpoints  # noqa: E402
import quota_headroom as headroom  # noqa: E402

PARALLEL_JOBS_QUOTA_NAME = "Maximum number of parallel AI recommendation jobs"
NO_HEADROOM_FIELDS = ("instance_type", "quota_code", "quota", "in_use", "increase_to")
# The usage metric of the quota counted each job from its start to its end, a job that was stopped
# included (read from the metric and the job list of one account).
RUNNING_JOB_STATUSES = ("InProgress", "Stopping")
JOB_PAGE_SIZE = 100
GPU_FAMILY_PREFIXES = (
    "g",
    "p",
)  # the first letter of an instance family with GPUs, as in g6e and p5
ONE_INSTANCE = 1


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--region", required=True, type=headroom.region_name)
    parser.add_argument(
        "--evaluations", type=int, default=1, help="the evaluations that start together"
    )
    return parser


def is_gpu_instance_type(instance_type):
    """Whether the family of an `ml.<family>.<size>` instance type starts with a GPU family letter."""
    parts = instance_type.split(".")
    return len(parts) == 3 and parts[1].startswith(GPU_FAMILY_PREFIXES)


def _is_wanted_quota(name):
    account_quotas = (PARALLEL_JOBS_QUOTA_NAME, endpoints.TOTAL_QUOTA_NAME)
    return name in account_quotas or name.endswith(endpoints.ENDPOINT_QUOTA_SUFFIX)


def count_recommendation_jobs(sagemaker, deadline):
    """The number of AI recommendation jobs that are InProgress or Stopping.

    Raises `headroom.UsageTimeoutError` once `deadline` (a time.monotonic() value) passes, and the
    AWS error of a call that failed: a partial count reads as headroom that the account does not have.
    """
    count = 0
    for status in RUNNING_JOB_STATUSES:
        pages = sagemaker.get_paginator("list_ai_recommendation_jobs").paginate(
            StatusEquals=status, PaginationConfig={"PageSize": JOB_PAGE_SIZE}
        )
        for page in pages:
            if time.monotonic() > deadline:
                raise headroom.UsageTimeoutError(
                    "the deadline passed before the read of each AI recommendation job"
                )
            count += len(page.get("AIRecommendationJobs", []))
    return count


def recommendation_job_usage(client_for):
    """The usage of the parallel job quota from a count of the jobs, or the reason that the count failed."""
    try:
        count = count_recommendation_jobs(
            client_for("sagemaker"), time.monotonic() + headroom.USAGE_DEADLINE
        )
    except Exception as error:  # noqa: BLE001 - the usage metric is the second source
        return headroom.Usage(
            {}, None, None, f"AI recommendation jobs: {headroom.error_detail(error)}"
        )
    return headroom.Usage(
        {PARALLEL_JOBS_QUOTA_NAME: count}, headroom.UsageSource.RECOMMENDATION_JOBS, None, None
    )


def _gpu_quota_names(quota_read):
    """The endpoint quota of each GPU instance type that Service Quotas lists, and the account total."""
    suffix = endpoints.ENDPOINT_QUOTA_SUFFIX
    listed = sorted(name[: -len(suffix)] for name in quota_read.quotas if name.endswith(suffix))
    by_type = {
        instance_type: endpoints.endpoint_quota_name(instance_type)
        for instance_type in listed
        if is_gpu_instance_type(instance_type)
    }
    return headroom.QuotaNames(by_type, endpoints.TOTAL_QUOTA_NAME)


def _hosting_fits(total, gpu_rows, quotas_detail):
    """Whether the quotas let the service host: true, false, or None when the script could not decide."""
    if total["fits"] is False:
        return False
    if total["fits"] is True and any(row["fits"] is True for row in gpu_rows):
        return True
    every_type_read = quotas_detail is None and bool(gpu_rows)
    if every_type_read and all(row["fits"] is False for row in gpu_rows):
        return False
    return None


def _hosting_result(names, quota_read, usage, evaluations):
    """The fields of a result that the endpoint quotas decide."""
    gpu_rows = headroom.type_rows(names, quota_read, usage, ONE_INSTANCE)
    total = headroom.headroom_row(endpoints.TOTAL_QUOTA_NAME, quota_read, usage, evaluations)
    return {
        "account_total": total,
        "gpu_headroom": {
            row["instance_type"]: row["headroom"] for row in gpu_rows if row["fits"] is True
        },
        "gpu_no_headroom": [
            {field: row[field] for field in NO_HEADROOM_FIELDS}
            for row in gpu_rows
            if row["fits"] is False
        ],
        "gpu_types_read": sum(row["fits"] is not None for row in gpu_rows),
        "gpu_types_unread": [row["instance_type"] for row in gpu_rows if row["fits"] is None],
        "hosting_fits": _hosting_fits(total, gpu_rows, quota_read.detail),
    }


def run(args, client_for):
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending_quotas = executor.submit(headroom.read_quota_family, client_for, _is_wanted_quota)
        counted_jobs = recommendation_job_usage(client_for)
        counted_endpoints = endpoints.count_endpoints(client_for)
        quota_read = pending_quotas.result()
    names = _gpu_quota_names(quota_read)
    job_usage = headroom.counted_or_metric(
        client_for, quota_read, ([PARALLEL_JOBS_QUOTA_NAME], counted_jobs)
    )
    endpoint_usage = headroom.counted_or_metric(
        client_for, quota_read, (names.all(), endpoints.endpoint_usage(counted_endpoints, names))
    )
    jobs_row = headroom.headroom_row(
        PARALLEL_JOBS_QUOTA_NAME, quota_read, job_usage, args.evaluations
    )
    hosting = _hosting_result(names, quota_read, endpoint_usage, args.evaluations)
    return {
        "region": args.region,
        "evaluations": args.evaluations,
        "recommendation_jobs": jobs_row,
        **hosting,
        "all_fit": jobs_row["fits"] is True and hosting["hosting_fits"] is True,
        "usage": {
            "recommendation_jobs": headroom.usage_summary(job_usage),
            "endpoints": headroom.usage_summary(endpoint_usage),
        },
        "quotas_detail": quota_read.detail,
    }


def main(argv=None, client_for=None):
    args = build_parser().parse_args(argv)
    if args.evaluations < 1:
        print("--evaluations must be at least 1", file=sys.stderr)
        return 2
    print(json.dumps(run(args, client_for or headroom.default_client_for(args.region)), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
