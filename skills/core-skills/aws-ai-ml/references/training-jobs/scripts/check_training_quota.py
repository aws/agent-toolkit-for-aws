"""Read the training quota headroom of the account before a training job starts.

For "does the account's quota cover this training job?" (references/training-quota.md).

Usage:
    python3 training-jobs/scripts/check_training_quota.py --region <region> \
        --instance-types <type>[,<type>...] [--instance-count <n>] [--spot]
    python3 training-jobs/scripts/check_training_quota.py --region <region> --serverless [--jobs <n>]

The first form is for a job on training instances. Give the instance types the job can run on: the
chosen type first, then each alternative. The second form is for serverless fine-tuning jobs. The
script is read-only. In the region it calls:

  * Service Quotas: `list-service-quotas`, then `list-aws-default-service-quotas` for a quota the
    first listing does not name.
  * SageMaker: `list-training-jobs` and `describe-training-job`, to count what the training jobs
    that run hold, and `list-training-plans` for the first form.
  * CloudWatch `get-metric-data`, only when the count of the training jobs failed (an error, or the
    deadline passed before the read of a job): the usage metric that each quota names.

Prints one JSON object. For a job on training instances:

  * `capacity_class`: `on_demand`, or `spot` with --spot. Each class has its own quotas.
  * `instance_count`: the instances asked for.
  * `instance_types`: one row for each type, in the order given, with `instance_type`,
    `quota_name`, `quota_code`, `quota`, `in_use`, `headroom` (`quota` minus `in_use`, never less
    than 0) and `fits` (the headroom covers --instance-count). A row that does not fit also has
    `increase_to`, the lowest quota value that fits (with a null `in_use`, the lowest it can be).
  * `account_total`: the same fields, without `instance_type`, for the instances across all the
    training jobs of that class.
  * `per_job`: `quota_name`, `quota_code`, `quota` and `fits` for the limit on the instances of one
    job. A row that does not fit also has `increase_to`: the instances asked for.
  * `training_plans`: the Active and Scheduled training plans for training jobs that reserve one of
    the types, each with `name`, `arn`, `status`, `instance_types`, `available_instance_count`,
    `start_time` and `end_time`. Null when the script could not list the plans, with the reason in
    `training_plans_detail`.

For serverless fine-tuning jobs:

  * `capacity_class`: `serverless`.
  * `jobs`: the jobs asked for (--jobs).
  * `serverless_jobs`: the row of the quota on serverless fine-tuning jobs at the same time. Its
    `in_use` is the serverless fine-tuning jobs that run, and its `fits` says that the headroom
    covers --jobs.

The two forms also print `region`, `all_fit` (true only when `fits` is true on every row) and
`usage`: where `in_use` came from. `source` is `training_jobs` (a count of the jobs that run),
`usage_metric` (from CloudWatch, whose newest datapoint can be more than an hour old, with its time
in `as_of`), or null (no source gave it). `detail` says why the script could not read the jobs or
the metric.

A value that the script could not read is null, never 0. With a null `quota`, `fits` is null. With
a null `in_use`, `fits` is false when the quota alone is less than the number asked for, else null.

`in_use` counts each training job that is InProgress or Stopping, on its instance type: the type
that SageMaker selected from an instance preference list, each instance group, or the type of the
job. A job that waits with a preference list counts on its first preference. A serverless job holds
no training instance, and a job on a training plan counts as an on-demand job.

A quota is permission to launch instances, not capacity. A job that fits can still wait or fail for
capacity.

Exits 0 whenever it printed a result, 2 on bad arguments.
"""

import argparse
import collections
import datetime
import enum
import functools
import json
import os
import sys
import time
from typing import Any, NamedTuple

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "model-deployment", "scripts"
    ),
)

import quota_headroom as headroom  # noqa: E402

SERVERLESS_QUOTA_NAME = (
    "Maximum number of concurrent model customization serverless jobs per Region"
)
# The one ServerlessJobConfig.JobType that counts against that quota. An `Evaluation` job counts against
# `Maximum number of concurrent model evaluation serverless jobs per Region`, which has its own usage metric.
SERVERLESS_FINE_TUNING = "FineTuning"
TRAINING_JOB_TARGET = (
    "training-job"  # the TargetResources value of a plan that training jobs can use
)
USABLE_PLAN_STATUSES = ("Active", "Scheduled")
RUNNING_JOB_STATUSES = ("InProgress", "Stopping")
JOB_PAGE_SIZE = 100
# The listing reads the jobs created in this window. A job can wait for capacity for 28 days at most
# (`MaxPendingTimeInSeconds`) and then run for 30 days at most.
JOB_LOOKBACK = datetime.timedelta(days=60)


class JobClass(enum.Enum):
    """The capacity that a training job runs on. Each class counts against its own quotas."""

    ON_DEMAND = "on_demand"
    SPOT = "spot"
    SERVERLESS = "serverless"


class InstanceQuotas(NamedTuple):
    """The names of the instance quotas of one job class."""

    type_suffix: str  # "<instance type><suffix>" is the quota of one instance type
    total: str  # the instances across all the jobs of the class
    per_job: str  # the instances of one job


INSTANCE_QUOTAS = {
    JobClass.ON_DEMAND: InstanceQuotas(
        " for training job usage",
        "Number of instances across all training jobs",
        "Maximum number of instances per training job",
    ),
    JobClass.SPOT: InstanceQuotas(
        " for spot training job usage",
        "Number of instances across all spot training jobs",
        "Maximum number of instances per spot training job",
    ),
}


class JobCounts(NamedTuple):
    """What the training jobs that run hold."""

    instances: dict  # JobClass -> Counter of instances by instance type
    serverless_fine_tunes: int


class UnreadableJobError(Exception):
    """A job holds instances, and the response names no instance type or no count for them."""


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--region", required=True, type=headroom.region_name)
    parser.add_argument(
        "--instance-types",
        type=headroom.instance_type_list,
        help="the chosen instance type, then each alternative",
    )
    parser.add_argument("--instance-count", type=int, default=1, help="the instances of the job")
    parser.add_argument(
        "--spot", action="store_true", help="read the quotas of managed spot training"
    )
    parser.add_argument(
        "--serverless", action="store_true", help="read the quota of serverless fine-tuning jobs"
    )
    parser.add_argument(
        "--jobs", type=int, default=1, help="with --serverless, the jobs that start together"
    )
    return parser


def _typed_count(instance_type, count):
    """The instances of one instance type, or UnreadableJobError when the response lacks one of the two."""
    if not instance_type or count is None:
        raise UnreadableJobError(
            "a job holds instances, and the response names no instance type or no count for them"
        )
    return collections.Counter({instance_type: count})


def _first_preference(resource):
    """The instances of a job that waits with an instance preference list: its first preference.

    The job's own `InstanceCount` is 0 for such a job, so only the count of the preference is usable.
    """
    preferences = resource.get("InstancePreferences") or []
    first = preferences[0] if preferences else {}
    return _typed_count(first.get("InstanceType"), first.get("InstanceCount"))


def job_instances(resource):
    """The instances that one job holds, by instance type, from its `ResourceConfig`."""
    if resource.get("SelectedInstanceType"):
        return _typed_count(resource["SelectedInstanceType"], resource.get("SelectedInstanceCount"))
    counts: collections.Counter[Any] = collections.Counter()
    for group in resource.get("InstanceGroups") or []:
        counts.update(_typed_count(group.get("InstanceType"), group.get("InstanceCount")))
    if counts:
        return counts
    if resource.get("InstanceType"):
        return _typed_count(resource["InstanceType"], resource.get("InstanceCount"))
    return _first_preference(resource)


def _job_class(job):
    if job.get("ServerlessJobConfig"):
        return JobClass.SERVERLESS
    return JobClass.SPOT if job.get("EnableManagedSpotTraining") else JobClass.ON_DEMAND


def _job_pages(sagemaker, created_after):
    """The pages of the training jobs created after `created_after`, of each status.

    The listing has no status filter. SageMaker applies `StatusEquals` after it selects the jobs of
    a page. A listing by status thus returns each page of the window again for each status, and most
    of those pages hold no job.
    """
    return sagemaker.get_paginator("list_training_jobs").paginate(
        CreationTimeAfter=created_after, PaginationConfig={"PageSize": JOB_PAGE_SIZE}
    )


def _stop_after(deadline):
    """Raise `headroom.UsageTimeoutError` once `deadline` (a time.monotonic() value) passes."""
    if time.monotonic() > deadline:
        raise headroom.UsageTimeoutError("the deadline passed before the read of each training job")


def _running_job_names(sagemaker, deadline):
    """The name of each training job that is InProgress or Stopping.

    The deadline applies before each such job and before each page, because a page can hold none.
    """
    created_after = datetime.datetime.now(datetime.timezone.utc) - JOB_LOOKBACK
    for page in _job_pages(sagemaker, created_after):
        _stop_after(deadline)
        for summary in page.get("TrainingJobSummaries", []):
            if summary["TrainingJobStatus"] in RUNNING_JOB_STATUSES:
                _stop_after(deadline)
                yield summary["TrainingJobName"]


def count_training_jobs(sagemaker, deadline):
    """What the training jobs that run hold: instances by job class and type, and serverless fine-tunes.

    Raises `headroom.UsageTimeoutError` once `deadline` (a time.monotonic() value) passes, and the
    AWS error of a call that failed: a partial count reads as headroom that the account does not have.
    """
    instances: dict[Any, collections.Counter[Any]] = {
        JobClass.ON_DEMAND: collections.Counter(),
        JobClass.SPOT: collections.Counter(),
    }
    serverless_fine_tunes = 0
    for name in _running_job_names(sagemaker, deadline):
        job = sagemaker.describe_training_job(TrainingJobName=name)
        job_class = _job_class(job)
        if job_class is JobClass.SERVERLESS:
            serverless_fine_tunes += (
                job["ServerlessJobConfig"].get("JobType") == SERVERLESS_FINE_TUNING
            )
            continue
        instances[job_class].update(job_instances(job.get("ResourceConfig") or {}))
    return JobCounts(instances, serverless_fine_tunes)


def training_usage(job_class, client_for, names):
    """The usage of the quotas of `names` for one job class, or the reason that the count failed."""
    try:
        counts = count_training_jobs(
            client_for("sagemaker"), time.monotonic() + headroom.USAGE_DEADLINE
        )
    except Exception as error:  # noqa: BLE001 - the usage metric is the second source
        return headroom.Usage({}, None, None, f"training jobs: {headroom.error_detail(error)}")
    if job_class is JobClass.SERVERLESS:
        in_use = {names.total: counts.serverless_fine_tunes}
        return headroom.Usage(in_use, headroom.UsageSource.TRAINING_JOBS, None, None)
    held = counts.instances[job_class]
    in_use = {
        quota_name: held.get(instance_type, 0)
        for instance_type, quota_name in names.by_type.items()
    }
    in_use[names.total] = sum(held.values())
    return headroom.Usage(in_use, headroom.UsageSource.TRAINING_JOBS, None, None)


def per_job_row(quota_name, quota_read, instance_count):
    """The row of the limit on the instances of one job. The limit has no usage."""
    quota = quota_read.quotas.get(quota_name)
    row = {
        "quota_name": quota_name,
        "quota_code": quota.code if quota else None,
        "quota": None,
        "fits": None,
    }
    if quota is None or quota.value is None:
        row["detail"] = quota_read.detail or f"Service Quotas gives no value for '{quota_name}'"
        return row
    row.update(quota=headroom.quota_number(quota.value), fits=quota.value >= instance_count)
    if not row["fits"]:
        row["increase_to"] = instance_count
    return row


def _timestamp(value):
    return value.isoformat() if value else None


def _plan_types(plan):
    reserved = plan.get("ReservedCapacitySummaries") or []
    return list(
        dict.fromkeys(item["InstanceType"] for item in reserved if item.get("InstanceType"))
    )


def list_training_plans(sagemaker, instance_types):
    """The Active and Scheduled training plans for training jobs that reserve one of `instance_types`."""
    plans = []
    for page in sagemaker.get_paginator("list_training_plans").paginate():
        for plan in page.get("TrainingPlanSummaries", []):
            plan_types = _plan_types(plan)
            targets = plan.get("TargetResources") or []
            usable = plan.get("Status") in USABLE_PLAN_STATUSES and TRAINING_JOB_TARGET in targets
            if usable and set(plan_types) & set(instance_types):
                plans.append(
                    {
                        "name": plan.get("TrainingPlanName"),
                        "arn": plan.get("TrainingPlanArn"),
                        "status": plan.get("Status"),
                        "instance_types": plan_types,
                        "available_instance_count": plan.get("AvailableInstanceCount"),
                        "start_time": _timestamp(plan.get("StartTime")),
                        "end_time": _timestamp(plan.get("EndTime")),
                    }
                )
    return plans


def _training_plans(client_for, instance_types):
    """The `training_plans` and `training_plans_detail` fields of a result."""
    try:
        return {
            "training_plans": list_training_plans(client_for("sagemaker"), instance_types),
            "training_plans_detail": None,
        }
    except (
        Exception
    ) as error:  # noqa: BLE001 - the plans are information: the quota rows still print
        return {"training_plans": None, "training_plans_detail": headroom.error_detail(error)}


def run_serverless(args, client_for):
    names = headroom.QuotaNames({}, SERVERLESS_QUOTA_NAME)
    count = functools.partial(training_usage, JobClass.SERVERLESS)
    quota_read, usages = headroom.read_quotas_and_usage(
        client_for, [headroom.UsageGroup(names, count)], ()
    )
    row = headroom.headroom_row(SERVERLESS_QUOTA_NAME, quota_read, usages[0], args.jobs)
    return {
        "region": args.region,
        "capacity_class": JobClass.SERVERLESS.value,
        "jobs": args.jobs,
        "serverless_jobs": row,
        "all_fit": row["fits"] is True,
        "usage": headroom.usage_summary(usages[0]),
    }


def run_instances(args, client_for):
    job_class = JobClass.SPOT if args.spot else JobClass.ON_DEMAND
    quotas = INSTANCE_QUOTAS[job_class]
    by_type = {
        instance_type: instance_type + quotas.type_suffix for instance_type in args.instance_types
    }
    names = headroom.QuotaNames(by_type, quotas.total)
    count = functools.partial(training_usage, job_class)
    group = headroom.UsageGroup(names, count)
    quota_read, usages = headroom.read_quotas_and_usage(client_for, [group], (quotas.per_job,))
    rows = headroom.type_rows(names, quota_read, usages[0], args.instance_count)
    total = headroom.headroom_row(quotas.total, quota_read, usages[0], args.instance_count)
    per_job = per_job_row(quotas.per_job, quota_read, args.instance_count)
    return {
        "region": args.region,
        "capacity_class": job_class.value,
        "instance_count": args.instance_count,
        "instance_types": rows,
        "account_total": total,
        "per_job": per_job,
        **_training_plans(client_for, args.instance_types),
        "all_fit": all(row["fits"] is True for row in [*rows, total, per_job]),
        "usage": headroom.usage_summary(usages[0]),
    }


def _argument_error(args):
    """The reason that the arguments are not usable, or None."""
    if args.serverless and (args.instance_types or args.spot):
        return "--serverless takes no --instance-types and no --spot"
    if args.serverless and args.jobs < 1:
        return "--jobs must be at least 1"
    if args.serverless:
        return None
    if not args.instance_types:
        return "--instance-types must name at least one instance type"
    if args.instance_count < 1:
        return "--instance-count must be at least 1"
    return None


def main(argv=None, client_for=None):
    args = build_parser().parse_args(argv)
    error = _argument_error(args)
    if error:
        print(error, file=sys.stderr)
        return 2
    client_for = client_for or headroom.default_client_for(args.region)
    result = (
        run_serverless(args, client_for) if args.serverless else run_instances(args, client_for)
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
