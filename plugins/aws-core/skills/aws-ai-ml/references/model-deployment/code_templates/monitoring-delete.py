# Cell 0 [markdown]: Turn Off Model-Quality Monitoring (Delete a Configuration)

# Cell 1: Setup

# Use the verified sdk-getting-started environment; do not install or upgrade packages here.

# Cell 2: Configuration and validation

import os
from pathlib import Path
import time

# The values the user confirmed. A leftover placeholder stops this cell before any AWS call.
REGION = "[REGION]"
CONFIG_NAME = "[CONFIG_NAME]"
PROJECT_DIR = "[PROJECT_DIR]"
# Run log: the configuration before the delete and the delete's result are entries written through the
# run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")


def validate_config():
    """Catch a quoted placeholder the agent left unfilled."""
    for label, value in (
        ("REGION", REGION),
        ("CONFIG_NAME", CONFIG_NAME),
        ("PROJECT_DIR", PROJECT_DIR),
        ("RUN_LOG_WRITER_DIR", RUN_LOG_WRITER_DIR),
        ("RUN_LOG_STEP", RUN_LOG_STEP),
    ):
        if not isinstance(value, str) or not value.strip() or value.startswith("["):
            raise ValueError(f"{label} is not filled in (got {value!r}).")


validate_config()
print(f"Deletion of {CONFIG_NAME!r} in {REGION} validated.")

# Cell 3: Read the configuration and find the run-log entry that holds it

import boto3
from botocore.exceptions import ClientError

MONITORING_OPERATIONS = (
    "GetModelMonitorConfig",
    "DeleteModelMonitorConfig",
)
NOT_FOUND = ("ResourceNotFound", "ResourceNotFoundException")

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

sagemaker = boto3.client("sagemaker", region_name=REGION)


def check_service_model(client):
    """The monitoring operations need a boto3 release that includes them."""
    missing = [op for op in MONITORING_OPERATIONS if op not in client.meta.service_model.operation_names]
    if missing:
        raise RuntimeError(
            f"The installed boto3 lacks the monitoring operations: {', '.join(missing)}; nothing was deleted. "
            "Upgrade boto3 and botocore in this environment, then run this again in a new Python process (in a notebook, restart the kernel)."
        )


def get_config_or_none(client, name):
    """Return the configuration as the API has it, or None when it does not exist."""
    try:
        return client.get_model_monitor_config(ModelMonitorConfigNameOrArn=name)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code", "") in NOT_FOUND:
            return None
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
current = get_config_or_none(sagemaker, CONFIG_NAME)
if current is None:
    raise RuntimeError(f"The configuration {CONFIG_NAME!r} was not found in this region; there is nothing to delete.")
# Its `config` holds everything needed to recreate the configuration later (name, target, criteria,
# schedule, sampling, role).
restore_entry = pre_change_entry(current)
print(f"{CONFIG_NAME!r} is {current['Status']} (version {current.get('Version')}); run-log entry {restore_entry} holds it")

# Cell 4: Delete the monitoring configuration


def delete_config(client, name):
    """Call Delete once; on a service error, report its code and message as returned."""
    try:
        client.delete_model_monitor_config(ModelMonitorConfigNameOrArn=name)
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "")
        message = error.response.get("Error", {}).get("Message", "")
        raise RuntimeError(f"{code}: {message} The configuration was not deleted.") from error


delete_config(sagemaker, CONFIG_NAME)
print(f"Delete accepted for {CONFIG_NAME!r}; scheduled runs stop once it is gone.")

# Cell 5: Wait until the configuration is gone

POLL_SECONDS = 15
TIMEOUT_SECONDS = 600


def wait_until_gone(client, name, poll_seconds=POLL_SECONDS, timeout_seconds=TIMEOUT_SECONDS):
    """Poll Get until it returns ResourceNotFound (deleted) or the status is DeleteFailed; None means gone."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        config = get_config_or_none(client, name)
        if config is None:
            return None
        print(f"Status: {config['Status']}")
        if config["Status"] == "DeleteFailed" or time.monotonic() >= deadline:
            return config
        time.sleep(poll_seconds)


final_config = wait_until_gone(sagemaker, CONFIG_NAME)
# The run log records the result before any error is raised; the entry names the one that holds the
# configuration as it was (Cell 3), with its `arn` and `config_name`, instead of copying them.
entry_id = write_entry(
    PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
    status="deleted" if final_config is None else final_config["Status"].lower(),
    previous_entry=restore_entry,
)
print(f"Recorded the result in run-log entry {entry_id}")
if final_config is None:
    print(f"{CONFIG_NAME!r} is deleted. Scores it already wrote to CloudWatch remain.")
    print(f"To turn monitoring back on, recreate it from the `config` of run-log entry {restore_entry}.")
elif final_config["Status"] == "DeleteFailed":
    raise RuntimeError(f"{CONFIG_NAME!r} is DeleteFailed. StatusReason: {final_config.get('StatusReason')}")
else:
    print(f"Still {final_config['Status']} after {TIMEOUT_SECONDS} seconds.")
