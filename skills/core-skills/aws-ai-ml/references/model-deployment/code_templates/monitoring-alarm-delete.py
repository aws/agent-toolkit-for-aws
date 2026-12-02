# Cell 0 [markdown]: Delete an Alarm and Preserve Its Last Definition

# Cell 1: Setup

# Use the verified dependency from alarm-workflow.md Prerequisites; no implicit package changes.

# Cell 2: Configuration

import os
import re
import time
from botocore.exceptions import BotoCoreError, ClientError
from pathlib import Path

REGION = "[REGION]"
ACCOUNT_ID = "[ACCOUNT_ID]"
ALARM_NAME = "[ALARM_NAME]"
EXPECTED_UPDATE_TIME = [EXPECTED_UPDATE_TIME]  # the confirmed definition's AlarmConfigurationUpdatedTimestamp in quotes
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]

for label, value in (
    ("REGION", REGION), ("ALARM_NAME", ALARM_NAME),
    ("PROJECT_DIR", PROJECT_DIR), ("RUN_LOG_WRITER_DIR", RUN_LOG_WRITER_DIR), ("RUN_LOG_STEP", RUN_LOG_STEP),
):
    if not isinstance(value, str) or not value.strip() or value.startswith("["):
        raise ValueError(f"{label} must be filled from the confirmed alarm and project.")
if not re.fullmatch(r"\d{12}", ACCOUNT_ID):
    raise ValueError("ACCOUNT_ID must be the verified 12-digit account id.")
if not isinstance(RUN_LOG_ITERATION, int) or isinstance(RUN_LOG_ITERATION, bool) or RUN_LOG_ITERATION < 0:
    raise ValueError("RUN_LOG_ITERATION must be a whole number, 0 or more.")
os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

import alarm_validation
if Path(alarm_validation.__file__).resolve() != (Path(RUN_LOG_WRITER_DIR) / "alarm_validation.py").resolve():
    raise RuntimeError("A different alarm_validation module is loaded; restart with the copied support modules.")
from alarm_validation import (
    check_cloudwatch_model, confirmed_update_time, restore_gaps, api_error_text as error_text, rejected_without_retry,
    RESTORE_TAG_LIMIT,
)

expected_updated = confirmed_update_time(EXPECTED_UPDATE_TIME)

# Cell 3: Read and preserve the confirmed definition

import boto3

cloudwatch = boto3.client("cloudwatch", region_name=REGION)
check_cloudwatch_model(cloudwatch, for_put=False)

# Use the bundled shared writer's fixed module name.
import run_log
if Path(run_log.__file__).resolve() != (Path(RUN_LOG_WRITER_DIR) / "run_log.py").resolve():
    raise RuntimeError("A different run_log module is loaded; restart with the copied support modules.")
from run_log import read_entries, write_entry


try:
    caller = boto3.client("sts", region_name=REGION).get_caller_identity()
except (ClientError, BotoCoreError) as error:
    raise RuntimeError(f"Verifying the caller failed; nothing was deleted. {error_text(error)}") from None
if caller.get("Account") != ACCOUNT_ID:
    raise RuntimeError("The caller account differs from confirmation; nothing was deleted. Verify the environment and confirm again.")


def read_alarm():
    return cloudwatch.describe_alarms(AlarmNames=[ALARM_NAME], AlarmTypes=["MetricAlarm"]).get("MetricAlarms", [])


try:
    found = read_alarm()
except (ClientError, BotoCoreError) as error:
    raise RuntimeError(f"Reading the alarm failed; nothing was deleted. {error_text(error)}") from None
before = found[0] if found else None
held = [
    entry for entry in read_entries(PROJECT_DIR, kind="artifact")
    if entry.get("alarm_name") == ALARM_NAME and (entry.get("arn") or "").split(":")[3:5] == [REGION, ACCOUNT_ID]
]
if before and before.get("AlarmConfigurationUpdatedTimestamp") != expected_updated:
    raise RuntimeError("The alarm definition changed since confirmation; nothing was deleted. Read it again and confirm.")
restore_entry = None
if before:
    gaps = restore_gaps(before, cloudwatch)
    print(f"Restore limits: settings not restored: {', '.join(gaps) if gaps else 'none'}. {RESTORE_TAG_LIMIT}")
    restore_entry = write_entry(
        PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
        status=before["StateValue"].lower(), arn=before["AlarmArn"], alarm_name=ALARM_NAME, alarm=before,
        **({"previous_entry": held[-1]["id"]} if held else {}),
    )
    print(f"The current definition of {ALARM_NAME!r} is held by run-log entry {restore_entry}; the configuration or endpoint it watched is not read.")

# Cell 4: Delete and verify the result

if before:
    try:
        cloudwatch.delete_alarms(AlarmNames=[ALARM_NAME])
    except (ClientError, BotoCoreError) as error:
        if rejected_without_retry(error, ("AccessDenied", "AccessDeniedException", "InvalidParameterValue", "InvalidParameterCombination", "MissingParameter", "ValidationError")):
            outcome = "CloudWatch rejected the delete; correct the reported cause and confirm before a separate write."
        else:
            outcome = f"The delete of {ALARM_NAME!r} has an unconfirmed outcome; read it before another write."
        raise RuntimeError(f"{error_text(error)} {outcome} Run-log entry {restore_entry} holds its pre-change definition.") from None
    try:
        for read_attempt in range(3):
            after = read_alarm()
            print(f"Read-back {read_attempt + 1}/3: {'still returned' if after else 'deletion confirmed'}")
            if not after:
                break
            if read_attempt < 2:
                time.sleep(2)
    except (ClientError, BotoCoreError) as error:
        raise RuntimeError(
            f"The delete of {ALARM_NAME!r} was accepted but reading it back failed, so the removal is not recorded; run-log entry"
            f" {restore_entry} holds its last definition. {error_text(error)}"
        ) from None
    if after:
        raise RuntimeError(f"{ALARM_NAME!r} is still returned after the delete; read its current definition and ask the user before another delete.")
    entry_id = write_entry(
        PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
        status="deleted", arn=before["AlarmArn"], alarm_name=ALARM_NAME, previous_entry=restore_entry,
    )
    print(f"Alarm {ALARM_NAME!r} is deleted; run-log entry {restore_entry} holds its last definition (recorded as entry {entry_id}).")
elif held and held[-1].get("status") != "deleted":
    entry_id = write_entry(
        PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
        status="deleted", arn=held[-1]["arn"], alarm_name=ALARM_NAME, previous_entry=held[-1]["id"],
    )
    print(f"No metric alarm named {ALARM_NAME!r} exists in {REGION}; its removal is recorded now (entry {entry_id}, last definition in {held[-1]['id']}).")
else:
    print(f"No metric alarm named {ALARM_NAME!r} exists in {REGION}; nothing to delete.")
