"""Collect the facts needed to explain a monitoring configuration that is not scoring.

Read-only: the script lists and describes the endpoint's monitoring configurations, reads the endpoint's
status and trace-capture settings, finds which of its log groups hold its traces and its results stream,
and checks that each configuration's criteria is readable and its role exists. It changes nothing and
draws no conclusions; the diagnosis sub-workflow interprets the result.

Usage:
    from collect_monitoring_status import collect_monitoring_status

    facts = collect_monitoring_status("my-endpoint", "us-west-2")
    # One configuration only:
    facts = collect_monitoring_status("my-endpoint", "us-west-2", config_name="my-endpoint-quality")

Each step is independent: a failure, whether the service refused the call or the call never reached it, is
recorded under "errors" and the other steps still run.

Requires boto3 and botocore from the verified SDK environment, and an unchanged sibling copy of
criteria_validation.py (SKILL.md, Packaged scripts).
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

try:
    from criteria_validation import hub_coordinates, monitoring_criteria
except ImportError as error:  # a module missing, or present without the expected name
    if error.name != "criteria_validation":
        raise
    raise RuntimeError(
        "The approved artifact bundle is not importable. Copy every support module this artifact imports "
        "beside it; start the notebook kernel in that directory and restart after copying."
    ) from None

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

MONITORING_OPERATIONS = ("ListModelMonitorConfigs", "GetModelMonitorConfig")
# The only MonitoringSource form this skill handles; target.type and target.name report it for the diagnosis tables.
TARGET_TYPE = "SageMakerEndpoint"
RESULTS_STREAM = "sm-eval-results"
# DescribeLogStreams pages (50 streams each) listed per log group when looking for trace streams.
MAX_PAGES = 10


def collect_monitoring_status(
    endpoint_name: str,
    region: str,
    *,
    config_name: str | None = None,
) -> dict[str, Any]:
    """Collect monitoring configurations, endpoint state, trace capture, log groups, criteria, and role facts.

    Args:
        endpoint_name: The SageMaker endpoint name.
        region: AWS region where the endpoint is deployed.
        config_name: Describe only this configuration (name or ARN) instead of every configuration
            on the endpoint.

    Returns:
        Dict with keys: service_model, configurations, target, log_groups, criteria, roles,
        errors, collected_at.
    """
    if not endpoint_name or not region:
        raise ValueError("endpoint_name and region are required")

    sagemaker = boto3.client("sagemaker", region_name=region)
    logs = boto3.client("logs", region_name=region)
    iam = boto3.client("iam", region_name=region)

    errors: list[str] = []
    service_model = _check_service_model(sagemaker)
    configurations: list[dict[str, Any]] = []
    if not service_model["missing_operations"]:
        configurations = _collect_configurations(sagemaker, endpoint_name, config_name, errors)

    target = _describe_target(sagemaker, endpoint_name, errors)
    log_groups = _check_log_groups(logs, endpoint_name, errors)
    # The configuration's own ARN supplies the account and partition, so this check does not depend on DescribeEndpoint.
    criteria_scopes = {
        c["eval_criteria_arn"]: c.get("arn") for c in configurations if c.get("eval_criteria_arn")
    }
    criteria = [
        _check_criteria(sagemaker, arn, errors, region=region, scope_arn=criteria_scopes[arn])
        for arn in sorted(criteria_scopes)
    ]
    roles = [
        _check_role(iam, arn, errors)
        for arn in sorted({c["role_arn"] for c in configurations if c.get("role_arn")})
    ]

    return {
        "service_model": service_model,
        "configurations": configurations,
        "target": target,
        "log_groups": log_groups,
        "criteria": criteria,
        "roles": roles,
        "errors": errors,
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }


def _check_service_model(client) -> dict[str, Any]:
    """The monitoring operations and DescribeEndpoint's TracingConfig need a boto3 release that includes them."""
    model = client.meta.service_model
    missing = [op for op in MONITORING_OPERATIONS if op not in model.operation_names]
    fields = (
        []
        if "TracingConfig" in model.operation_model("DescribeEndpoint").output_shape.members
        else ["DescribeEndpoint.TracingConfig"]
    )
    return {
        "available": not missing and not fields,
        "missing_operations": missing,
        "missing_fields": fields,
    }


def _collect_configurations(client, endpoint_name, config_name, errors) -> list[dict[str, Any]]:
    """List → Get for every configuration on the endpoint, or Get for the one named."""
    names: list[str] = []
    if config_name:
        names = [config_name]
    else:
        kwargs: dict[str, Any] = {"TargetType": TARGET_TYPE, "TargetName": endpoint_name}
        try:
            while True:
                page = client.list_model_monitor_configs(**kwargs)
                names.extend(
                    s["ModelMonitorConfigName"] for s in page.get("ModelMonitorConfigSummaries", [])
                )
                if not page.get("NextToken"):
                    break
                kwargs["NextToken"] = page["NextToken"]
        except (ClientError, BotoCoreError) as error:
            errors.append(f"ListModelMonitorConfigs failed: {_message(error)}")
            return []

    configurations = []
    for name in names:
        try:
            config = client.get_model_monitor_config(ModelMonitorConfigNameOrArn=name)
        except (ClientError, BotoCoreError) as error:
            errors.append(f"GetModelMonitorConfig failed for {name}: {_message(error)}")
            continue
        criteria = (config.get("EvaluationConfig") or {}).get("EvalCriteria") or {}
        sampling = criteria.get("Sampling") or {}
        configurations.append(
            {
                "name": config.get("ModelMonitorConfigName"),
                "arn": config.get("ModelMonitorConfigArn"),
                "status": config.get("Status"),
                "status_reason": config.get("StatusReason"),
                "version": config.get("Version"),
                "schedule_expression": (config.get("ScheduleConfig") or {}).get(
                    "ScheduleExpression"
                ),
                "eval_criteria_arn": criteria.get("EvalCriteriaArn"),
                "sampling_percentage": sampling.get("SamplingPercentage"),
                "max_records": sampling.get("MaxRecords"),
                "role_arn": config.get("RoleArn"),
                "created_at": _iso(config.get("CreatedAt")),
                "updated_at": _iso(config.get("UpdatedAt")),
            }
        )
    return configurations


def _describe_target(client, endpoint_name, errors) -> dict[str, Any]:
    """Endpoint status plus its trace-capture settings.

    DescribeEndpoint's TracingConfig is the only fact about whether traces are captured; the log groups say
    only where traces have landed. `available` is False when the response has no TracingConfig (the installed
    model lacks it, or the endpoint has none).
    """
    target: dict[str, Any] = {
        "type": TARGET_TYPE,
        "name": endpoint_name,
        "endpoint_name": endpoint_name,
    }
    try:
        endpoint = client.describe_endpoint(EndpointName=endpoint_name)
    except (ClientError, BotoCoreError) as error:
        errors.append(f"DescribeEndpoint failed: {_message(error)}")
        return target
    target["status"] = target["endpoint_status"] = endpoint.get("EndpointStatus")
    target["arn"] = endpoint.get("EndpointArn")
    target["endpoint_config_name"] = endpoint.get("EndpointConfigName")
    target["tracing"] = _tracing_facts(endpoint.get("TracingConfig"))
    return target


def _tracing_facts(tracing) -> dict[str, Any]:
    if tracing is None:
        return {"available": False}
    return {
        "available": True,
        "enable_tracing": bool(tracing.get("EnableTracing")),
        "sampling_percentage": tracing.get("InitialSamplingPercentage"),
    }


def _endpoint_log_groups(endpoint_name) -> list[str]:
    """The two log groups an endpoint's traces and monitoring results can be in, in the order they are checked.

    Hosting writes traces as `<variant>/<instance-id>/traces` streams, into the dedicated `/traces` group or into
    the endpoint's own log group beside the model server's logs; the scoring runs write the results stream to
    either.
    """
    return [
        f"/aws/sagemaker/Endpoints/{endpoint_name}/traces",
        f"/aws/sagemaker/Endpoints/{endpoint_name}",
    ]


def _check_log_groups(logs, endpoint_name, errors) -> dict[str, Any]:
    """Which of the endpoint's log groups exist, and where its traces and its results stream were last written.

    A group's existence says nothing about trace capture: the endpoint's own group holds the model server's
    logs as well, and the dedicated `/traces` group is created before any trace is written. Only a stream
    named `.../traces` counts as a trace. Whether traces are captured at all is `target.tracing`, read from
    the endpoint. An `exists` is None, not False, when a read it depends on failed or stopped early, and
    `complete` is False then, so an unread fact is never an absence and a found stream is called the newest
    only when every group was read; the three reads of a group land in `errors` on their own.
    """
    checked = [{"name": name, "exists": False} for name in _endpoint_log_groups(endpoint_name)]
    newest_trace: tuple[str, int] | None = None
    newest_results: tuple[str, int] | None = None
    traces_unread = results_unread = False
    for group in checked:
        name = group["name"]
        try:
            if not _log_group_exists(logs, name):
                continue
            group["exists"] = True
        except (ClientError, BotoCoreError) as error:
            errors.append(f"CloudWatch Logs lookup failed for {name}: {_message(error)}")
            group["exists"] = None
            traces_unread = results_unread = True
            continue
        try:
            for stream in logs.describe_log_streams(
                logGroupName=name, logStreamNamePrefix=RESULTS_STREAM
            ).get("logStreams", []):
                if stream.get("logStreamName") == RESULTS_STREAM:
                    newest_results = _newer(newest_results, name, stream)
        except (ClientError, BotoCoreError) as error:
            errors.append(
                f"CloudWatch Logs results-stream lookup failed for {name}: {_message(error)}"
            )
            results_unread = True
        try:
            streams, listed = _trace_streams(logs, name)
            for stream in streams:
                newest_trace = _newer(newest_trace, name, stream)
            if listed is not None:
                errors.append(
                    f"CloudWatch Logs listing of {name} stopped after {listed} streams without a trace stream; older streams were not read"
                )
                traces_unread = True
        except (ClientError, BotoCoreError) as error:
            errors.append(f"CloudWatch Logs stream listing failed for {name}: {_message(error)}")
            traces_unread = True
    return {
        "checked": checked,
        "traces": _stream_facts(newest_trace, traces_unread),
        "results_stream": {"name": RESULTS_STREAM, **_stream_facts(newest_results, results_unread)},
    }


def _stream_facts(newest, unread) -> dict[str, Any]:
    """`exists` is True when a stream was found, None when none was found and a read it depends on failed, else False;
    `complete` is False when any read it depends on failed, so a found stream may not be the newest.
    """
    return {
        "exists": True if newest else (None if unread else False),
        "log_group": newest[0] if newest else None,
        "last_event_at": _epoch_ms(newest[1]) if newest else None,
        "complete": not unread,
    }


def _newer(current, log_group_name, stream):
    """The (group, last event) pair of the stream written most recently; a stream with no event counts as oldest."""
    last = stream.get("lastEventTimestamp") or 0
    return (log_group_name, last) if current is None or last > current[1] else current


def _log_group_exists(logs, name) -> bool:
    """DescribeLogGroups matches by prefix, so the endpoint's own group also lists its `/traces` group and any
    endpoint whose name extends this one; only an exact name counts. Results are ASCII-sorted by name, so the
    exact name, the shortest match, is on the first page whenever it exists."""
    groups = logs.describe_log_groups(logGroupNamePrefix=name).get("logGroups", [])
    return any(group.get("logGroupName") == name for group in groups)


def _trace_streams(logs, log_group_name) -> tuple[list[dict[str, Any]], int | None]:
    """The group's `.../traces` streams, newest write first, and how many streams were listed when the page cap
    stopped the listing without one (None when the listing was complete).

    DescribeLogStreams cannot match a suffix, so streams are listed newest-first until one is found or the page cap
    is reached; the cap bounds an endpoint with years of instance churn.
    """
    kwargs: dict[str, Any] = {
        "logGroupName": log_group_name,
        "orderBy": "LastEventTime",
        "descending": True,
        "limit": 50,
    }
    listed = 0
    for _ in range(MAX_PAGES):
        page = logs.describe_log_streams(**kwargs)
        streams = page.get("logStreams", [])
        listed += len(streams)
        traces = [s for s in streams if s.get("logStreamName", "").endswith("/traces")]
        if traces or not page.get("nextToken"):
            return traces, None
        kwargs["nextToken"] = page["nextToken"]
    return [], listed


def _check_criteria(client, arn, errors, *, region, scope_arn) -> dict[str, Any]:
    """Whether the configuration's criteria is a readable criteria document, its schema, and its scorer and per-sample
    condition counts. `gate_reason` is the helper's message when the create and update templates would stop on that
    criteria.

    Uses the same reader as the create and update templates; those separately guard availability before a write.
    `scope_arn` is the configuration's own ARN: it supplies the account and partition the criteria must share.
    """
    facts: dict[str, Any] = {"arn": arn, "found": None}
    scope_parts = str(scope_arn or "").split(":", 5)
    if len(scope_parts) != 6 or scope_parts[2:4] != ["sagemaker", region]:
        facts["reason"] = (
            "The configuration ARN was not returned, so the criteria's account and region cannot be checked."
        )
        return facts
    try:
        hub, content_type, name, version = hub_coordinates(
            arn,
            region=region,
            account_id=scope_parts[4],
            partition=scope_parts[1],
        )
    except ValueError as error:
        facts["reason"] = str(error)
        errors.append(f"Criteria ARN {arn}: {error}")
        return facts
    try:
        content = client.describe_hub_content(
            HubName=hub, HubContentType=content_type, HubContentName=name, HubContentVersion=version
        )
    except (ClientError, BotoCoreError) as error:
        if _code(error) in ("ResourceNotFound", "ResourceNotFoundException"):
            facts["found"] = False
            return facts
        errors.append(f"DescribeHubContent failed for {arn}: {_message(error)}")
        return facts
    facts["status"] = content.get("HubContentStatus")
    if content.get("HubContentArn") != arn:
        facts["reason"] = "DescribeHubContent returned a different or missing ARN."
        errors.append(f"DescribeHubContent did not confirm the exact criteria ARN {arn}")
        return facts
    facts["found"] = True
    try:
        read = monitoring_criteria(content, gate=False)
    except ValueError as error:
        facts["reason"] = str(error)
        return facts
    facts["schema_version"] = read["schema_version"]
    facts.update(
        scorer_count=len(read["scorers"]), per_sample_condition_count=len(read["conditions"])
    )
    try:
        monitoring_criteria(content)
    except ValueError as error:
        facts["gate_reason"] = str(error)
    return facts


def _check_role(iam, role_arn, errors) -> dict[str, Any]:
    """Whether the monitoring role still exists; None when it could not be read. Its trust and permissions are not judged here."""
    facts: dict[str, Any] = {"arn": role_arn, "exists": False}
    role_name = role_arn.rsplit("/", 1)[-1]
    try:
        iam.get_role(RoleName=role_name)
        facts["exists"] = True
    except (ClientError, BotoCoreError) as error:
        if _code(error) != "NoSuchEntity":
            facts["exists"] = None
            errors.append(f"GetRole failed for {role_arn}: {_message(error)}")
    return facts


def _error(error) -> dict[str, str]:
    """The service's Error block; empty for a BotoCoreError (a connection or timeout failure has none)."""
    return (getattr(error, "response", None) or {}).get("Error", {})


def _code(error) -> str:
    return _error(error).get("Code", "")


# A denial names the caller's session or user, often a person's address; the relayed text keeps the action and the
# resource, so a role ARN is left as it is.
_CALLER = re.compile(
    r"arn:aws[a-z-]*:(?:sts::\d{12}:(?:assumed-role|federated-user)|iam::\d{12}:user)/\S+"
)


def _message(error) -> str:
    """The service's message with the caller redacted, or the exception text when the service sent none (an unknown
    operation sends none)."""
    return _CALLER.sub("<caller>", _error(error).get("Message") or str(error))


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


def _epoch_ms(value):
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat() if value else None
