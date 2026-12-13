"""Print a prompt optimization run's progress as a fixed, plain-words stage table.

Usage:
    python render_run_status.py --execution-arn ARN [--region R]
                                [--baseline-score S] [--time-zone ZONE]
                                [--format markdown|json]

Reads the run's pipeline execution with ListPipelineExecutionSteps and its pipeline
definition with DescribePipelineDefinitionForExecution, and prints:

    | Stage | State | Time |
    |---|---|---|
    | Start model server | ✅ Done | 9m 05s |
    | Check setup | ✅ Done | 2m 05s |
    | Improve prompt | ⏳ Running | 38m 00s so far |
    | Test new prompt | ○ Not started | |
    | Shut down server | ○ Not started | |

    As of 11/13/2026, 12:50 PM PST · [View logs: Improve prompt](...)
    Your current prompt's score (0.949) is reused from its earlier evaluation.

A failed stage reads `❌ Failed` in the table, and a line under it says why, short:

    Why it failed: no free `ml.g6e.xlarge` capacity (InsufficientInstanceCapacity).

The pipeline's steps are grouped into stages a user reads, in pipeline order:

    Start model server  Model, EndpointConfig, Endpoint
    Check setup         Prepare
    Improve prompt      PromptOptimization, Finalize
    Test both prompts   EvaluateInitial, EvaluateOptimized   (both in the definition)
    Test new prompt     EvaluateOptimized                    (EvaluateInitial absent)
    Shut down server    Release

A stage shows only when the pipeline definition has one of its steps (a Bedrock or
reused-endpoint target has no server stages; `none` evaluation has no test stage). A
step the definition has that no stage lists gets a stage of its own, after the rest.

State: ✅ Done (every step of the stage succeeded), ⏳ Running (a step started and the
stage is not done), ❌ Failed, ⏹ Stopped, ○ Not started. Time holds only a
duration: how long a done stage took, or how long a running one has run (`so far`).

Under the table, one line names when the table was read, so a copy in a chat reads as
a snapshot, plus a "View logs" link for each running or failed stage whose step has
logs: a processing job's streams in `/aws/sagemaker/ProcessingJobs`, or an evaluation
job's log group when DescribeJob names one. The server stages get no link: an
endpoint's log group exists only once its container starts, so the link would often
open nothing. For each failed stage a `Why it failed:` line gives the step's reason: a
capacity error names the instance type, any other reason is cut to its first sentence
(at most 160 characters); the agent's own reply carries the full error. Without
EvaluateInitial and with --baseline-score, a line says the
current prompt's score is reused from its earlier evaluation. The `As of` time uses the
format `11/17/2026, 7:56 AM PST`, in the --time-zone zone, or in UTC when none is given
(a sandbox's own zone is usually UTC too, not the user's).

--format markdown (default) prints the table and the lines under it for the chat reply.
--format json prints the same content as data, for a host that draws its own table:
{as_of (ISO 8601, UTC), as_of_text, columns ({key, label} in display order), rows (one
object per stage keyed by column key, plus `status`), logs ({stage, label, href}),
failures ({stage, reason}), notes}: `columns` and `rows` are the shape an A2UI DataTable
takes, as in model-selection's build_shortlist_table.py. Each row's `status` is a stable
key (`done`, `running`, `failed`, `stopped`, `not_started`) for a host that picks its own
badge or color; `state` is the display text.

The agent shows the output verbatim on every status check (overview.md, Launch and
track).

Arguments:
    --execution-arn   the run's pipeline execution ARN (the launch entry's `arn`).
    --region          the run's region; defaults to the region in the ARN.
    --baseline-score  the step-6 score of the current prompt, for `optimized_only` runs.
    --time-zone       the user's IANA time zone (e.g. America/Los_Angeles) for the `As of`
                      line; "" or absent = UTC.
    --format          markdown (default) or json.

Read-only IAM: sagemaker:ListPipelineExecutionSteps,
DescribePipelineDefinitionForExecution, DescribeJob. A DescribeJob failure only drops
that stage's log link.

Exit status: 0 with the table on stdout; 2 with the reason on stderr.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SERVER = "Start model server"
SETUP = "Check setup"
IMPROVE = "Improve prompt"
TEST_BOTH = "Test both prompts"
TEST_NEW = "Test new prompt"
SHUT_DOWN = "Shut down server"
PIPELINE_ORDER = (
    "Model",
    "EndpointConfig",
    "Endpoint",
    "Prepare",
    "PromptOptimization",
    "Finalize",
    "EvaluateInitial",
    "EvaluateOptimized",
    "Release",
)
STAGE_OF = {
    "Model": SERVER,
    "EndpointConfig": SERVER,
    "Endpoint": SERVER,
    "Prepare": SETUP,
    "PromptOptimization": IMPROVE,
    "Finalize": IMPROVE,
    "EvaluateInitial": TEST_BOTH,
    "EvaluateOptimized": TEST_BOTH,
    "Release": SHUT_DOWN,
}

DONE, RUNNING, FAILED, STOPPED, NOT_STARTED = (
    "✅ Done",
    "⏳ Running",
    "❌ Failed",
    "⏹ Stopped",
    "○ Not started",
)
STATUS_KEY = {
    DONE: "done",
    RUNNING: "running",
    FAILED: "failed",
    STOPPED: "stopped",
    NOT_STARTED: "not_started",
}
PROCESSING_LOG_GROUP = "/aws/sagemaker/ProcessingJobs"
REASON_MAX = 160
GENAI_JOB_CATEGORY = "GenAIEvaluation"
LOG_GROUP_KEYS = ("LogGroupName", "LogGroup", "CloudWatchLogGroupName")


class StatusError(ValueError):
    """The execution ARN or a required read is missing or wrong."""


def region_of(execution_arn):
    parts = str(execution_arn).split(":")
    if len(parts) < 6 or parts[2] != "sagemaker" or "/execution/" not in parts[5]:
        raise StatusError(
            f"--execution-arn must be a SageMaker pipeline execution ARN, got " f"{execution_arn!r}"
        )
    return parts[3]


def _console_escape(text):
    # The CloudWatch console's fragment encoding: percent-encode, then `%` becomes `$25`.
    return quote(text, safe="").replace("%", "$25")


def log_group_url(region, group, stream_prefix=None):
    url = (
        f"https://{region}.console.aws.amazon.com/cloudwatch/home?region={region}"
        f"#logsV2:log-groups/log-group/{_console_escape(group)}"
    )
    if stream_prefix:
        url += f"/log-events$3FlogStreamNameFilter$3D{_console_escape(stream_prefix)}"
    return url


def _find_log_group(value):
    """A log group name anywhere in a DescribeJob response, or None."""
    if isinstance(value, dict):
        for key in LOG_GROUP_KEYS:
            if isinstance(value.get(key), str) and value[key]:
                return value[key]
        for child in value.values():
            found = _find_log_group(child)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_log_group(child)
            if found:
                return found
    return None


def eval_job_arn(step):
    """The step's evaluation job as a full Job API ARN (`job/<category>/<name>`), or None."""
    arn = ((step.get("Metadata") or {}).get("Job") or {}).get("Arn")
    if not arn or ":job/" not in arn:
        return None
    prefix, rest = arn.split(":job/", 1)
    return arn if "/" in rest else f"{prefix}:job/{GENAI_JOB_CATEGORY}/{rest}"


def step_log_url(step, region, describe_job):
    """A CloudWatch console link for the step's job logs, or None. Endpoint steps get
    none: their log group exists only once the container starts."""
    metadata = step.get("Metadata") or {}
    processing = (metadata.get("ProcessingJob") or {}).get("Arn")
    if processing:
        return log_group_url(region, PROCESSING_LOG_GROUP, processing.rsplit("/", 1)[-1])
    job = eval_job_arn(step)
    if job:
        try:
            group = _find_log_group(describe_job(job.rsplit("/", 1)[-1]))
        except Exception:  # a failed read only drops the link
            group = None
        if group:
            return log_group_url(region, group)
    return None


def _duration(seconds):
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def _as_datetime(value):
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return None


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def step_order(defined, seen):
    """The steps to show: the known order filtered to the definition, then the rest."""
    names = list(defined) if defined else list(seen)
    ordered = [name for name in PIPELINE_ORDER if name in names]
    return ordered + [name for name in names if name not in PIPELINE_ORDER]


def stages_of(names):
    """[(stage name, [step names])] in pipeline order, for the steps shown."""
    test_name = TEST_BOTH if "EvaluateInitial" in names else TEST_NEW
    stages: list[Any] = []
    for name in names:
        stage = STAGE_OF.get(name, name)
        if stage == TEST_BOTH:
            stage = test_name
        if stages and stages[-1][0] == stage:
            stages[-1][1].append(name)
        else:
            stages.append((stage, [name]))
    return stages


def stage_state(members, latest, now):
    """(state cell, time cell, the stage's active step or None)."""
    steps = [latest[name] for name in members if name in latest]
    statuses = [s.get("StepStatus") or "" for s in steps]
    starts = [t for t in (_as_datetime(s.get("StartTime")) for s in steps) if t]
    ends = [t for t in (_as_datetime(s.get("EndTime")) for s in steps) if t]
    for step, status in zip(steps, statuses):
        if status == "Failed":
            span = (
                _duration(((max(ends) if ends else now) - min(starts)).total_seconds())
                if starts
                else ""
            )
            return FAILED, span, step
    for step, status in zip(steps, statuses):
        if status in ("Stopping", "Stopped"):
            return STOPPED, "", step
    if len(steps) == len(members) and all(s == "Succeeded" for s in statuses):
        span = _duration((max(ends) - min(starts)).total_seconds()) if starts and ends else ""
        return DONE, span, None
    if not steps:
        return NOT_STARTED, "", None
    # Between two steps (one done, the next not listed) no step is active.
    active = next((s for s, st in zip(steps, statuses) if st != "Succeeded"), None)
    span = f"{_duration((now - min(starts)).total_seconds())} so far" if starts else ""
    return RUNNING, span, active


def short_reason(reason, instance_type=None):
    """A failure reason short enough for one line under the table."""
    text = " ".join(str(reason or "").split())
    if not text:
        return "no reason given"
    if "InsufficientInstanceCapacity" in text:
        what = f"`{instance_type}`" if instance_type else "instance"
        return f"no free {what} capacity (InsufficientInstanceCapacity)"
    first = text.split(". ", 1)[0].rstrip(".")
    return first if len(first) <= REASON_MAX else first[: REASON_MAX - 3].rstrip() + "..."


COLUMNS = (
    {"key": "stage", "label": "Stage"},
    {"key": "state", "label": "State"},
    {"key": "time", "label": "Time"},
)


def time_zone(name):
    """The tzinfo for an IANA zone name; "" = UTC."""
    if not name:
        return timezone.utc
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise StatusError(
            f"--time-zone must be an IANA time zone such as " f"America/Los_Angeles, got {name!r}"
        ) from error


def as_of_text(now, tz=None):
    """`11/17/2026, 7:56 AM PST`, in `tz` (None = UTC)."""
    local = now.astimezone(tz or timezone.utc)
    hour = local.hour % 12 or 12
    return (
        f"{local.month}/{local.day}/{local.year}, {hour}:{local.minute:02d} "
        f"{'AM' if local.hour < 12 else 'PM'} {local.tzname() or ''}"
    ).rstrip()


def build(
    steps, defined, region, describe_job, now, baseline_score=None, instance_type=None, tz=None
):
    """The status as data: {as_of, as_of_text, columns, rows, logs, failures, notes}.
    `steps` is ListPipelineExecutionSteps' PipelineExecutionSteps; `defined` the step
    names of the pipeline definition (empty = unknown); `instance_type` the endpoint's,
    when the definition names one; `tz` the zone of `as_of_text` (None = UTC)."""
    latest: dict[Any, Any] = {}
    for step in steps:  # newest first; keep the newest attempt of each step
        latest.setdefault(step.get("StepName"), step)
    names = step_order(defined, latest)
    rows, logs, failures = [], [], []
    for stage, members in stages_of(names):
        state, span, active = stage_state(members, latest, now)
        rows.append({"stage": stage, "state": state, "time": span, "status": STATUS_KEY[state]})
        if active is not None:
            url = step_log_url(active, region, describe_job)
            if url:
                logs.append({"stage": stage, "label": f"View logs: {stage}", "href": url})
            if state == FAILED:
                failures.append(
                    {
                        "stage": stage,
                        "reason": short_reason(
                            active.get("FailureReason"), instance_type if stage == SERVER else None
                        ),
                    }
                )
    notes = []
    if (
        "EvaluateInitial" not in names
        and "EvaluateOptimized" in names
        and baseline_score not in (None, "")
    ):
        notes.append(
            f"Your current prompt's score ({baseline_score}) is reused from "
            "its earlier evaluation."
        )
    return {
        "as_of": now.astimezone(timezone.utc).isoformat(),
        "as_of_text": as_of_text(now, tz),
        "columns": list(COLUMNS),
        "rows": rows,
        "logs": logs,
        "failures": failures,
        "notes": notes,
    }


def to_markdown(status):
    lines = ["| Stage | State | Time |", "|---|---|---|"]
    lines += [
        f"| {_cell(r['stage'])} | {_cell(r['state'])} | {r['time']} |" for r in status["rows"]
    ]
    footer = [
        " · ".join(
            [f"As of {status['as_of_text']}"]
            + [f"[{link['label']}]({link['href']})" for link in status["logs"]]
        )
    ]
    for failure in status["failures"]:
        label = (
            "Why it failed" if len(status["failures"]) == 1 else f"Why {failure['stage']} failed"
        )
        footer.append(f"{label}: {failure['reason']}.")
    footer += status["notes"]
    return "\n".join(lines) + "\n\n" + "\n".join(footer) + "\n"


def render(
    steps,
    defined,
    region,
    describe_job,
    now,
    baseline_score=None,
    instance_type=None,
    fmt="markdown",
    tz=None,
):
    """The status in `fmt`: markdown (table and the lines under it) or json."""
    status = build(steps, defined, region, describe_job, now, baseline_score, instance_type, tz)
    if fmt == "json":
        return json.dumps(status, ensure_ascii=False, indent=2) + "\n"
    return to_markdown(status)


def defined_steps(definition_text):
    try:
        definition = json.loads(definition_text or "{}")
    except ValueError:
        return []
    return [s.get("Name") for s in definition.get("Steps") or [] if s.get("Name")]


def endpoint_instance_type(definition_text):
    """The first production variant's instance type of the EndpointConfig step, or None."""
    try:
        definition = json.loads(definition_text or "{}")
    except ValueError:
        return None
    for step in definition.get("Steps") or []:
        if step.get("Type") == "EndpointConfig" or step.get("Name") == "EndpointConfig":
            for variant in (step.get("Arguments") or {}).get("ProductionVariants") or []:
                if isinstance(variant.get("InstanceType"), str):
                    return variant["InstanceType"]
    return None


def read_run(sagemaker, execution_arn):
    """(steps, defined step names, endpoint instance type) through the injected client."""
    steps: list[Any] = []
    token = None
    while True:
        kwargs = {"PipelineExecutionArn": execution_arn}
        if token:
            kwargs["NextToken"] = token
        page = sagemaker.list_pipeline_execution_steps(**kwargs)
        steps += page.get("PipelineExecutionSteps") or []
        token = page.get("NextToken")
        if not token:
            break
    try:
        definition = sagemaker.describe_pipeline_definition_for_execution(
            PipelineExecutionArn=execution_arn
        ).get("PipelineDefinition")
    except Exception:  # without the definition, show the steps the execution has
        definition = None
    return steps, defined_steps(definition), endpoint_instance_type(definition)


def _client(region):
    import boto3

    return boto3.client("sagemaker", region_name=region)


def main(argv=None, client_factory=_client, now=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--execution-arn", required=True)
    parser.add_argument("--region", default="")
    parser.add_argument("--baseline-score", default="")
    parser.add_argument("--time-zone", default="")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args(argv)
    try:
        region = args.region or region_of(args.execution_arn)
        region_of(args.execution_arn)  # the ARN is checked even when --region is given
        tz = time_zone(args.time_zone)
        sagemaker = client_factory(region)
        steps, defined, instance_type = read_run(sagemaker, args.execution_arn)

        def describe_job(name):
            return sagemaker.describe_job(JobName=name, JobCategory=GENAI_JOB_CATEGORY)

        table = render(
            steps,
            defined,
            region,
            describe_job,
            now or datetime.now(timezone.utc),
            args.baseline_score,
            instance_type,
            args.format,
            tz,
        )
    except StatusError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # the step list could not be read
        print(
            f"error: could not read {args.execution_arn}: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 2
    sys.stdout.write(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
