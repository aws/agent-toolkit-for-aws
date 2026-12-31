# Create, Change, Remove or Restore Alarms

Step 7G of the deployment overview routes the user's alarm request here. Create or replace one CloudWatch alarm with `../../code_templates/monitoring-alarm.py`; delete one with `../../code_templates/monitoring-alarm-delete.py`. Both support notebook or script mode.

## Prerequisites

- A verified `sdk-getting-started` environment; carry its `REGION` from conversation context as Step 4 of [its setup reference](../../../sdk-getting-started/references/sagemaker-python-sdk-setup.md) says.
- Use the account id from conversation context or project files; if absent, silently run `aws sts get-caller-identity --query Account --output text --region <region>` before generation.
- Use § Dependency repair's botocore CloudWatch service model baseline. Before discovery, run `python <skill-root>/references/model-deployment/scripts/alarm_validation.py check-model`. If its required fields are missing, follow § Dependency repair before inspecting restore limits or executing an artifact.
- Read [alarm_validation.py](../../scripts/alarm_validation.py) with the template. Discovery commands use the installed scripts; if they are absent, obtain [Portable Artifact Support](../../../directory-management/references/artifact-support.md)'s separate command-copy approval before discovery. Copies beside a generated notebook or script wait for Step 2's approval.
- The scoped grants in [minimum_iam_policy.md](minimum_iam_policy.md) § Setting up alarms. Quality alarms also use § Reading monitoring configurations and § Reading monitoring results to locate the configuration and inspect its latest summary.
- The common modes and dependency rules in [the deployment code-output guide](../code_output_guide.md), except its install rule: the artifacts install nothing, and boto3/botocore change only through § Dependency repair, which asks first; this workflow's Step 4 identifies its cells.

### Dependency repair

The prerequisite `check-model` command owns model readiness. The alarm artifacts were tested with boto3/botocore 1.43.121; the required version may change with the [CloudWatch service model](https://github.com/boto/botocore/tree/develop/botocore/data/cloudwatch). Record both installed versions with `python -m pip show boto3 botocore`. Select a compatible pair that satisfies the SageMaker Python SDK's requirements before proposing `python -m pip install 'boto3==<boto3-version>' 'botocore==<botocore-version>'`. If no compatible pair provides the model fields, stop before execution and report the recorded versions.

⏸ Ask before installing the selected pair in the verified environment: it changes boto3/botocore, has no AWS charge and needs a process/kernel restart. Run `python -m pip check`, restart, then rerun `check-model`. If installation or compatibility checking fails, stop before execution and propose a rollback to the recorded versions; a reinstall needs approval, followed by `pip check`, restart and the model check.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Alarms beyond the alarm sub-workflow's kinds (composite alarms, anomaly detection)
- Alarms on an inference component's own metric series
- Serving metrics outside the chosen kind's `KINDS` contract, such as `Invocations`
- Notifying a topic in another account from an alarm
- Creating a KMS key
- Changing an SNS topic access policy
- Changing a KMS key access policy
- Creating an unencrypted notification topic
- Creating a new notification subscription with a protocol other than email
- Capturing or restoring alarm tags
- Restoring an alarm after its watched configuration or endpoint disappears
- Removing a notification topic through alarm replacement
- Alarm settings outside [alarm_validation.py](../../scripts/alarm_validation.py)'s put-field filter, including recovery actions, multiple actions, metric math and high-resolution periods

## Principles

1. An alarm watches an aggregate the service publishes; it changes neither endpoint traffic nor monitoring.
2. CloudWatch, SNS and KMS operations use their boto3 service clients; PySDK's SageMaker resource workflows do not cover these services. Monitoring reads follow create-workflow.md Principle 2.
3. Before replacement or deletion, the shared run log holds the definition returned by `describe-alarms`. The result names that entry in `previous_entry`.

### Restore limits

A replace can restore threshold, statistic, period, counts and missing-data treatment. The shared filter identifies settings outside that put workflow; a put refuses them and a delete discloses them before writing. The prerequisite model check requires coverage for advanced settings; a newer API field can require a newer SDK model.

- A put with no new topic choice preserves the current topic; selecting no topic on a new alarm leaves its state in CloudWatch.
- Quality namespace changes follow [quality-alarm-details.md](quality-alarm-details.md) § Confirm missing data and namespace changes.
- After deletion, restoring a definition creates a new alarm state. CloudWatch retains history after deletion ([DescribeAlarmHistory](https://docs.aws.amazon.com/AmazonCloudWatch/latest/APIReference/API_DescribeAlarmHistory.html)).
- The saved `DescribeAlarms` definition contains no alarm tags. This workflow does not capture or restore them; disclose this even when every returned setting fits the put workflow.
- The generated put artifact rereads its watched target before restoring. A quality configuration must still exist with its endpoint source and without a deleting/delete-failed status; a serving endpoint must remain describable. Restoration after that target disappears has no validated workflow here; disclose that before deletion.

Removing an action, recovering tags, restoring fields outside the put filter or restoring after target disappearance follows § Out of Scope's best-effort guidance.

## Choose the alarm kind

The agent recommends a kind and metric from the user's requested signal and the published candidates, then asks the user to confirm them in Step 2. The agent also recommends the values below and confirms them with the user. Fill statistic, period and missing-data treatment explicitly; the generated artifact does not choose defaults.

Read the put template's `KINDS` for serving namespaces, allowed metric names, threshold units and comparison operators before selecting a metric. Use the results workflow's pass-rate definition for quality metrics.

| Kind          | Recommended statistic / missing data | Recommended N of M |
| ------------- | ------------------------------------ | ------------------ |
| `pass-rate`   | `Average` / `missing`                | 1 of 1             |
| `no-scoring`  | `Sum` / `breaching`                  | 2 of 2             |
| `latency`     | `p99` / `notBreaching`               | 1 of 1             |
| `errors`      | `Sum` / `notBreaching`               | 1 of 1             |
| `utilization` | `Average` / `missing`                | 1 of 1             |

`Average` measures typical pass rate or utilization, `Sum` counts scoring events or errors, and `p99` watches tail latency. `missing` keeps absent quality/utilization data visible, `breaching` makes absent scoring the signal, and `notBreaching` avoids serving-traffic alarms during idle periods.

One of one responds to a single breaching period; two of two for `no-scoring` tolerates one delayed run without promising a completion bound. Confirm both N (`DATAPOINTS_TO_ALARM`) and M (`EVALUATION_PERIODS`) for every kind.

CPU/GPU utilization is summed across cores/devices. Serving metric definitions are in the [SageMaker monitoring guide](https://docs.aws.amazon.com/sagemaker/latest/dg/monitoring-cloudwatch.html). Quality coordinates come from the publisher contract rather than a template fallback.

For either quality kind, read [quality-alarm-details.md](quality-alarm-details.md). Quality kinds aggregate the endpoint's monitored traces across inference components; serving kinds watch a production variant. For a request naming a component, disclose that aggregate scope and this workflow's component-series limit, then ⏸ ask whether to watch that endpoint-wide quality or whole-variant serving aggregate before proceeding.

## Step 1: Collect the Target and Definition

Use conversation context and project files before discovery or questions.

- **Quality target:** locate and read the configuration through [status-workflow.md](status-workflow.md) Steps 1–3. Apply the namespace and summary checks in the quality details reference.
- **Serving target:** use the status workflow's endpoint lookup, then `aws sagemaker describe-endpoint --endpoint-name <endpoint> --region <region> --query 'ProductionVariants[].VariantName'`. Enumerate variants and ask which if several exist.
- **Metric availability:** use `aws cloudwatch list-metrics --namespace <namespace> --metric-name <metric> --dimensions <chosen dimensions> --region <region> --max-items 100`. Disclose the 100-item cap and any continuation token. The put artifact separately pages the selected metric name and dimensions; quality lookup spans namespaces to detect a changed namespace and emits only matching namespace names. Offer only an appropriate published serving metric; when none is listed, tell the user availability is unconfirmed and let them choose to wait or create an alarm whose missing-data state may persist. Do not call that state endpoint health.
- **Existing alarms:** use `aws cloudwatch describe-alarms-for-metric --metric-name <metric> --namespace <namespace> --region <region> --dimensions <chosen dimensions>` when finding an alarm to change. For several, the user chooses. Always read the final name with `aws cloudwatch describe-alarms --alarm-names <name> --alarm-types MetricAlarm --region <region>` before confirmation, including a recommended create name. If it exists, show a replacement and ask whether to replace it or choose a free name.

| Request                                     | Action                                                                                                                                              |
| ------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| Create an alarm                             | Recommend `<watched-name>-<kind>` (plus the serving metric) and confirm; use the put template                                                       |
| Change an existing alarm                    | Use the put template with that name; confirm the current → new fields and the read definition's `AlarmConfigurationUpdatedTimestamp`                |
| Delete an alarm                             | Use the delete template with its name and `AlarmConfigurationUpdatedTimestamp`                                                                      |
| Restore an earlier definition               | Inspect its `previous_entry` using the saved-restore command below; fill a put from the returned `alarm` fields within Restore limits, then confirm |
| Change what a response must achieve to pass | Step 7D, rather than an alarm                                                                                                                       |

For a put:

- Collect the threshold in the metric's unit and retain the user's original wording; § Choose the alarm kind gives the counts.
- Serving metrics: recommend a 300-second period to reduce reactions to brief traffic spikes, and ask whether faster alerting is needed.
- Quality metrics: derive the proposed period from the read schedule. A `rate()` interval is the period. Of the `cron()` forms, `cron(M * * * ? *)`, a fixed minute of every hour such as `cron(0 * * * ? *)`, is 3600 seconds; `cron(0/N * * * ? *)`, with N a divisor of 60, is N × 60; `cron(M H * * ? *)`, a fixed time of every day, is 86400. For any other `cron()`, ask for the intended interval.
- Confirm the period and fill its explicit seconds value.

The generated artifact checks the resulting evaluation span before notification work; [alarm-troubleshooting.md](alarm-troubleshooting.md) owns that API limit and recovery.

For replacement or deletion, inspect the selected alarm before confirmation:

```bash
python <skill-root>/references/model-deployment/scripts/alarm_validation.py restore-limits --region <region> --alarm-name <name>
```

For a saved restore, inspect exactly one existing run-log definition without writing an intermediate artifact:

```bash
python <skill-root>/references/directory-management/scripts/run_log.py list --project-dir <project-dir> --id <entry-id> | python <skill-root>/references/model-deployment/scripts/alarm_validation.py restore-limits --region <region> --from-run-log
```

The command returns the selected `alarm` definition and settings outside the put workflow. When `settings_not_restored` is nonempty, a replacement or saved restore cannot use the put template; show the refused settings and use § Out of Scope's best-effort guidance instead of requesting put approval. For deletion, disclose § Restore limits and those settings before confirmation. Dependency readiness is established in Prerequisites.

### Notification choice

Recommend an existing encrypted same-account/region topic and confirm, using [notification-details.md](notification-details.md) to discover and inspect it first. Alternatives are email or no new topic choice; Restore limits owns the latter's effect.

⏸ Ask only for unresolved choices and wait.

## Step 2: Summarize and Confirm

Present the confirmed values: account/region; alarm name and watched target; metric/namespace/dimensions; the statistic and the kind's comparison (which side of the threshold breaches); threshold in the API unit (and original unit if converted); period/counts; missing-data treatment; notification choice. For a replace, show changed fields as current → new and identify what stays fixed, and name the read definition's `AlarmConfigurationUpdatedTimestamp` the put requires unchanged (a definition changed since this read stops the put).

- For a delete, identify the current definition and all § Restore limits, including the tag limitation; provide the full definition on request.
- For a replace or delete, disclose that the full existing alarm definition, including its free-text description and action ARNs, is saved in the project's run log for restore. It may contain sensitive customer data: protect the project files accordingly and do not commit `run-log.jsonl` to a shared repository.
- For an unlisted quality series, carry forward the consequence and choice from the quality details.
- The name and description identify the alarm; this project's run log records it. It has no SageMaker project tag.
- Reference the settled notification details instead of repeating their full explanation. Include any unresolved delivery limitation, immediate email effect and independent cleanup consequence from [notification-details.md](notification-details.md).
- For email, ask the user to confirm, without echoing it, that `ALARM_NOTIFY_EMAIL` holds the address of someone authorized to receive this endpoint's operational alerts.
- For a new encrypted topic, carry forward minimum_iam_policy.md's unverified scoped-caller creation authorization and the choice to use an inspected existing topic or attempt creation with that limitation.
- Include the adjacent helper files and writer that Step 3 will copy, with [Portable Artifact Support](../../../directory-management/references/artifact-support.md)'s overwrite and undo consequences. Apply Prerequisites for any earlier approved dependency repair.

**Cost:** creating or keeping a standard-resolution CloudWatch alarm incurs monthly charges; SNS usage beyond its free allowance and a customer-managed KMS key can also incur charges. Deleting stops the alarm's ongoing charge but leaves independent notification resources. No endpoint traffic or scoring is added. Link the pricing pages: <https://aws.amazon.com/cloudwatch/pricing/>, <https://aws.amazon.com/sns/pricing/> and <https://aws.amazon.com/kms/pricing/>.

**Undo:** for a create, delete the alarm; for a replace or delete, use Step 1's inspection commands and § Restore limits. Notification effects have the independent cleanup limits above.

⏸ Finish the turn with this summary and wait for an explicit yes, as create-workflow.md Step 2 requires. No script or notebook cells are written before that response.

## Step 3: Generate the Code

After approval, prepare the required modules under `SKILL.md` § Packaged scripts and fill the chosen template's placeholders; unquoted values use Python literals. The delete template needs only rows marked **both**.

| Placeholder                                     | Template | Value                                                                                                                                                                                                                                                                                                                |
| ----------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[REGION]`                                      | both     | Verified region, e.g. `us-west-2`                                                                                                                                                                                                                                                                                    |
| `[ACCOUNT_ID]`                                  | both     | Account from the prerequisite lookup, e.g. `123456789012`                                                                                                                                                                                                                                                            |
| `[ALARM_NAME]`                                  | both     | Confirmed name, e.g. `claims-quality-pass-rate`                                                                                                                                                                                                                                                                      |
| `[EXPECTED_UPDATE_TIME]`                        | both     | Unquoted. The exact `AlarmConfigurationUpdatedTimestamp` string from the confirmed CLI read, in quotes, retaining fractional seconds and timezone, in `YYYY-MM-DDTHH:mm:ss.ffffff±hh:mm` form, e.g. `"2026-01-01T00:00:00.123456+00:00"`; a mismatch stops a delete or a replace. `None` only for a put that creates |
| `[EXPECTED_ALARM_EXISTS]`                       | put      | `False` for a confirmed free name, `True` for a replace; the runtime read must agree                                                                                                                                                                                                                                 |
| `[ALARM_KIND]`                                  | put      | A kind from § Choose the alarm kind, e.g. `pass-rate`                                                                                                                                                                                                                                                                |
| `[METRIC_NAME]`                                 | put      | Required quoted metric name, e.g. `"ModelLatency"`; quality names come from their confirmed contract                                                                                                                                                                                                                 |
| `[METRIC_NAMESPACE]`                            | put      | Required quoted namespace: the confirmed metric-publisher contract for quality kinds, or the selected serving kind's `KINDS[ALARM_KIND]["namespace"]`, e.g. `"AWS/SageMaker"` for latency/errors; never `None`                                                                                                       |
| `[QUALITY_DIMENSION_NAMES]`                     | put      | Quality kinds: the two verified or customer-supplied dimension names in endpoint/configuration order; `["synthetic_endpoint_key", "synthetic_config_key"]` is only a substitution example, never a publisher contract. Serving kinds: unquoted `None`                                                                |
| `[ALLOW_NAMESPACE_CHANGE]`                      | put      | Unquoted `True` only after confirming the namespace-only replacement in quality-alarm-details.md; otherwise `False`                                                                                                                                                                                                  |
| `[CONFIG_NAME]`, `[ENDPOINT_NAME]`              | put      | Unquoted: quality config name in quotes and endpoint `None`, or serving endpoint in quotes and config `None`; e.g. `"claims-quality"` / `"claims-endpoint"`                                                                                                                                                          |
| `[VARIANT_NAME]`                                | put      | Unquoted: confirmed variant in quotes, e.g. `"AllTraffic"`; `None` for the endpoint's only variant                                                                                                                                                                                                                   |
| `[STATISTIC]`                                   | put      | Quoted confirmed statistic, e.g. `"Average"` or `"p99"`; no implicit default                                                                                                                                                                                                                                         |
| `[THRESHOLD]`                                   | put      | Unquoted number in the template's unit, e.g. `0.7` for 70% pass rate or `1000000` for one second of latency                                                                                                                                                                                                          |
| `[PERIOD_SECONDS]`                              | put      | Confirmed integer seconds, a positive multiple of 60, e.g. `300`; required for every kind                                                                                                                                                                                                                            |
| `[EVALUATION_PERIODS]`, `[DATAPOINTS_TO_ALARM]` | put      | Unquoted positive integers, e.g. `3`, `2` for two of three                                                                                                                                                                                                                                                           |
| `[TREAT_MISSING_DATA]`                          | put      | Quoted confirmed policy: `"missing"`, `"notBreaching"`, `"breaching"` or `"ignore"`                                                                                                                                                                                                                                  |
| `[SNS_TOPIC_ARN]`                               | put      | Unquoted: same-account/region topic ARN in quotes, e.g. `"arn:aws:sns:us-west-2:123456789012:sagemaker-quality"`; `None` for email or no topic                                                                                                                                                                       |
| `[NOTIFY_EMAIL]`                                | put      | Unquoted: `os.environ["ALARM_NOTIFY_EMAIL"]` after confirmation, or `None`; the notification reference owns environment setup                                                                                                                                                                                        |
| `[SNS_TOPIC_NAME]`                              | put      | Unquoted: confirmed inspected name in quotes, e.g. `"sagemaker-quality"`; required for email, otherwise `None`                                                                                                                                                                                                       |
| `[SNS_KMS_KEY_ID]`                              | put      | Unquoted: the notification reference's settled key ARN (recommended), key id or customer alias as a string; the runtime resolves its ARN before creation, e.g. `"arn:aws:kms:us-west-2:123456789012:key/1234abcd-12ab-34cd-56ef-1234567890ab"`, or `None` under that reference's choice                              |
| `[ALLOW_UNENCRYPTED_TOPIC]`                     | put      | Unquoted `True` only for notification-details.md's confirmed existing-topic choice; otherwise `False`                                                                                                                                                                                                                |
| `[PROJECT_DIR]`                                 | both     | Project path, e.g. `/work/projects/claims`; its run log holds the definitions                                                                                                                                                                                                                                        |
| `[RUN_LOG_WRITER_DIR]`                          | both     | Absolute artifact directory containing every copied helper and writer, e.g. `/work/projects/claims/notebooks`; use the same directory for their module-identity checks                                                                                                                                               |
| `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]`         | both     | Step and iteration from `../../../directory-management/overview.md` § Run Log; use an alarm step, e.g. `set-up-alarm` or `delete-alarm`, with iteration `0`                                                                                                                                                          |

Use the template unchanged apart from those substitutions so the executed validation, privacy and partial-effect guards remain intact. A retry can send another confirmation or apply a definition against changed state, so obtain a new confirmation before changing values or retrying a mutation.

## Step 4: Run and Report

Use the common code-output guide to run put Cells 1–6 or delete Cells 1–4 in order in the verified environment. Report the definition returned by `describe-alarms`; an accepted write is followed by at most three read-back attempts, with two seconds between reads. A put is recorded only after the requested operational settings are returned; a delete is recorded only after absence is returned. Writes are never repeated by that read-back loop.

| Result              | Report                                                                             |
| ------------------- | ---------------------------------------------------------------------------------- |
| `INSUFFICIENT_DATA` | The alarm exists but has no evaluated verdict yet; do not call it health or a pass |
| `OK` or `ALARM`     | Its state and `StateReason`; a replace retains old state until evaluation          |
| Deleted             | The alarm is absent; name the last-definition run-log entry                        |

Relay every warning. If execution stops early or partially fails, read [alarm-troubleshooting.md](alarm-troubleshooting.md) before proposing recovery.
