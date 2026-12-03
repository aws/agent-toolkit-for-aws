# Cell 0 [markdown]: Change a Model-Quality Monitoring Configuration

# Cell 1: Setup

# Use the verified sdk-getting-started environment; do not install or upgrade packages here.

# Cell 2: Configuration and validation

import json
import os
import time
import uuid
from pathlib import Path

# KEEP leaves a field as the configuration has it now; an update must change at least one field.
KEEP = "keep"

# The values the user confirmed. A leftover placeholder, a NEW_ENABLED that is not a boolean, or a pause or resume
# combined with another change stops this cell before any AWS call. Cell 4 verifies a new criteria version before
# the update; the service validates schedule and sampling ranges.
REGION = "[REGION]"
CONFIG_NAME = "[CONFIG_NAME]"
NEW_EVAL_CRITERIA_ARN = [NEW_EVAL_CRITERIA_ARN]
NEW_SAMPLING_PERCENTAGE = [NEW_SAMPLING_PERCENTAGE]
NEW_MAX_RECORDS = [NEW_MAX_RECORDS]
NEW_SCHEDULE_EXPRESSION = [NEW_SCHEDULE_EXPRESSION]
NEW_ROLE_ARN = [NEW_ROLE_ARN]
NEW_ENABLED = [NEW_ENABLED]
PROJECT_DIR = "[PROJECT_DIR]"
# Run log: the pre-change configuration and the read-back after the change are entries written through
# the run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]

# Minted once per generated file: repeated submissions reuse the token. Cell 4 still checks criteria eligibility.
CLIENT_TOKEN = str(uuid.uuid4())

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

CHANGES = {
    "EvalCriteriaArn": NEW_EVAL_CRITERIA_ARN,
    "SamplingPercentage": NEW_SAMPLING_PERCENTAGE,
    "MaxRecords": NEW_MAX_RECORDS,
    "ScheduleExpression": NEW_SCHEDULE_EXPRESSION,
    "RoleArn": NEW_ROLE_ARN,
    "Enabled": NEW_ENABLED,
}


def validate_config():
    """Catch an unfilled placeholder and a malformed pause or resume; the service validates the rest."""
    for label, value in (
        ("REGION", REGION),
        ("CONFIG_NAME", CONFIG_NAME),
        ("PROJECT_DIR", PROJECT_DIR),
        ("RUN_LOG_WRITER_DIR", RUN_LOG_WRITER_DIR),
        ("RUN_LOG_STEP", RUN_LOG_STEP),
    ):
        if not isinstance(value, str) or not value.strip() or value.startswith("["):
            raise ValueError(f"{label} is not filled in (got {value!r}).")
    for label, value in CHANGES.items():
        if isinstance(value, str) and value.startswith("["):
            raise ValueError(f"The new {label} value is not filled in (got {value!r}); use KEEP to leave it as it is.")
    if NEW_ENABLED != KEEP and not isinstance(NEW_ENABLED, bool):
        raise ValueError(f"NEW_ENABLED must be True, False, or KEEP (got {NEW_ENABLED!r}).")
    if NEW_ENABLED != KEEP and any(value != KEEP for label, value in CHANGES.items() if label != "Enabled"):
        raise ValueError("A pause or resume changes nothing else: set every other NEW_ value to KEEP and make that change separately.")
    if all(value == KEEP for value in CHANGES.values()):
        raise ValueError("Every NEW_ value is KEEP, so there is nothing to change.")


validate_config()
changed = sorted(label for label, value in CHANGES.items() if value != KEEP)
print(f"Change to {CONFIG_NAME!r} in {REGION} validated: {', '.join(changed)}.")

# Cell 3: Read the current configuration and find the run-log entry that holds it

import boto3
from botocore.exceptions import ClientError

MONITORING_OPERATIONS = (
    "GetModelMonitorConfig",
    "UpdateModelMonitorConfig",
)

try:
    import run_log
    from run_log import read_entries, write_entry
except ImportError as error:  # a module missing, or present without the expected name
    if error.name != "run_log":
        raise
    raise RuntimeError(
        "The approved artifact bundle is not importable. Copy every support module this artifact imports "
        "beside it; start the notebook kernel in that directory and restart after copying."
    ) from None
if Path(run_log.__file__).resolve() != (Path(RUN_LOG_WRITER_DIR) / "run_log.py").resolve():
    raise RuntimeError("The writer is not the approved artifact copy; restart from the artifact directory.")
if NEW_EVAL_CRITERIA_ARN != KEEP:
    try:
        import criteria_validation
    except ImportError as error:  # a module missing, or present without the expected name
        if error.name != "criteria_validation":
            raise
        raise RuntimeError(
            "The approved artifact bundle is not importable. Copy every support module this artifact imports "
            "beside it; start the notebook kernel in that directory and restart after copying."
        ) from None
    if Path(criteria_validation.__file__).resolve() != (Path(RUN_LOG_WRITER_DIR) / "criteria_validation.py").resolve():
        raise RuntimeError("The criteria helper is not the approved artifact copy; restart from the artifact directory.")

sagemaker = boto3.client("sagemaker", region_name=REGION)


def check_service_model(client):
    """The monitoring operations need a boto3 release that includes them."""
    missing = [op for op in MONITORING_OPERATIONS if op not in client.meta.service_model.operation_names]
    if missing:
        raise RuntimeError(
            f"The installed boto3 lacks the monitoring operations: {', '.join(missing)}; nothing was changed. "
            "Upgrade boto3 and botocore in this environment, then run this again in a new Python process (in a notebook, restart the kernel)."
        )


def get_config(client, name):
    """Return the configuration as the API has it, or raise when it does not exist."""
    try:
        return client.get_model_monitor_config(ModelMonitorConfigNameOrArn=name)
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "")
        if code in ("ResourceNotFound", "ResourceNotFoundException"):
            raise RuntimeError(f"The configuration {name!r} was not found in this region.") from error
        raise




def pre_change_entry(config):
    """The id of the run-log entry whose `config` is this configuration at its current Version: the
    create or update entry that recorded it. When there is none (it was created or changed outside this
    project), the read is recorded now, so a restore can read it from the run log."""
    held = [
        e for e in read_entries(PROJECT_DIR, kind="artifact")
        if e.get("arn") == config["ModelMonitorConfigArn"]
        and isinstance(e.get("config"), dict) and e["config"].get("Version") == config.get("Version")
    ]
    if held:
        return held[-1]["id"]
    return write_entry(
        PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
        status=config["Status"].lower(), arn=config["ModelMonitorConfigArn"],
        config_name=config["ModelMonitorConfigName"], config=config,
    )


check_service_model(sagemaker)
current = get_config(sagemaker, CONFIG_NAME)
if current["Status"] in ("Deleting", "DeleteFailed"):
    raise RuntimeError(f"{CONFIG_NAME!r} is {current['Status']}; a configuration being removed is not changed.")
if "EvalCriteria" not in current.get("EvaluationConfig", {}):
    raise RuntimeError(f"{CONFIG_NAME!r} has no EvalCriteria in its EvaluationConfig, which this template does not change.")
if NEW_ENABLED != KEEP and current["Status"] not in ("Active", "Inactive"):
    raise RuntimeError(f"{CONFIG_NAME!r} is {current['Status']}; only an Active or Inactive configuration is paused or resumed.")
restore_entry = pre_change_entry(current)
print(f"Current version {current.get('Version')} ({current['Status']}) is held by run-log entry {restore_entry}")

# Cell 4: Apply the change


def merged_request(config):
    """Carry every current value, replace the confirmed ones, and send only the fields that differ."""
    criteria = dict(config["EvaluationConfig"]["EvalCriteria"])
    sampling = dict(criteria.get("Sampling") or {})
    if NEW_EVAL_CRITERIA_ARN != KEEP:
        criteria["EvalCriteriaArn"] = NEW_EVAL_CRITERIA_ARN
        criteria.pop("EvalCriteriaVersion", None)  # a new ARN carries its own version
    if NEW_SAMPLING_PERCENTAGE != KEEP:
        sampling["SamplingPercentage"] = NEW_SAMPLING_PERCENTAGE
    if NEW_MAX_RECORDS != KEEP:
        if NEW_MAX_RECORDS is None:
            sampling.pop("MaxRecords", None)
        else:
            sampling["MaxRecords"] = NEW_MAX_RECORDS
    criteria["Sampling"] = sampling
    evaluation = {"EvalCriteria": criteria}
    schedule = {"ScheduleExpression": NEW_SCHEDULE_EXPRESSION if NEW_SCHEDULE_EXPRESSION != KEEP else config["ScheduleConfig"]["ScheduleExpression"]}
    role = NEW_ROLE_ARN if NEW_ROLE_ARN != KEEP else config["RoleArn"]

    request = {"ModelMonitorConfigNameOrArn": config["ModelMonitorConfigName"], "ClientToken": CLIENT_TOKEN}
    if evaluation != config["EvaluationConfig"]:
        request["EvaluationConfig"] = evaluation
    if schedule != config["ScheduleConfig"]:
        request["ScheduleConfig"] = schedule
    if role != config["RoleArn"]:
        request["RoleArn"] = role
    if NEW_ENABLED != KEEP and NEW_ENABLED != (config["Status"] == "Active"):
        request["Enabled"] = NEW_ENABLED
    if set(request) == {"ModelMonitorConfigNameOrArn", "ClientToken"}:
        raise RuntimeError("The confirmed values equal the current configuration; there is nothing to update.")
    return request


def check_new_criteria(client, config):
    """Require the confirmed Hub version to remain Available before repointing."""
    if NEW_EVAL_CRITERIA_ARN == KEEP:
        return
    current_parts = config["ModelMonitorConfigArn"].split(":", 5)
    hub, content_type, name, version = criteria_validation.hub_coordinates(
        NEW_EVAL_CRITERIA_ARN, region=REGION, account_id=current_parts[4], partition=current_parts[1],
    )
    try:
        content = client.describe_hub_content(
            HubName=hub, HubContentType=content_type,
            HubContentName=name, HubContentVersion=version,
        )
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "Unknown")
        if code in ("ResourceNotFound", "ResourceNotFoundException"):
            raise RuntimeError(f"The criteria {NEW_EVAL_CRITERIA_ARN} was not found in this region; monitoring was not updated.") from None
        raise RuntimeError(f"Criteria read failed ({code}); monitoring was not updated. Verify the target and access.") from None
    status = content.get("HubContentStatus")
    if status != "Available":
        raise RuntimeError(f"The criteria {NEW_EVAL_CRITERIA_ARN!r} is {status!r}, not Available; monitoring was not updated.")
    if content.get("HubContentArn") != NEW_EVAL_CRITERIA_ARN or content.get("HubContentVersion") != version:
        raise RuntimeError("The Hub read returned different criteria coordinates; monitoring was not updated.")
    try:
        criteria_validation.monitoring_criteria(content)
    except ValueError as error:
        raise ValueError(f"The new criteria cannot be used; monitoring was not updated. {error}") from None


def update_config(client, request):
    """Call Update once; on a service error, report its code and message as returned."""
    try:
        return client.update_model_monitor_config(**request)
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "")
        message = error.response.get("Error", {}).get("Message", "")
        raise RuntimeError(f"{code}: {message} Nothing was changed.") from error


check_new_criteria(sagemaker, current)
update_response = update_config(sagemaker, merged_request(current))
print(f"Update accepted: {update_response.get('ModelMonitorConfigArn')} is now version {update_response.get('Version')}")

# Cell 5: Wait for a final state and read the configuration back

# A paused configuration's steady state is Inactive (UpdateModelMonitorConfigResponse.Status in the model), so a
# pause, or an update that leaves one paused, ends there.
TERMINAL_STATES = {"Active", "Inactive", "Failed"}
POLL_SECONDS = 15
TIMEOUT_SECONDS = 600


def wait_for_final_state(client, name, poll_seconds=POLL_SECONDS, timeout_seconds=TIMEOUT_SECONDS):
    """Poll Get until Active, Inactive, or Failed; return the last Get response either way."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        config = client.get_model_monitor_config(ModelMonitorConfigNameOrArn=name)
        print(f"Status: {config['Status']}")
        if config["Status"] in TERMINAL_STATES or time.monotonic() >= deadline:
            return config
        time.sleep(poll_seconds)


def report(before, after):
    """Print the configuration as the API returned it, with the fields that changed."""
    print(f"Name:     {after.get('ModelMonitorConfigName')}")
    print(f"Status:   {before.get('Status')} -> {after.get('Status')}")
    if after.get("StatusReason"):
        print(f"Reason:   {after['StatusReason']}")
    print(f"Version:  {before.get('Version')} -> {after.get('Version')}")
    for label, key in (("Criteria", "EvaluationConfig"), ("Schedule", "ScheduleConfig"), ("Role", "RoleArn")):
        marker = "changed" if before.get(key) != after.get(key) else "unchanged"
        print(f"{label + ':':<9} {json.dumps(after.get(key), default=str)} ({marker})")
    print(f"Updated:  {after.get('UpdatedAt')}")


final_config = wait_for_final_state(sagemaker, CONFIG_NAME)
report(current, final_config)
if final_config.get("Version") != current.get("Version") or final_config["Status"] == "Failed":
    # The run log records the result before any error is raised; the entry names the one that holds
    # the pre-change configuration (Cell 3) instead of copying it.
    entry_id = write_entry(
        PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
        status=final_config["Status"].lower(), arn=final_config.get("ModelMonitorConfigArn"),
        config_name=CONFIG_NAME, config=final_config, previous_entry=restore_entry,
    )
    print(f"Recorded the configuration as returned in run-log entry {entry_id}")
else:
    print(f"Version unchanged; the read-back is not recorded, and run-log entry {restore_entry} still holds the configuration.")
if final_config["Status"] == "Failed":
    raise RuntimeError(f"{CONFIG_NAME!r} is Failed. StatusReason: {final_config.get('StatusReason')}")
if final_config["Status"] == "Updating":
    print(f"Still Updating after {TIMEOUT_SECONDS} seconds.")
