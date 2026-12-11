"""Read-only alarm input and notification checks.

Dependencies come from alarm-workflow.md Prerequisites.
The template supplies its confirmed values, clients and private error formatter where required.
These helpers validate inputs and read/filter metadata; they choose no resources
and make no writes.
"""

import re
from datetime import datetime

from botocore.exceptions import BotoCoreError, ClientError
from botocore.session import get_session


def confirmed_update_time(value):
    """The confirmed definition's AlarmConfigurationUpdatedTimestamp, as the aware datetime a live read is compared with."""
    if not isinstance(value, str) or not value.strip() or value.startswith("["):
        raise ValueError("EXPECTED_UPDATE_TIME must be filled from the confirmed alarm definition.")
    try:
        expected = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("EXPECTED_UPDATE_TIME must be the confirmed ISO 8601 timestamp.") from None
    if expected.tzinfo is None:
        raise ValueError("EXPECTED_UPDATE_TIME must include the confirmed timezone.")
    return expected


def validate_alarm_inputs(**config):
    """Catch a placeholder the agent left unfilled or a value outside the forms this template knows."""
    for label, value in (
        ("REGION", config["REGION"]),
        ("ALARM_NAME", config["ALARM_NAME"]),
        ("ALARM_KIND", config["ALARM_KIND"]),
        ("PROJECT_DIR", config["PROJECT_DIR"]),
        ("RUN_LOG_WRITER_DIR", config["RUN_LOG_WRITER_DIR"]),
        ("RUN_LOG_STEP", config["RUN_LOG_STEP"]),
    ):
        if not isinstance(value, str) or not value.strip() or value.startswith("["):
            raise ValueError(f"{label} is not filled in (got {value!r}).")
    if (
        not isinstance(config["RUN_LOG_ITERATION"], int)
        or isinstance(config["RUN_LOG_ITERATION"], bool)
        or config["RUN_LOG_ITERATION"] < 0
    ):
        raise ValueError(
            f"RUN_LOG_ITERATION is a whole number, 0 or more (got {config['RUN_LOG_ITERATION']!r})."
        )
    for label, value in (
        ("METRIC_NAMESPACE", config["METRIC_NAMESPACE"]),
        ("SNS_KMS_KEY_ID", config["SNS_KMS_KEY_ID"]),
        ("METRIC_NAME", config["METRIC_NAME"]),
        ("CONFIG_NAME", config["CONFIG_NAME"]),
        ("ENDPOINT_NAME", config["ENDPOINT_NAME"]),
        ("VARIANT_NAME", config["VARIANT_NAME"]),
        ("STATISTIC", config["STATISTIC"]),
        ("THRESHOLD", config["THRESHOLD"]),
        ("PERIOD_SECONDS", config["PERIOD_SECONDS"]),
        ("TREAT_MISSING_DATA", config["TREAT_MISSING_DATA"]),
        ("SNS_TOPIC_ARN", config["SNS_TOPIC_ARN"]),
        ("NOTIFY_EMAIL", config["NOTIFY_EMAIL"]),
        ("SNS_TOPIC_NAME", config["SNS_TOPIC_NAME"]),
    ):
        if isinstance(value, str) and value.startswith("["):
            if label == "NOTIFY_EMAIL":
                raise ValueError(
                    "NOTIFY_EMAIL is not filled in; set ALARM_NOTIFY_EMAIL in the execution environment."
                )
            raise ValueError(
                f"{label} is not filled in (got {value!r}); use None where the comment allows it."
            )
    if not isinstance(config["METRIC_NAMESPACE"], str) or not config["METRIC_NAMESPACE"].strip():
        raise ValueError(
            "METRIC_NAMESPACE must be verified or explicitly supplied; no namespace is guessed."
        )
    if not re.fullmatch("\\d{12}", config["ACCOUNT_ID"]):
        raise ValueError("ACCOUNT_ID must be the verified 12-digit account id.")
    for label, value in (
        ("EXPECTED_ALARM_EXISTS", config["EXPECTED_ALARM_EXISTS"]),
        ("ALLOW_NAMESPACE_CHANGE", config["ALLOW_NAMESPACE_CHANGE"]),
        ("ALLOW_UNENCRYPTED_TOPIC", config["ALLOW_UNENCRYPTED_TOPIC"]),
    ):
        if not isinstance(value, bool):
            raise ValueError(f"{label} must be True or False.")
    if config["EXPECTED_ALARM_EXISTS"]:
        confirmed_update_time(config["EXPECTED_UPDATE_TIME"])
    elif config["EXPECTED_UPDATE_TIME"] is not None:
        raise ValueError(
            "EXPECTED_UPDATE_TIME is None for a create; a replace supplies the confirmed definition's timestamp."
        )
    if config["ALARM_KIND"] not in config["KINDS"]:
        raise ValueError(
            f"ALARM_KIND must be one of {', '.join(config['KINDS'])} (got {config['ALARM_KIND']!r})."
        )
    kind = config["KINDS"].get(config["ALARM_KIND"])
    if config["ALARM_KIND"] in config["QUALITY_KINDS"]:
        if (
            not isinstance(config["QUALITY_DIMENSIONS"], (list, tuple))
            or len(config["QUALITY_DIMENSIONS"]) != 2
            or any(
                (
                    not isinstance(name, str) or not name.strip() or name.startswith("[")
                    for name in config["QUALITY_DIMENSIONS"]
                )
            )
            or (config["QUALITY_DIMENSIONS"][0] == config["QUALITY_DIMENSIONS"][1])
        ):
            raise ValueError(
                "QUALITY_DIMENSION_NAMES must contain the verified endpoint and configuration dimension names, in that order."
            )
        if not config["CONFIG_NAME"]:
            raise ValueError(
                f"CONFIG_NAME names the monitoring configuration a {config['ALARM_KIND']} alarm watches."
            )
        if config["ENDPOINT_NAME"] is not None:
            raise ValueError(
                f"A {config['ALARM_KIND']} alarm takes its endpoint from the configuration; set ENDPOINT_NAME to None."
            )
        metric_name = config["METRIC_NAME"]
        if not isinstance(metric_name, str) or not metric_name.strip():
            raise ValueError(
                "METRIC_NAME must be the verified or explicitly supplied quality metric name."
            )
    else:
        if not config["ENDPOINT_NAME"]:
            raise ValueError(
                f"ENDPOINT_NAME names the endpoint a {config['ALARM_KIND']} alarm watches."
            )
        if config["CONFIG_NAME"] is not None:
            raise ValueError(
                f"A {config['ALARM_KIND']} alarm takes no monitoring configuration; set CONFIG_NAME to None."
            )
        if config["METRIC_NAME"] not in kind["metrics"]:
            raise ValueError(
                f"A {config['ALARM_KIND']} alarm watches one of {', '.join(kind['metrics'])} (got {config['METRIC_NAME']!r})."
            )
        if config["METRIC_NAMESPACE"] != kind["namespace"]:
            raise ValueError(
                f"A {config['ALARM_KIND']} alarm requires metric namespace {kind['namespace']!r}."
            )
    if not isinstance(config["THRESHOLD"], (int, float)) or isinstance(config["THRESHOLD"], bool):
        raise ValueError(
            f"THRESHOLD is a number in the metric's unit, {kind['unit']} (got {config['THRESHOLD']!r})."
        )
    if config["ALARM_KIND"] == "pass-rate" and (not 0 <= config["THRESHOLD"] <= 1):
        raise ValueError(
            f"A pass-rate THRESHOLD is a fraction between 0 and 1 (70% is 0.7; got {config['THRESHOLD']!r})."
        )
    if config["ALARM_KIND"] != "pass-rate" and config["THRESHOLD"] < 0:
        raise ValueError(f"THRESHOLD cannot be negative (got {config['THRESHOLD']!r}).")
    if not isinstance(config["STATISTIC"], str) or (
        config["STATISTIC"] not in config["STATISTICS"]
        and not config["PERCENTILE"].match(config["STATISTIC"])
    ):
        raise ValueError(
            f"STATISTIC must be one of {', '.join(config['STATISTICS'])} or a percentile such as p99 (got {config['STATISTIC']!r})."
        )
    if config["TREAT_MISSING_DATA"] not in config["MISSING_DATA_VALUES"]:
        raise ValueError(
            f"TREAT_MISSING_DATA must be one of {', '.join(config['MISSING_DATA_VALUES'])} (got {config['TREAT_MISSING_DATA']!r})."
        )
    for label, value in (
        ("EVALUATION_PERIODS", config["EVALUATION_PERIODS"]),
        ("DATAPOINTS_TO_ALARM", config["DATAPOINTS_TO_ALARM"]),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError(f"{label} is a whole number of periods, at least 1 (got {value!r}).")
    if config["DATAPOINTS_TO_ALARM"] > config["EVALUATION_PERIODS"]:
        raise ValueError("DATAPOINTS_TO_ALARM cannot exceed EVALUATION_PERIODS.")
    if (
        not isinstance(config["PERIOD_SECONDS"], int)
        or isinstance(config["PERIOD_SECONDS"], bool)
        or config["PERIOD_SECONDS"] < 60
        or config["PERIOD_SECONDS"] % 60
    ):
        raise ValueError(
            f"PERIOD_SECONDS is a whole number of seconds, a multiple of 60 (got {config['PERIOD_SECONDS']!r})."
        )
    if config["SNS_KMS_KEY_ID"] and (
        config["SNS_KMS_KEY_ID"].startswith("alias/aws/")
        or ":alias/aws/" in config["SNS_KMS_KEY_ID"]
    ):
        raise ValueError(
            "SNS_KMS_KEY_ID must be customer-managed; an AWS-managed alias cannot be used for these notifications."
        )
    if config["SNS_TOPIC_ARN"] and config["NOTIFY_EMAIL"]:
        raise ValueError(
            "Give SNS_TOPIC_ARN (an existing topic) or NOTIFY_EMAIL (a topic to create), not both."
        )
    if config["NOTIFY_EMAIL"] is not None and (
        not isinstance(config["NOTIFY_EMAIL"], str) or "@" not in config["NOTIFY_EMAIL"]
    ):
        raise ValueError(
            "NOTIFY_EMAIL is an email address, or None for no notification (got a value with no @; an unset variable stops earlier with a KeyError)."
        )
    if config["NOTIFY_EMAIL"] and (
        not isinstance(config["SNS_TOPIC_NAME"], str) or not config["SNS_TOPIC_NAME"].strip()
    ):
        raise ValueError(
            "SNS_TOPIC_NAME must be the confirmed inspected name when email is selected."
        )


def find_published_namespaces(client, metric_name, dimensions, *, namespace=None):
    """Return listed namespaces matching the complete dimension set, without choosing one."""
    wanted = {(dimension["Name"], dimension["Value"]) for dimension in dimensions}
    query = {"MetricName": metric_name, "Dimensions": dimensions}
    if namespace:
        query["Namespace"] = namespace
    found = []
    for page in client.get_paginator("list_metrics").paginate(**query):
        for metric in page.get("Metrics", []):
            if {
                (dimension["Name"], dimension["Value"])
                for dimension in metric.get("Dimensions", [])
            } == wanted:
                if metric["Namespace"] not in found:
                    found.append(metric["Namespace"])
    return found


def read_topic_metadata(client, arn=None, name=None, *, account_id, region, error_text, not_done):
    """Read the selected ARN, deriving its partition from SDK metadata for a name."""
    try:
        if not arn:
            if not name:
                return None
            partition = get_session().get_partition_for_region(region)
            arn = f"arn:{partition}:sns:{region}:{account_id}:{name}"
        parts = (arn or "").split(":", 5)
        if len(parts) != 6 or parts[2] != "sns" or parts[3] != region or (parts[4] != account_id):
            return None
        return {**client.get_topic_attributes(TopicArn=arn)["Attributes"], "TopicArn": arn}
    except (ClientError, BotoCoreError) as error:
        if isinstance(error, ClientError) and error.response.get("Error", {}).get("Code") in (
            "NotFound",
            "NotFoundException",
        ):
            return None
        raise RuntimeError(
            f"The topic could not be read; {not_done}. {error_text(error)}"
        ) from None


def read_key_metadata(key_id, *, kms, error_text, not_done):
    """Read a selected key; reject AWS-managed aliases before a potentially creating DescribeKey."""
    if key_id.startswith("alias/aws/") or ":alias/aws/" in key_id:
        raise RuntimeError(
            "The topic uses an AWS-managed key; choose a customer-managed key and confirm another topic."
        )
    try:
        metadata = kms.describe_key(KeyId=key_id)["KeyMetadata"]
    except (ClientError, BotoCoreError) as error:
        raise RuntimeError(
            f"The notification key could not be read; {not_done}. {error_text(error)}"
        ) from None
    return metadata


REQUIRED_SETTINGS = {
    "ActionConfiguration",
    "EvaluationCriteria",
    "EvaluationInterval",
    "EvaluationWindow",
    "WarmUpConfiguration",
}


def check_cloudwatch_model(client, *, for_put):
    """Require response coverage before inspecting settings a put or delete must preserve."""
    model = client.meta.service_model
    shapes = [model.shape_for("MetricAlarm")]
    if for_put:
        shapes.append(model.operation_model("PutMetricAlarm").input_shape)
    if any(not REQUIRED_SETTINGS <= set(shape.members) for shape in shapes):
        raise RuntimeError(
            "The installed CloudWatch model omits alarm settings; follow alarm-workflow.md Dependency repair before inspection or artifact execution."
        )


def current_alarm(client, name):
    """Read one metric alarm by its confirmed name."""
    found = client.describe_alarms(AlarmNames=[name], AlarmTypes=["MetricAlarm"]).get(
        "MetricAlarms", []
    )
    return found[0] if found else None


def api_error_text(error, private_value=None):
    """Redact the caller and notification address; `from None` keeps the original message out of the traceback."""
    if not isinstance(error, ClientError):
        return type(error).__name__
    detail = error.response.get("Error", {})
    message = re.sub(
        r"arn:aws[a-z-]*:(?:sts::\d{12}:(?:assumed-role|federated-user)|iam::\d{12}:user)/\S+",
        "<caller>",
        detail.get("Message", ""),
    )
    if isinstance(private_value, str) and private_value:
        message = re.sub(re.escape(private_value), "<address>", message, flags=re.IGNORECASE)
    return f"{detail.get('Code', '')}: {message}".strip(": ")


def rejected_without_retry(error, codes):
    """Recognize a known rejection before any SDK retry; otherwise preserve uncertainty."""
    if not isinstance(error, ClientError):
        return False
    metadata = error.response.get("ResponseMetadata", {})
    return (
        metadata.get("RetryAttempts") == 0
        and 400 <= metadata.get("HTTPStatusCode", 0) < 500
        and error.response.get("Error", {}).get("Code") in codes
    )


WRITTEN = {
    "AlarmName",
    "AlarmDescription",
    "Namespace",
    "MetricName",
    "Dimensions",
    "Period",
    "EvaluationPeriods",
    "DatapointsToAlarm",
    "Threshold",
    "ComparisonOperator",
    "TreatMissingData",
    "ActionsEnabled",
    "Statistic",
    "ExtendedStatistic",
    "AlarmActions",
}


DESCRIPTION_MARK = (
    "set up through the SageMaker agent skill"  # ends every description this template writes
)
RESTORE_TAG_LIMIT = (
    "Alarm tags are not captured by this workflow; its restore procedure omits them after deletion."
)


def restore_gaps(alarm, client):
    """Filter a returned definition to settings the portable put artifact cannot restore."""
    model = client.meta.service_model
    reported = set(model.shape_for("MetricAlarm").members) - set(
        model.operation_model("PutMetricAlarm").input_shape.members
    )
    fields = sorted(
        field
        for field, value in alarm.items()
        if value not in (None, "", [], {})
        and field not in WRITTEN | reported
        and not (field == "EvaluateLowSampleCountPercentile" and value == "evaluate")
    )
    if alarm.get("ActionsEnabled") is False:
        fields.append("ActionsEnabled")
    if len(alarm.get("AlarmActions") or []) > 1 or any(
        ":sns:" not in value for value in alarm.get("AlarmActions") or []
    ):
        fields.append("AlarmActions")
    if (alarm.get("Period") or 60) % 60:
        fields.append("Period")
    if alarm.get("AlarmDescription") and not alarm["AlarmDescription"].endswith(DESCRIPTION_MARK):
        fields.append("AlarmDescription")
    return fields


def main(argv=None):
    """Inspect only the caller-selected live alarm or one saved definition."""
    import argparse
    import json
    import sys
    from types import SimpleNamespace

    import botocore.session

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check-model", help="Check the installed model without AWS calls.")
    limits = commands.add_parser(
        "restore-limits", help="Report settings and tags the put workflow cannot restore."
    )
    limits.add_argument("--region", required=True)
    source = limits.add_mutually_exclusive_group(required=True)
    source.add_argument("--alarm-name")
    source.add_argument(
        "--from-run-log",
        action="store_true",
        help="Read one run_log.py list entry from standard input.",
    )
    args = parser.parse_args(argv)

    try:
        model = botocore.session.get_session().get_service_model("cloudwatch")
        client = SimpleNamespace(meta=SimpleNamespace(service_model=model))
        check_cloudwatch_model(client, for_put=True)
        if args.command == "check-model":
            print("CloudWatch model includes the required alarm settings.")
            return 0
        if args.from_run_log:
            entries = json.load(sys.stdin)
            if (
                not isinstance(entries, list)
                or len(entries) != 1
                or not isinstance(entries[0], dict)
            ):
                raise ValueError("Supply exactly one existing run-log entry using list --id.")
            alarm = entries[0].get("alarm")
            if (
                not isinstance(alarm, dict)
                or not isinstance(alarm.get("AlarmName"), str)
                or not alarm["AlarmName"]
            ):
                raise ValueError("The selected run-log entry contains no named alarm definition.")
        else:
            import boto3

            client = boto3.client("cloudwatch", region_name=args.region)
            check_cloudwatch_model(client, for_put=False)
            alarm = current_alarm(client, args.alarm_name)
            if alarm is None:
                raise RuntimeError(
                    f"No metric alarm named {args.alarm_name!r} was returned in {args.region}."
                )
        print(
            json.dumps(
                {
                    "alarm_name": alarm["AlarmName"],
                    "alarm": alarm,
                    "settings_not_restored": restore_gaps(alarm, client),
                    "tag_limit": RESTORE_TAG_LIMIT,
                },
                default=str,
            )
        )
        return 0
    except (ClientError, BotoCoreError) as error:
        print(f"Restore inspection failed: {api_error_text(error)}", file=sys.stderr)
    except (ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
