#!/usr/bin/env python3
"""List the training plans and the training-job instance quotas of the account, read-only.

Usage:
    python list_serverful_capacity.py [--region REGION]
    python list_serverful_capacity.py --plans-file <list-training-plans.json> --quotas-file <list-service-quotas.json>

Output (JSON):

    {
      "region": "us-west-2",
      "plans": [
        {
          "arn": <TrainingPlanArn>,
          "name": <TrainingPlanName>,
          "status": "Active" | "Scheduled",
          "targets": ["training-job", ...],
          "instance_types": ["ml.p4d.24xlarge", ...],
          "available_instance_count": <int or null>,
          "start_time": <ISO 8601 or null>,
          "end_time": <ISO 8601 or null>
        }
      ],
      "plans_error": <null, or one line when the plans could not be read>,
      "quotas": {"ml.g5.2xlarge": 4, ...}
    }

``plans`` holds the Active and Scheduled plans from ListTrainingPlans, every target included: the
caller keeps the ones that target training jobs. ``quotas`` maps each instance type to the value of
its "<type> for training job usage" Service Quotas quota (a count of instances). Running jobs are
not subtracted.

With --plans-file and --quotas-file the script makes no call: it reads the JSON that
``aws sagemaker list-training-plans`` and ``aws service-quotas list-service-quotas --service-code
sagemaker`` printed (the CLI pages the quota list itself; a file with a NextToken is only the first
page and is refused). ``region`` is then null. Without them the script reads both lists itself: plans
and quotas follow NextToken to the last page, and each quota page is retried on throttling with
exponential backoff, so this is the preferred read.

Only ListTrainingPlans and the Service Quotas ListServiceQuotas call are made. A denied
ListTrainingPlans call sets ``plans_error`` and returns no plans, so the quotas still print. A
failed quota call prints one stderr line and exits 1.
"""

import argparse
import json
import os
import re
import sys
import time
from typing import Any

import boto3
import botocore.exceptions

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

USABLE_STATUSES = ("Active", "Scheduled")
TRAINING_QUOTA_PATTERN = re.compile(r"^(ml\.[a-z0-9]+\.[a-z0-9]+) for training job usage$")
API_ERRORS = (botocore.exceptions.ClientError, botocore.exceptions.BotoCoreError)
THROTTLE_CODES = (
    "Throttling",
    "ThrottlingException",
    "TooManyRequestsException",
    "RequestLimitExceeded",
    "ThrottledException",
    "RequestThrottled",
)
QUOTA_RETRIES = 6
QUOTA_BACKOFF_SECONDS = 1.0
QUOTA_BACKOFF_CAP_SECONDS = 20.0


def _iso(value):
    """Return a timestamp as an ISO 8601 string, or None."""
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def summarize_plans(summaries):
    """Return the usable plans of a ListTrainingPlans ``TrainingPlanSummaries`` list."""
    plans = []
    for summary in summaries:
        if summary.get("Status") not in USABLE_STATUSES:
            continue
        instance_types = []
        for capacity in summary.get("ReservedCapacitySummaries") or []:
            instance_type = capacity.get("InstanceType")
            if instance_type and instance_type not in instance_types:
                instance_types.append(instance_type)
        plans.append(
            {
                "arn": summary.get("TrainingPlanArn"),
                "name": summary.get("TrainingPlanName"),
                "status": summary.get("Status"),
                "targets": list(summary.get("TargetResources") or []),
                "instance_types": instance_types,
                "available_instance_count": summary.get("AvailableInstanceCount"),
                "start_time": _iso(summary.get("StartTime")),
                "end_time": _iso(summary.get("EndTime")),
            }
        )
    return plans


def training_quotas(quota_items):
    """Return {instance type: quota value} for the "<type> for training job usage" quotas."""
    quotas = {}
    for item in quota_items:
        match = TRAINING_QUOTA_PATTERN.match(str(item.get("QuotaName") or ""))
        value = item.get("Value")
        if match and isinstance(value, (int, float)) and not isinstance(value, bool):
            quotas[match.group(1)] = int(value)
    return quotas


def list_plans(client, sleep=time.sleep):
    """Return (plans, error) from ListTrainingPlans; error is one line, or None.

    Each page is retried on throttling, as the quota pages are, so a throttle does not drop a plan.
    """
    try:
        summaries: list[Any] = []
        token = None
        while True:
            request: dict[str, Any] = {"NextToken": token} if token else {}
            response = _call_with_retries(lambda: client.list_training_plans(**request), sleep)
            summaries.extend(response.get("TrainingPlanSummaries") or [])
            token = response.get("NextToken")
            if not token:
                break
    except API_ERRORS as error:
        details = getattr(error, "response", {}).get("Error", {})
        code = details.get("Code", type(error).__name__)
        return [], f"ListTrainingPlans failed: {code}"
    return summarize_plans(summaries), None


def _throttled(error):
    """True when a botocore error is a throttle that a later call can succeed after."""
    code = getattr(error, "response", {}).get("Error", {}).get("Code", "")
    return code in THROTTLE_CODES


def _call_with_retries(call, sleep=time.sleep):
    """Run ``call()``, retrying throttling errors with exponential backoff; raise the last one."""
    for attempt in range(QUOTA_RETRIES + 1):
        try:
            return call()
        except API_ERRORS as error:
            if not _throttled(error) or attempt == QUOTA_RETRIES:
                raise
            sleep(min(QUOTA_BACKOFF_SECONDS * 2**attempt, QUOTA_BACKOFF_CAP_SECONDS))


def list_quotas(client, sleep=time.sleep):
    """Return the training-job instance quotas, following NextToken until the last page.

    Each page is retried on throttling, so one throttled call does not lose the list.
    """
    items: list[Any] = []
    token = None
    while True:
        request = {"ServiceCode": "sagemaker"}
        if token:
            request["NextToken"] = token
        response = _call_with_retries(lambda: client.list_service_quotas(**request), sleep)
        items.extend(response.get("Quotas") or [])
        token = response.get("NextToken")
        if not token:
            break
    return training_quotas(items)


def main(argv):
    """Run the CLI with the arguments after the script name."""
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n")[0])
    parser.add_argument("--region", default=None)
    parser.add_argument(
        "--plans-file", default=None, help="Output of aws sagemaker list-training-plans"
    )
    parser.add_argument(
        "--quotas-file", default=None, help="Output of aws service-quotas list-service-quotas"
    )
    args = parser.parse_args(argv)

    if bool(args.plans_file) != bool(args.quotas_file):
        print("Error: pass --plans-file and --quotas-file together.", file=sys.stderr)
        sys.exit(1)
    if args.plans_file:
        try:
            with open(args.plans_file, encoding="utf-8") as handle:
                plans_document = json.load(handle)
            if plans_document.get("NextToken"):
                print(
                    "Error: the plans file holds only the first page (it has a NextToken). Run this script "
                    "without --plans-file, or save the CLI output without --max-items.",
                    file=sys.stderr,
                )
                sys.exit(1)
            plans = summarize_plans(plans_document.get("TrainingPlanSummaries") or [])
            with open(args.quotas_file, encoding="utf-8") as handle:
                quota_document = json.load(handle)
            if quota_document.get("NextToken"):
                print(
                    "Error: the quotas file holds only the first page (it has a NextToken). "
                    "Run this script without --quotas-file, or save the CLI output without --max-items.",
                    file=sys.stderr,
                )
                sys.exit(1)
            quotas = training_quotas(quota_document.get("Quotas") or [])
        except (OSError, ValueError, AttributeError, TypeError) as error:
            print(f"Error: cannot read the CLI output: {error}", file=sys.stderr)
            sys.exit(1)
        print(json.dumps({"region": None, "plans": plans, "plans_error": None, "quotas": quotas}))
        return

    region_name = args.region or boto3.session.Session().region_name
    if not region_name:
        print(
            "Error: no region configured. Pass --region or set a default region.", file=sys.stderr
        )
        sys.exit(1)
    plans, plans_error = list_plans(boto3.client("sagemaker", region_name=region_name))
    try:
        quotas = list_quotas(boto3.client("service-quotas", region_name=region_name))
    except API_ERRORS as error:
        details = getattr(error, "response", {}).get("Error", {})
        code = details.get("Code", type(error).__name__)
        print(f"Error: ListServiceQuotas failed in region {region_name}: {code}", file=sys.stderr)
        sys.exit(1)
    print(
        json.dumps(
            {"region": region_name, "plans": plans, "plans_error": plans_error, "quotas": quotas}
        )
    )


if __name__ == "__main__":
    main(sys.argv[1:])
