# Cell 0 [markdown]: Set Up or Change an Alarm on an Endpoint or Its Monitoring

# Cell 1: Setup

# A quality alarm (pass-rate, no-scoring) also reads the monitoring configuration, which needs a boto3 release with the
# monitoring operations; alarm-troubleshooting.md owns recovery.
# Use the verified dependency from alarm-workflow.md Prerequisites; no implicit package changes.

# Cell 2: Configuration and validation

import json
import os
import time
import re
from botocore.exceptions import BotoCoreError, ClientError
from pathlib import Path

# The values the user confirmed. A leftover placeholder stops this cell before any AWS call (a quoted one with the
# message below, an unquoted one with a NameError); the checks below cover the forms this template knows (kind,
# statistic, period, counts), and CloudWatch validates the rest (the name, a percentile's range) with a ValidationError.
REGION = "[REGION]"
ACCOUNT_ID = "[ACCOUNT_ID]"
ALARM_NAME = "[ALARM_NAME]"
EXPECTED_ALARM_EXISTS = [EXPECTED_ALARM_EXISTS]
EXPECTED_UPDATE_TIME = [EXPECTED_UPDATE_TIME]  # None for a create; for a replace, the confirmed definition's AlarmConfigurationUpdatedTimestamp in quotes
ALARM_KIND = "[ALARM_KIND]"  # pass-rate, no-scoring, latency, errors, or utilization
METRIC_NAMESPACE = [METRIC_NAMESPACE]  # verified or explicitly supplied namespace
QUALITY_DIMENSION_NAMES = [QUALITY_DIMENSION_NAMES]  # confirmed endpoint/configuration dimension names; None for serving kinds
ALLOW_NAMESPACE_CHANGE = [ALLOW_NAMESPACE_CHANGE]
METRIC_NAME = [METRIC_NAME]  # verified or explicitly supplied metric name
CONFIG_NAME = [CONFIG_NAME]  # pass-rate, no-scoring: the monitoring configuration; otherwise None
ENDPOINT_NAME = [ENDPOINT_NAME]  # latency, errors, utilization: the endpoint; otherwise None (read from the configuration)
VARIANT_NAME = [VARIANT_NAME]  # None: the endpoint's only production variant
STATISTIC = [STATISTIC]  # confirmed standard statistic or percentile
THRESHOLD = [THRESHOLD]  # in the metric's own unit (see KINDS)
PERIOD_SECONDS = [PERIOD_SECONDS]  # confirmed whole number of seconds, multiple of 60
EVALUATION_PERIODS = [EVALUATION_PERIODS]
DATAPOINTS_TO_ALARM = [DATAPOINTS_TO_ALARM]
TREAT_MISSING_DATA = [TREAT_MISSING_DATA]  # confirmed missing, notBreaching, breaching, or ignore
SNS_TOPIC_ARN = [SNS_TOPIC_ARN]  # an existing topic the alarm notifies, or None
NOTIFY_EMAIL = [NOTIFY_EMAIL]  # None, or os.environ["ALARM_NOTIFY_EMAIL"] to keep the address out of the file
SNS_KMS_KEY_ID = [SNS_KMS_KEY_ID]  # confirmed customer-managed key; None only for approved reuse without encryption or no topic
ALLOW_UNENCRYPTED_TOPIC = [ALLOW_UNENCRYPTED_TOPIC]
SNS_TOPIC_NAME = [SNS_TOPIC_NAME]  # the confirmed name inspected before approval; None when no email is selected
PROJECT_DIR = "[PROJECT_DIR]"
# Run log: the alarm definition this run replaces or removes, and the read-back after the call, are entries
# written through the run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")


# Kind-specific input forms and threshold labels; the workflow owns confirmed defaults.
# Serving contracts may change: https://docs.aws.amazon.com/sagemaker/latest/dg/monitoring-cloudwatch.html
QUALITY_DIMENSIONS = QUALITY_DIMENSION_NAMES
SERVING_DIMENSIONS = ("EndpointName", "VariantName")
KINDS = {
    "pass-rate": {"unit": "fraction of evaluable traces that met the bar, 0 to 1", "comparison": "LessThanThreshold"},
    "no-scoring": {"unit": "traces scored in the period", "comparison": "LessThanOrEqualToThreshold"},
    "latency": {"namespace": "AWS/SageMaker", "metrics": ("ModelLatency", "OverheadLatency"), "unit": "microseconds", "comparison": "GreaterThanThreshold"},
    "errors": {"namespace": "AWS/SageMaker", "metrics": ("Invocation4XXErrors", "Invocation5XXErrors", "InvocationModelErrors"), "unit": "errors in the period", "comparison": "GreaterThanThreshold"},
    "utilization": {"namespace": "/aws/sagemaker/Endpoints", "metrics": ("CPUUtilization", "MemoryUtilization", "GPUUtilization", "GPUMemoryUtilization", "DiskUtilization"), "unit": "percent (CPU/GPU: summed across cores/devices)", "comparison": "GreaterThanThreshold"},
}
QUALITY_KINDS = ("pass-rate", "no-scoring")
MISSING_DATA_VALUES = ("missing", "notBreaching", "breaching", "ignore")
STATISTICS = ("Average", "Sum", "Minimum", "Maximum", "SampleCount")
PERCENTILE = re.compile(r"^p(100|\d{1,2})(\.\d+)?$")


if not RUN_LOG_WRITER_DIR or RUN_LOG_WRITER_DIR.startswith("["):
    raise ValueError("RUN_LOG_WRITER_DIR must name the artifact directory containing every support module.")
import alarm_validation
if Path(alarm_validation.__file__).resolve() != (Path(RUN_LOG_WRITER_DIR) / "alarm_validation.py").resolve():
    raise RuntimeError("A different alarm_validation module is loaded; restart with the copied support modules.")
from alarm_validation import (
    validate_alarm_inputs, confirmed_update_time, find_published_namespaces, read_topic_metadata, read_key_metadata,
    check_cloudwatch_model, current_alarm, restore_gaps, api_error_text, rejected_without_retry, DESCRIPTION_MARK,
)

validate_alarm_inputs(
    ACCOUNT_ID=ACCOUNT_ID,
    ALARM_KIND=ALARM_KIND,
    ALARM_NAME=ALARM_NAME,
    ALLOW_NAMESPACE_CHANGE=ALLOW_NAMESPACE_CHANGE,
    ALLOW_UNENCRYPTED_TOPIC=ALLOW_UNENCRYPTED_TOPIC,
    CONFIG_NAME=CONFIG_NAME,
    DATAPOINTS_TO_ALARM=DATAPOINTS_TO_ALARM,
    ENDPOINT_NAME=ENDPOINT_NAME,
    EVALUATION_PERIODS=EVALUATION_PERIODS,
    EXPECTED_ALARM_EXISTS=EXPECTED_ALARM_EXISTS,
    EXPECTED_UPDATE_TIME=EXPECTED_UPDATE_TIME,
    KINDS=KINDS,
    METRIC_NAME=METRIC_NAME,
    MISSING_DATA_VALUES=MISSING_DATA_VALUES,
    NOTIFY_EMAIL=NOTIFY_EMAIL,
    PERCENTILE=PERCENTILE,
    PERIOD_SECONDS=PERIOD_SECONDS,
    PROJECT_DIR=PROJECT_DIR,
    QUALITY_DIMENSIONS=QUALITY_DIMENSIONS,
    QUALITY_KINDS=QUALITY_KINDS,
    METRIC_NAMESPACE=METRIC_NAMESPACE,
    REGION=REGION,
    RUN_LOG_ITERATION=RUN_LOG_ITERATION,
    RUN_LOG_STEP=RUN_LOG_STEP,
    RUN_LOG_WRITER_DIR=RUN_LOG_WRITER_DIR,
    SNS_KMS_KEY_ID=SNS_KMS_KEY_ID,
    SNS_TOPIC_ARN=SNS_TOPIC_ARN,
    SNS_TOPIC_NAME=SNS_TOPIC_NAME,
    STATISTIC=STATISTIC,
    STATISTICS=STATISTICS,
    THRESHOLD=THRESHOLD,
    TREAT_MISSING_DATA=TREAT_MISSING_DATA,
    VARIANT_NAME=VARIANT_NAME,
)
expected_updated = confirmed_update_time(EXPECTED_UPDATE_TIME) if EXPECTED_ALARM_EXISTS else None

print(f"Put of alarm {ALARM_NAME!r} ({ALARM_KIND}) in {REGION} validated.")

# Cell 3: Read the watched configuration or endpoint and resolve the metric

import boto3

cloudwatch = boto3.client("cloudwatch", region_name=REGION)
sagemaker = boto3.client("sagemaker", region_name=REGION)
sns = boto3.client("sns", region_name=REGION)
kms = boto3.client("kms", region_name=REGION)

check_cloudwatch_model(cloudwatch, for_put=True)


def error_text(error):
    return api_error_text(error, private_value=NOTIFY_EMAIL)


try:
    caller = boto3.client("sts", region_name=REGION).get_caller_identity()
except (ClientError, BotoCoreError) as error:
    raise RuntimeError(f"Verifying the caller failed; no resource was changed. {error_text(error)}") from None
if caller.get("Account") != ACCOUNT_ID:
    raise RuntimeError("The caller account differs from confirmation; no resource was changed. Verify the environment and confirm again.")


def read_configuration(client, name):
    """The monitoring configuration a quality alarm watches: its endpoint, status, and schedule."""
    if "GetModelMonitorConfig" not in client.meta.service_model.operation_names:
        raise RuntimeError(
            "The installed boto3 lacks the monitoring operation GetModelMonitorConfig; no alarm was written. "
            "Upgrade boto3 and botocore in this environment, then run this again in a new Python process (in a notebook, restart the kernel)."
        )
    try:
        return client.get_model_monitor_config(ModelMonitorConfigNameOrArn=name)
    except (ClientError, BotoCoreError) as error:
        if isinstance(error, ClientError) and error.response.get("Error", {}).get("Code", "") in ("ResourceNotFound", "ResourceNotFoundException"):
            raise RuntimeError(f"The configuration {name!r} was not found in this region.") from None
        raise RuntimeError(f"Reading the configuration {name!r} failed. {error_text(error)}") from None


def read_endpoint(client, name):
    """The endpoint a serving alarm watches: its status and production variants."""
    try:
        return client.describe_endpoint(EndpointName=name)
    except (ClientError, BotoCoreError) as error:
        raise RuntimeError(f"Reading the endpoint {name!r} failed. {error_text(error)}") from None


def validate_evaluation_span(period, evaluation_periods):
    """Validate the PutMetricAlarm span before notification work.

    https://docs.aws.amazon.com/AmazonCloudWatch/latest/APIReference/API_PutMetricAlarm.html
    Service limits may change; use the API reference when updating this guard.
    """
    cap = 86400 if period < 3600 else 604800
    if period * evaluation_periods > cap:
        raise RuntimeError(
            f"CloudWatch evaluates at most {cap} s at a time for a {period} s period: {period} s x {evaluation_periods} periods exceeds it;"
            " shorten the period or the number of periods."
        )


kind = KINDS.get(ALARM_KIND)
metric_name = METRIC_NAME
missing_data = TREAT_MISSING_DATA
warnings = []
period = PERIOD_SECONDS
if ALARM_KIND in QUALITY_KINDS:
    configuration = read_configuration(sagemaker, CONFIG_NAME)
    if configuration["Status"] in ("Deleting", "DeleteFailed"):
        raise RuntimeError(f"{CONFIG_NAME!r} is {configuration['Status']}; an alarm is not set on a configuration that is being removed or whose removal failed.")
    source = configuration.get("MonitoringSource") or {}
    if "SageMakerEndpoint" not in source:
        raise RuntimeError(f"{CONFIG_NAME!r} monitors {', '.join(source) or 'an unknown source'} rather than a SageMaker endpoint; this template keys quality metrics by endpoint name, which that source does not give it.")
    endpoint_name = source["SageMakerEndpoint"]["EndpointName"]
    config_name = configuration["ModelMonitorConfigName"]  # the name as the service holds it, even when CONFIG_NAME is an ARN
    dimensions = [{"Name": QUALITY_DIMENSIONS[0], "Value": endpoint_name}, {"Name": QUALITY_DIMENSIONS[1], "Value": config_name}]
    try:
        listed_namespaces = find_published_namespaces(cloudwatch, metric_name, dimensions)
    except (ClientError, BotoCoreError) as error:
        raise RuntimeError(f"Listing the metrics of {CONFIG_NAME!r} failed; nothing was created. {error_text(error)}") from None
    namespace = METRIC_NAMESPACE
    if namespace not in listed_namespaces:
        warnings.append(f"No listed {metric_name} series in selected namespace {namespace!r} for {CONFIG_NAME!r}; listed namespaces: {listed_namespaces}. Availability is unconfirmed.")
    if configuration["Status"] != "Active":
        warnings.append(f"{CONFIG_NAME!r} is {configuration['Status']}; only an Active configuration is sure to publish new data points.")
else:
    endpoint = read_endpoint(sagemaker, ENDPOINT_NAME)
    endpoint_name = ENDPOINT_NAME
    variants = [v.get("VariantName") for v in endpoint.get("ProductionVariants", [])]
    if VARIANT_NAME is not None:
        if VARIANT_NAME not in variants:
            raise RuntimeError(f"{ENDPOINT_NAME!r} has no production variant {VARIANT_NAME!r}; it has {variants}.")
        variant_name = VARIANT_NAME
    elif len(variants) == 1:
        variant_name = variants[0]
    else:
        raise RuntimeError(f"{ENDPOINT_NAME!r} has {len(variants)} production variants {variants}; set VARIANT_NAME to the one to watch.")
    dimensions = [{"Name": SERVING_DIMENSIONS[0], "Value": endpoint_name}, {"Name": SERVING_DIMENSIONS[1], "Value": variant_name}]
    namespace = METRIC_NAMESPACE
    try:
        if not find_published_namespaces(cloudwatch, metric_name, dimensions, namespace=namespace):
            warnings.append(f"No listed {metric_name} series for {ENDPOINT_NAME!r}/{variant_name!r}; availability is unconfirmed.")
    except (ClientError, BotoCoreError) as error:
        raise RuntimeError(f"Listing the endpoint metric failed; nothing was created. {error_text(error)}") from None
    if endpoint["EndpointStatus"] != "InService":
        warnings.append(f"{ENDPOINT_NAME!r} is {endpoint['EndpointStatus']}, not InService; its serving metrics may be absent until it is.")

statistic = STATISTIC
validate_evaluation_span(period, EVALUATION_PERIODS)
print(f"Alarm {ALARM_NAME!r} watches {namespace} {metric_name} ({statistic} over {period} s) for {json.dumps(dimensions)}")
for warning in warnings:
    print(f"WARNING: {warning}")


def metric_coordinates(alarm):
    """Filter the response to the metric identity a replacement must retain."""
    return {
        **{field: alarm.get(field) for field in ("Namespace", "MetricName", "ComparisonOperator")},
        "Dimensions": {(dimension["Name"], dimension["Value"]) for dimension in alarm.get("Dimensions", [])},
    }


def read_customer_key(key_id, *, kms, account_id, region, error_text, not_done):
    metadata = read_key_metadata(key_id, kms=kms, error_text=error_text, not_done=not_done)
    parts = metadata["Arn"].split(":", 5)
    if (
        metadata.get("KeyManager") != "CUSTOMER"
        or metadata.get("KeyState") != "Enabled"
        or metadata.get("KeySpec") != "SYMMETRIC_DEFAULT"
        or (metadata.get("KeyUsage") != "ENCRYPT_DECRYPT")
        or (parts[3] != region)
        or (parts[4] != account_id)
    ):
        raise RuntimeError(
            "The notification key must be an enabled symmetric customer-managed key in this account and region."
        )
    return metadata["Arn"]


# Cell 4: Read the alarm this run replaces, then where the new one notifies


# The read and the refusal come before any topic or subscription exists: a replace this template must refuse
# then provisions nothing (a confirmation email cannot be un-sent).
try:
    before = current_alarm(cloudwatch, ALARM_NAME)
except (ClientError, BotoCoreError) as error:
    raise RuntimeError(f"Reading the alarm {ALARM_NAME!r} failed; nothing was put, deleted, or created. {error_text(error)}") from None
if bool(before) != EXPECTED_ALARM_EXISTS:
    raise RuntimeError("The alarm's existence changed since confirmation; nothing was written. Read it again and confirm create or replace.")
if before and before.get("AlarmConfigurationUpdatedTimestamp") != expected_updated:
    raise RuntimeError("The alarm definition changed since confirmation; nothing was put. Read it again and confirm the replace.")
if before:
    unmanaged = restore_gaps(before, cloudwatch)
    if unmanaged:
        raise RuntimeError(
            f"{ALARM_NAME!r} carries settings a put from this template would drop or reset ({', '.join(unmanaged)}); nothing was put."
            " Change it in the console or with the CLI, or pick a new alarm name."
        )
    # A replace changes the threshold, statistic, period, counts, missing-data treatment, or notification topic; an
    # alarm on another metric, or firing on the other side of its threshold, would be silently moved to this alarm's.
    wanted = {"Namespace": namespace, "MetricName": metric_name, "ComparisonOperator": kind["comparison"],
              "Dimensions": {(d["Name"], d["Value"]) for d in dimensions}}
    current = metric_coordinates(before)
    differs = [f for f in wanted if current[f] != wanted[f]]
    if (differs == ["Namespace"] and ALARM_KIND in QUALITY_KINDS and ALLOW_NAMESPACE_CHANGE
            and METRIC_NAMESPACE):
        print(f"Applies the confirmed namespace change from {current['Namespace']!r} to {namespace!r}")
        differs = []
    if differs:
        raise RuntimeError(
            f"{ALARM_NAME!r} watches {current['Namespace']} {current['MetricName']} ({current['ComparisonOperator']}) on {sorted(current['Dimensions'])},"
            f" not this alarm's {namespace} {metric_name} ({kind['comparison']}) on {sorted(wanted['Dimensions'])} ({', '.join(differs)} differ);"
            " a put would move it to this alarm's metric, so nothing was put. Pick a new alarm name, or delete it first."
        )


# The run log's writer and the current definition's entry come before any topic exists: a failure here leaves nothing
# behind.
# Import the bundled shared writer by its fixed module name.
import run_log
if Path(run_log.__file__).resolve() != (Path(RUN_LOG_WRITER_DIR) / "run_log.py").resolve():
    raise RuntimeError("A different run_log module is loaded; restart with the copied support modules.")
from run_log import read_entries, write_entry


def pre_change_entry(alarm):
    """The id of the run-log entry whose `alarm` is this alarm at its current definition (the put that recorded
    it); when there is none (it was created or changed outside this project, or a put's read-back never ran),
    the read is recorded now, chained to the alarm's latest entry, so every earlier definition stays reachable."""
    mine = [e for e in read_entries(PROJECT_DIR, kind="artifact") if e.get("arn") == alarm["AlarmArn"]]
    held = [
        e for e in mine
        if isinstance(e.get("alarm"), dict)
        and e["alarm"].get("AlarmConfigurationUpdatedTimestamp") == str(alarm.get("AlarmConfigurationUpdatedTimestamp"))
    ]
    if held:
        return held[-1]["id"]
    return write_entry(
        PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
        status=alarm["StateValue"].lower(), arn=alarm["AlarmArn"], alarm_name=alarm["AlarmName"], alarm=alarm,
        **({"previous_entry": mine[-1]["id"]} if mine else {}),
    )


restore_entry = pre_change_entry(before) if before else None
if before:
    print(f"The current definition of {ALARM_NAME!r} ({before['StateValue']}) is held by run-log entry {restore_entry}")

# What the SNS failures below leave behind: on a replace the existing alarm is untouched, otherwise no alarm exists.
not_done = "the existing alarm is unchanged" if before else "the alarm was not created"


def read_topic(client, arn=None, name=None):
    return read_topic_metadata(client, arn, name, account_id=ACCOUNT_ID, region=REGION, error_text=error_text, not_done=not_done)


def customer_key(key_id):
    return read_customer_key(key_id, kms=kms, account_id=ACCOUNT_ID, region=REGION, error_text=error_text, not_done=not_done)


def check_topic_encryption(attributes, selected_key):
    """Check the read-back against the confirmed encryption choice."""
    current_key = customer_key(attributes["KmsMasterKeyId"]) if attributes.get("KmsMasterKeyId") else None
    if current_key != selected_key:
        raise RuntimeError("The topic's encryption differs from confirmation; no subscription or alarm was written. Read it again and confirm.")
    if not current_key and not ALLOW_UNENCRYPTED_TOPIC:
        raise RuntimeError("The topic is unencrypted; confirm that choice explicitly or choose an encrypted topic.")
    print(f"Topic encryption: {current_key or 'none (explicitly approved)'}")


topic_arn = None
creation_topic = None
subscription_arn = None
unknown_topic = False
unknown_subscription = False
pending_subscription = False  # the email subscription awaits the recipient's confirmation (SNS says so)


def leftover():
    """Report each notification effect independently of the alarm write."""
    effects = []
    if creation_topic:
        effects.append(f"CreateTopic returned {creation_topic}; that topic remains. Its response does not prove new ownership.")
    if unknown_topic:
        effects.append(f"CreateTopic's outcome is unconfirmed for {SNS_TOPIC_NAME!r}; inspect that name before another attempt.")
    if unknown_subscription:
        effects.append(f"Subscribe's outcome is unconfirmed on {topic_arn}; a confirmation may have been sent. Reconcile before another attempt.")
    if subscription_arn:
        effects.append(f"Confirmed subscription {subscription_arn} already existed and remains on {topic_arn}.")
    elif pending_subscription:
        effects.append(f"A pending email subscription remains on {topic_arn}; its confirmation was requested.")
    return " " + " ".join(effects) if effects else ""

if SNS_TOPIC_ARN:
    attributes = read_topic(sns, SNS_TOPIC_ARN)
    if not attributes:
        raise RuntimeError(f"The topic {SNS_TOPIC_ARN!r} is not in this account and region; {not_done}.")
    selected_key = customer_key(SNS_KMS_KEY_ID) if SNS_KMS_KEY_ID else None
    check_topic_encryption(attributes, selected_key)
    topic_arn = SNS_TOPIC_ARN
    print(f"Notifies the existing topic {topic_arn}")
elif NOTIFY_EMAIL:
    # create_topic returns the existing topic's ARN when one of this name already exists, so re-running the
    # cell creates no second topic; a repeated subscribe re-sends the confirmation to a pending address and is a
    # no-op for a confirmed one.
    topic_name = SNS_TOPIC_NAME
    attributes = read_topic(sns, name=topic_name)
    existed = attributes is not None
    selected_key = customer_key(SNS_KMS_KEY_ID) if SNS_KMS_KEY_ID else None
    if not selected_key and not ALLOW_UNENCRYPTED_TOPIC:
        raise RuntimeError("Notification setup without a confirmed customer-managed key or approved unencrypted reuse has no validated workflow; see notification-details.md.")
    if existed:
        topic_arn = attributes["TopicArn"]
        check_topic_encryption(attributes, selected_key)
    else:
        if not selected_key:
            raise RuntimeError("New topic creation without a confirmed customer-managed key has no validated workflow; see notification-details.md. Nothing was created.")
        try:
            unknown_topic = True
            topic_arn = sns.create_topic(Name=topic_name, Attributes={"KmsMasterKeyId": selected_key})["TopicArn"]
            creation_topic = topic_arn
            unknown_topic = False
            attributes = read_topic(sns, topic_arn)
            if not attributes:
                raise RuntimeError(f"CreateTopic returned {topic_arn} but it cannot be read.")
            check_topic_encryption(attributes, selected_key)
        except (ClientError, BotoCoreError) as error:
            if rejected_without_retry(error, ("AuthorizationError", "AuthorizationErrorException", "InvalidParameter", "InvalidParameterException", "InvalidSecurity", "InvalidSecurityException")):
                unknown_topic = False
            raise RuntimeError(f"Creating the topic {topic_name!r} failed; {not_done}.{leftover()} {error_text(error)}") from None
        except RuntimeError as error:
            raise RuntimeError(f"{str(error).rstrip('.')}. {not_done.capitalize()}.{leftover()}") from None
    try:
        unknown_subscription = True
        subscription = sns.subscribe(TopicArn=topic_arn, Protocol="email", Endpoint=NOTIFY_EMAIL)
    except (ClientError, BotoCoreError) as error:
        if rejected_without_retry(error, ("AuthorizationError", "AuthorizationErrorException", "InvalidParameter", "InvalidParameterException", "InvalidSecurity", "InvalidSecurityException")):
            unknown_subscription = False
        raise RuntimeError(f"Subscribing the address to {topic_arn} failed; {not_done}.{leftover()} {error_text(error)}") from None
    # The address itself is not echoed. Subscribe answers "pending confirmation" for a new subscription, which is
    # delivered only once the recipient clicks the link SNS sent, and the subscription ARN for an address already
    # confirmed on this topic.
    returned_subscription = subscription.get("SubscriptionArn")
    pending_subscription = returned_subscription == "pending confirmation"
    if not pending_subscription and (
        not isinstance(returned_subscription, str)
        or not returned_subscription.startswith(topic_arn + ":")
        or not returned_subscription[len(topic_arn) + 1:]
    ):
        raise RuntimeError(f"Subscribe returned no recognizable status; {not_done}.{leftover()}")
    unknown_subscription = False
    subscription_arn = None if pending_subscription else returned_subscription
    state = "pending the recipient's confirmation" if pending_subscription else "already confirmed"
    print(f"Notifies the {'existing' if existed else 'returned'} topic {topic_arn}; the email subscription is {state}")
    if subscription_arn:
        print(f"Subscription ARN: {subscription_arn}")
        print("This confirmed subscription already existed; do not remove it as this run's undo.")
else:
    print("No notification topic given: a replaced alarm keeps its current one; a new alarm's state is visible in CloudWatch and through describe-alarms only")

# Cell 5: Apply the confirmed definition


def alarm_request():
    """The definition the user confirmed, in the shape put-metric-alarm takes."""
    request = {
        "AlarmName": ALARM_NAME,
        "AlarmDescription": f"{ALARM_KIND} alarm on {endpoint_name}" + (f" ({CONFIG_NAME})" if CONFIG_NAME else "")
        + f": {metric_name} {statistic} {kind['comparison']} {THRESHOLD} ({kind['unit']}) over {period} s; {DESCRIPTION_MARK}",
        "Namespace": namespace,
        "MetricName": metric_name,
        "Dimensions": dimensions,
        "Period": period,
        "EvaluationPeriods": EVALUATION_PERIODS,
        "DatapointsToAlarm": DATAPOINTS_TO_ALARM,
        "Threshold": THRESHOLD,
        "ComparisonOperator": kind["comparison"],
        "TreatMissingData": missing_data,
        "ActionsEnabled": True,
    }
    if PERCENTILE.match(statistic):
        request["ExtendedStatistic"] = statistic
    else:
        request["Statistic"] = statistic
    actions = [topic_arn] if topic_arn else list((before or {}).get("AlarmActions") or [])
    if actions:
        request["AlarmActions"] = actions
    return request


if before and not topic_arn and before.get("AlarmActions"):
    print(f"Keeps its current notification topic {before['AlarmActions'][0]}")
requested_alarm = alarm_request()
try:
    cloudwatch.put_metric_alarm(**requested_alarm)
    print(f"{'Replaced' if before else 'Created'} alarm {ALARM_NAME!r}")
except (ClientError, BotoCoreError) as error:
    if rejected_without_retry(error, ("AccessDenied", "AccessDeniedException", "InvalidParameterValue", "InvalidParameterCombination", "MissingParameter", "ValidationError", "LimitExceeded")):
        outcome = f"CloudWatch rejected the put of {ALARM_NAME!r}; correct the reported cause and confirm before a separate write."
    else:
        outcome = f"The put of {ALARM_NAME!r} has an unconfirmed outcome; read it before another write."
    if restore_entry:
        outcome += f" Run-log entry {restore_entry} holds its pre-change definition."
    raise RuntimeError(f"{error_text(error)} {outcome}{leftover()}") from None

# Cell 6: Read the alarm back and record it


def rerun_advice():
    """Re-confirm the current state after an accepted put; preserve its topic without subscribing twice."""
    advice = "read the alarm again, re-confirm the put, and set EXPECTED_ALARM_EXISTS to whether it exists before re-running"
    if NOTIFY_EMAIL and topic_arn:
        advice += f"; use SNS_TOPIC_ARN = {topic_arn!r} and NOTIFY_EMAIL = None to keep this topic without another Subscribe call"
    return advice


def matches_requested_settings(observed):
    """Confirm the operational settings, allowing dimension ordering to differ."""
    if observed is None:
        return False
    for field, expected in requested_alarm.items():
        if field == "AlarmDescription":
            continue
        actual = observed.get(field)
        if field == "Dimensions":
            expected = sorted((d["Name"], d["Value"]) for d in expected)
            actual = sorted((d["Name"], d["Value"]) for d in (actual or []))
        if actual != expected:
            return False
    return (observed.get("AlarmActions") or []) == requested_alarm.get("AlarmActions", [])


try:
    after = None
    for read_attempt in range(3):
        after = current_alarm(cloudwatch, ALARM_NAME)
        confirmed = matches_requested_settings(after)
        print(f"Read-back {read_attempt + 1}/3: {'confirmed' if confirmed else 'not returned' if after is None else 'settings differ'}")
        if confirmed:
            break
        if read_attempt < 2:
            time.sleep(2)
except (ClientError, BotoCoreError) as error:
    raise RuntimeError(
        f"The put of {ALARM_NAME!r} was accepted but reading it back failed, so it is not recorded yet; {rerun_advice()} to"
        f" record it. {error_text(error)}"
    ) from None
if after is None:
    raise RuntimeError(f"{ALARM_NAME!r} was accepted but describe-alarms does not return it yet; {rerun_advice()}.")
if not matches_requested_settings(after):
    raise RuntimeError(f"{ALARM_NAME!r} was accepted but describe-alarms has not confirmed the requested settings; it is not recorded yet; {rerun_advice()}.")
print(f"Name:      {after['AlarmName']}")
print(f"State:     {after['StateValue']} ({after.get('StateReason')})")
print(f"Watches:   {after.get('Namespace')} {after.get('MetricName')} {after.get('ExtendedStatistic') or after.get('Statistic')} over {after.get('Period')} s")
print(f"Fires:     {after.get('ComparisonOperator')} {after.get('Threshold')} in {after.get('DatapointsToAlarm')} of {after.get('EvaluationPeriods')} periods; missing data: {after.get('TreatMissingData')}")
print(f"Notifies:  {after.get('AlarmActions') or 'nothing'}")
print(f"Changed:   {after.get('AlarmConfigurationUpdatedTimestamp')}")
entry_id = write_entry(
    PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
    status=after["StateValue"].lower(), arn=after["AlarmArn"], alarm_name=ALARM_NAME, alarm=after,
    **({"previous_entry": restore_entry} if restore_entry else {}),
)
print(f"Recorded the alarm as returned in run-log entry {entry_id}")
