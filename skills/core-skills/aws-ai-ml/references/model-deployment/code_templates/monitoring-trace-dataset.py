# Cell 0 [markdown]: Put the Traces Model-Quality Monitoring Flagged into a SageMaker Dataset

# Cell 1: Setup

# boto3 and the SageMaker SDK (sagemaker v3, for DataSet) come from sdk-getting-started; do not install or
# upgrade them here.

# Cell 2: Configuration and validation

import json
import os
from pathlib import Path
import re
import time
from datetime import datetime, timezone

# The values the user confirmed. A leftover placeholder stops this cell before any AWS call.
REGION = "[REGION]"
ENDPOINT_NAME = "[ENDPOINT_NAME]"
# The endpoint's trace log groups, as the results read found them: the group holding the span streams and the
# group holding the sm-eval-results stream (usually the same one), e.g. ["/aws/sagemaker/Endpoints/my-endpoint"]
LOG_GROUPS = [LOG_GROUPS]
# "named": exactly the traces in TRACE_IDS. "failed": every trace in the range that failed a pass condition.
SELECTION = "[SELECTION]"
TRACE_IDS = [TRACE_IDS]
# "failed" only: the pass conditions whose failure counts (aws.sagemaker.evaluation.output values); [] for any
CONDITION_NAMES = [CONDITION_NAMES]
# The one configuration whose results are read, in quotes, or None for every configuration's
CONFIG_NAME = [CONFIG_NAME]
# The range the traces were flagged in, epoch seconds UTC
RANGE_START = [RANGE_START]
RANGE_END = [RANGE_END]
DATASET_NAME = "[DATASET_NAME]"
# "create": a new dataset, so the name must be free. "add": a new version of an existing Custom JSONL dataset.
DATASET_ACTION = "[DATASET_ACTION]"
# The active project's ProjectId in quotes, or the unquoted None when there is none
PROJECT_ID = [PROJECT_ID]
PROJECT_DIR = "[PROJECT_DIR]"
# Run log: the registered dataset is recorded through the run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]

os.environ["AWS_DEFAULT_REGION"] = REGION

# The only values spliced into a query: trace ids (named, or read from a record), condition names and the configuration name, each checked against its shape first.
TRACE_ID = re.compile(r"^[0-9a-f]{32}$")
CONDITION_NAME = re.compile(r"^[A-Za-z0-9_.:/-]{1,128}$")
# The service's rule for a monitoring configuration's name.
CONFIGURATION_NAME = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,127}$")
# The Hub content name rule; a dataset is Hub content.
HUB_CONTENT_NAME = re.compile(r"^[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}$")
# A denial names the caller's session or user, often a person's address; the run-log entry of a failed registration
# keeps the rest of the message.
CALLER = re.compile(r"arn:aws[a-z-]*:(?:sts::\d{12}:(?:assumed-role|federated-user)|iam::\d{12}:user)/\S+")
TRACES_PER_QUERY = 100  # ids per query: the query string stays short, and a result stays under the row cap while a trace has fewer than 100 result events
QUERY_DEADLINE_SECONDS = 600  # a query still running after this is given up: the range is too wide for one query
# How far past the range to look for results a run stored when it scored them (results-workflow.md § Result events): enough for a schedule of up to a day.
LATE_RESULT_SECONDS = 25 * 3600
# The same ceiling as the dataset-import template's local-file path (the SDK itself takes files up to 1 GB); a larger set
# needs a shorter range or a new dataset.
MAX_FILE_BYTES = 50 * 1024 * 1024
FILE_LIMIT = f"{MAX_FILE_BYTES // (1024 * 1024)} MB"  # the only place the limit is spelled out; the stop messages read it


def validate_config():
    """Catch a placeholder the agent left unfilled or a value no query or import should ever see."""
    for label, value in (
        ("REGION", REGION),
        ("ENDPOINT_NAME", ENDPOINT_NAME),
        ("SELECTION", SELECTION),
        ("DATASET_NAME", DATASET_NAME),
        ("DATASET_ACTION", DATASET_ACTION),
        ("PROJECT_DIR", PROJECT_DIR),
        ("RUN_LOG_WRITER_DIR", RUN_LOG_WRITER_DIR),
        ("RUN_LOG_STEP", RUN_LOG_STEP),
    ):
        if not isinstance(value, str) or not value.strip() or value.startswith("["):
            raise ValueError(f"{label} is not filled in (got {value!r}).")
    if PROJECT_ID is not None and (not isinstance(PROJECT_ID, str) or not PROJECT_ID.strip() or PROJECT_ID.startswith("[") or " " in PROJECT_ID):
        raise ValueError(f"PROJECT_ID is not filled in (got {PROJECT_ID!r}); it is the unquoted None only when no project is active.")
    if not isinstance(LOG_GROUPS, list) or not LOG_GROUPS or not all(isinstance(g, str) and g.startswith("/") for g in LOG_GROUPS):
        raise ValueError(f"LOG_GROUPS must list the endpoint's trace log groups (got {LOG_GROUPS!r}).")
    if SELECTION not in ("named", "failed"):
        raise ValueError(f'SELECTION must be "named" or "failed", got {SELECTION!r}.')
    if not isinstance(TRACE_IDS, list) or not all(isinstance(t, str) and TRACE_ID.fullmatch(t) for t in TRACE_IDS):
        raise ValueError("TRACE_IDS must be a list of trace ids of 32 lowercase hexadecimal characters.")
    if SELECTION == "named" and not TRACE_IDS:
        raise ValueError('SELECTION "named" takes at least one trace id.')
    if SELECTION == "failed" and TRACE_IDS:
        raise ValueError('SELECTION "failed" takes no TRACE_IDS: it selects every trace that failed a pass condition in the range.')
    if not isinstance(CONDITION_NAMES, list) or not all(isinstance(c, str) and CONDITION_NAME.fullmatch(c) for c in CONDITION_NAMES):
        raise ValueError(f"CONDITION_NAMES must be a list of pass-condition names (letters, digits, `_ . : / -`; got {CONDITION_NAMES!r}).")
    if CONFIG_NAME is not None and not (isinstance(CONFIG_NAME, str) and CONFIGURATION_NAME.fullmatch(CONFIG_NAME)):
        raise ValueError(f"CONFIG_NAME must be a monitoring configuration's name (a letter, then up to 127 letters, digits, `-` or `_`) or the unquoted None (got {CONFIG_NAME!r}).")
    if not (isinstance(RANGE_START, int) and isinstance(RANGE_END, int) and 0 < RANGE_START < RANGE_END):
        raise ValueError(f"RANGE_START and RANGE_END must be epoch seconds with the start before the end (got {RANGE_START!r}, {RANGE_END!r}).")
    if len(DATASET_NAME) > 63 or not HUB_CONTENT_NAME.fullmatch(DATASET_NAME):
        raise ValueError(f"DATASET_NAME {DATASET_NAME!r} is not a valid dataset name: letters, digits and hyphens, starting and ending with a letter or digit, up to 63 characters.")
    if DATASET_ACTION not in ("create", "add"):
        raise ValueError(f'DATASET_ACTION must be "create" or "add", got {DATASET_ACTION!r}.')
    if not isinstance(RUN_LOG_ITERATION, int) or isinstance(RUN_LOG_ITERATION, bool) or RUN_LOG_ITERATION < 0:
        raise ValueError(f"RUN_LOG_ITERATION must be a whole number, 0 or more (got {RUN_LOG_ITERATION!r}).")


validate_config()
LOG_GROUPS = list(dict.fromkeys(LOG_GROUPS))
print(f"{SELECTION} traces of {ENDPOINT_NAME!r} in {REGION} -> dataset {DATASET_NAME!r} ({DATASET_ACTION}) validated.")

# Cell 3: Read the records with CloudWatch Logs Insights (read-only)

import boto3
from sagemaker.core import Attribution, set_attribution

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# The SDK and the run-log writer are imported before the first query, so a missing one stops the run before it bills a read.
from sagemaker.ai_registry.air_hub import AIRHub
from sagemaker.ai_registry.dataset import DataSet
from sagemaker.core.helper.session_helper import Session


# CloudWatch Logs has no SDK class, so the records are read through boto3; the dataset is registered with the SDK (Cell 4).
logs = boto3.client("logs", region_name=REGION)
try:
    import run_log
    from run_log import write_entry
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
dataset_session = Session(boto_session=boto3.Session(region_name=REGION), sagemaker_client=sagemaker)
INSIGHTS_ROW_CAP = 10000  # one page of results, the most this template reads from a query
# An endpoint's spans are the records of its .../traces streams; an "invoke" span carries no aws.genai.span_kind.
SPAN_QUERY = "fields @message | filter @logStream like /\\/traces$/ and ispresent(spanId)"
# A trace's results are gen_ai.evaluation.result events, each naming its configuration and its run's window; CONFIG_NAME keeps every read to its own.
EVENTS = '@logStream = "sm-eval-results" and eventName = "gen_ai.evaluation.result"'
if CONFIG_NAME is not None:
    EVENTS += f' and `attributes.aws.sagemaker.model_monitor.config_name` = "{CONFIG_NAME}"'
EVENT_QUERY = f"fields @timestamp, @message | filter {EVENTS}"
# A failed pass condition, as the offer's count query filters it (trace-dataset-workflow.md Step 1).
FAILED_FILTER = ' | filter `attributes.aws.sagemaker.evaluation.role` = "PASS_CONDITION" and `attributes.gen_ai.evaluation.score.label` = "fail"'
# One row for each run with results in the stretch read: its window, and when the last of them was stored.
STORED_QUERY = f"filter {EVENTS} | stats max(@timestamp) as stored by `attributes.aws.sagemaker.evaluation.window_start` as window_start, `attributes.aws.sagemaker.evaluation.window_end` as window_end"
FINISHED = ("Complete", "Failed", "Cancelled", "Timeout", "Unknown")


def query_rows(query, start, end):
    """Run one Logs Insights query from `start` to `end`, epoch seconds, and return its rows, each as {field: value}."""
    query_id = logs.start_query(
        logGroupNames=LOG_GROUPS, startTime=start, endTime=end, queryString=query, limit=INSIGHTS_ROW_CAP
    )["queryId"]
    deadline = time.time() + QUERY_DEADLINE_SECONDS
    while True:
        result = logs.get_query_results(queryId=query_id)
        print(f"  query {query_id}: {result['status']}")
        if result["status"] in FINISHED:
            break
        if time.time() > deadline:
            raise RuntimeError(f"Query {query_id} is still {result['status']} after {QUERY_DEADLINE_SECONDS} seconds; shorten the range and re-run.")
        time.sleep(2)
    if result["status"] != "Complete":
        raise RuntimeError(f"Query {query_id} ended {result['status']}; nothing was written.")
    rows = [{field["field"]: field["value"] for field in row} for row in result["results"]]
    if len(rows) >= INSIGHTS_ROW_CAP:
        raise RuntimeError(
            f"The query hit the row cap ({INSIGHTS_ROW_CAP} rows), the most this template reads from a query, so the range or the batch "
            "may hold more records than were read; shorten the range or select fewer traces, and re-run so that no trace is silently left out."
        )
    return rows


def epoch(text):
    """A record's ISO-8601 time as epoch seconds; a time with no zone (a query row's @timestamp) is UTC."""
    moment = datetime.fromisoformat(text)
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()


def late_results_end():
    """The end of the result reads: the range's end, or the last time a run whose window overlaps the range stored a result after that window."""
    end = RANGE_END
    for row in query_rows(STORED_QUERY, RANGE_END + 1, RANGE_END + LATE_RESULT_SECONDS):
        try:
            window_start, window_end, stored = (epoch(row[field]) for field in ("window_start", "window_end", "stored"))
        except (KeyError, TypeError, ValueError):
            continue
        if window_start < RANGE_END and RANGE_START < window_end < stored:
            end = max(end, int(stored) + 1)
    return end


def of_the_range(row, event):
    """Whether a result event can be of a trace served in the range: its run's window overlaps it, and it is not stored after the range inside that window."""
    try:
        window_start, window_end = (epoch(event["attributes"][f"aws.sagemaker.evaluation.window_{edge}"]) for edge in ("start", "end"))
        return window_start < RANGE_END and RANGE_START < window_end and not RANGE_END + 1 <= epoch(row["@timestamp"]) <= window_end
    except (KeyError, TypeError, ValueError):
        return False


def run_query(query, trace_ids=None, results=False):
    """One query over the range, by trace id when given: its records, and the count of rows that are not JSON objects. A `results` query runs to results_end and keeps what of_the_range() accepts."""
    if trace_ids:
        query += " | filter traceId in [" + ", ".join(f'"{trace_id}"' for trace_id in trace_ids) + "]"
    records, unparsable = [], 0
    for row in query_rows(query, RANGE_START, results_end if results else RANGE_END):
        try:
            record = json.loads(row["@message"])
        except (KeyError, ValueError):
            record = None
        if not isinstance(record, dict):
            unparsable += 1
        elif isinstance(record.get("traceId"), str) and (not results or of_the_range(row, record)):
            records.append(record)
    return records, unparsable


results_end = late_results_end()
if results_end > RANGE_END:
    print(f"A run stored results after its window ended: results are read to {datetime.fromtimestamp(results_end, timezone.utc).isoformat()}.")

# The failed set is decided on the server; then each selected trace's events and spans are read by id, in batches, so other traces never fill a read.
unparsable = 0
if SELECTION == "named":
    selected = list(dict.fromkeys(TRACE_IDS))
else:
    failed_query = EVENT_QUERY + FAILED_FILTER
    if CONDITION_NAMES:
        failed_query += " | filter `attributes.aws.sagemaker.evaluation.output` in [" + ", ".join(f'"{name}"' for name in CONDITION_NAMES) + "]"
    failed_events, unparsable = run_query(failed_query, results=True)
    failed = sorted({event["traceId"] for event in failed_events})
    selected = [trace_id for trace_id in failed if TRACE_ID.fullmatch(trace_id)]
    if not failed:
        raise RuntimeError(f"No failed condition was found in the range{' among the listed conditions' if CONDITION_NAMES else ''}, so there is nothing to put in a dataset.")
    if len(selected) < len(failed):
        print(f"Skipped {len(failed) - len(selected)} failed trace(s) whose traceId is not a 32-character lowercase hexadecimal id.")
    if not selected:
        raise RuntimeError("Every failed trace was skipped for its traceId, so there is nothing to put in a dataset.")
print(f"Selected {len(selected)} trace(s); reading their result events and span records in batches of {TRACES_PER_QUERY}.")

events_by_trace, spans_by_trace, bytes_read = {}, {}, 0
for start in range(0, len(selected), TRACES_PER_QUERY):
    batch = selected[start : start + TRACES_PER_QUERY]
    events, unparsable_events = run_query(EVENT_QUERY, batch, results=True)
    spans, unparsable_spans = run_query(SPAN_QUERY, batch)
    unparsable += unparsable_events + unparsable_spans
    for by_trace, records in ((events_by_trace, events), (spans_by_trace, [span for span in spans if "spanId" in span])):
        for record in records:
            by_trace.setdefault(record["traceId"], []).append(record)
            bytes_read += len(json.dumps(record, separators=(",", ":")))
    if bytes_read > MAX_FILE_BYTES:
        raise RuntimeError(f"The dataset file would be over the {FILE_LIMIT} file limit; shorten the range or select fewer traces, and re-run.")

lines, traces_without_spans = [], []
def nanos(record, key):
    """The record's timestamp as an integer. OTLP/JSON writes 64-bit integers as strings, and a record may lack the field,
    so the sort key is made numeric here rather than compared as read."""
    try:
        return int(record.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def line_order(event):
    """A line's results in one order: by configuration and run, the scorer outputs before the pass conditions, each by name."""
    keys = ("aws.sagemaker.model_monitor.config_name", "aws.sagemaker.evaluation.window_start", "aws.sagemaker.evaluation.role", "gen_ai.evaluation.name")
    return [str(event["attributes"].get(key, "")) for key in keys]


for trace_id in selected:
    spans = sorted(spans_by_trace.get(trace_id, []), key=lambda span: nanos(span, "startTimeUnixNano"))
    if not spans:
        traces_without_spans.append(trace_id)
        continue
    evaluations = sorted(events_by_trace.get(trace_id, []), key=line_order)
    lines.append({"traceId": trace_id, "spans": spans, "evaluations": evaluations})

# Counts only: the prompts and responses go into the dataset, not into this output.
without_results = sum(1 for line in lines if not line["evaluations"])
print(f"{len(lines)} trace(s) with span records, {without_results} of them with no result event; {len(traces_without_spans)} without a span record read in the range.")
if traces_without_spans:
    print("No span record read in the range for: " + ", ".join(traces_without_spans))
if unparsable:
    print(f"Skipped {unparsable} record(s) that were not JSON objects.")
if not lines:
    raise RuntimeError("No selected trace has a span record in the range, so there is nothing to put in a dataset.")

# Cell 4: Write the file and register the dataset (the SDK)

NOT_FOUND = ("ResourceNotFound",)
LINE_KEYS = {"traceId", "spans", "evaluations"}  # the shape Cell 3 writes; an existing dataset must hold it to be added to


def get_dataset_or_none(name):
    """The dataset's latest version, or None when the name is free in this region."""
    try:
        return DataSet.get(name=name, sagemaker_session=dataset_session)
    except Exception as error:  # the SDK raises botocore's ClientError
        if (getattr(error, "response", None) or {}).get("Error", {}).get("Code") in NOT_FOUND:
            return None
        raise


def project_of(described):
    """The project a dataset was registered under: the SDK mirrors each tag into the hub content's search keywords as
    key:value, so the project tag is read from the describe the template makes anyway. None when it carries no project."""
    for keyword in described.get("HubContentSearchKeywords") or []:
        if keyword.startswith("sagemaker:project-id:"):
            return keyword[len("sagemaker:project-id:"):]
    return None


def project_label(project_id):
    return f"project {project_id}" if project_id else "no project"


def stop(message):
    """Leave no copy of the traces behind when the run ends before the registration."""
    if os.path.exists(local_path):
        os.remove(local_path)
    raise RuntimeError(message)


separator = ""
manifests_dir = os.path.join(PROJECT_DIR, "manifests")
os.makedirs(manifests_dir, exist_ok=True)
local_path = os.path.join(manifests_dir, f"{DATASET_NAME}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.jsonl")
existing = get_dataset_or_none(DATASET_NAME)
traces_already_present = []
# The hub is shared by every project in the account, so a name that exists may be another project's dataset; the traces
# hold the customer's prompts and responses, so they go only into a dataset of the same project (or of none, when none is active).
if existing is not None:
    described = AIRHub.describe_hub_content(hub_content_type="DataSet", hub_content_name=DATASET_NAME, session=dataset_session)
    owner = project_of(described)

if DATASET_ACTION == "create":
    if existing is not None and owner == PROJECT_ID:
        stop(f'Dataset {DATASET_NAME} already exists in {project_label(PROJECT_ID)} ({existing.arn}): set DATASET_ACTION to "add" to give it a new version, or choose another name.')
    if existing is not None:
        stop(f"Dataset {DATASET_NAME} already exists ({existing.arn}) and belongs to {project_label(owner)}, not to {project_label(PROJECT_ID)}; choose another name.")
else:
    if existing is None:
        stop(f'Dataset {DATASET_NAME} does not exist in this region: set DATASET_ACTION to "create".')
    if owner != PROJECT_ID:
        stop(f"Dataset {DATASET_NAME} belongs to {project_label(owner)}, not to {project_label(PROJECT_ID)}, so these traces would land in its dataset; choose another name, or a dataset of this project.")
    document = json.loads(described["HubContentDocument"])
    file_format = document.get("DatasetFileFormat") or "of no recorded format"
    source = str(existing.source)
    if file_format != "Custom" or not source.endswith(".jsonl"):
        stop(
            f"Dataset {DATASET_NAME} version {existing.version} is {file_format} at {source}; "
            "this template adds lines only to a Custom JSONL dataset. Converting the traces into that dataset's format is a transformation."
        )
    # The current version's size is read before the file is: a version this template cannot add to is not downloaded.
    bucket, _, key = source[len("s3://"):].partition("/")
    if boto3.client("s3", region_name=REGION).head_object(Bucket=bucket, Key=key)["ContentLength"] > MAX_FILE_BYTES:
        stop(f"Dataset {DATASET_NAME} version {existing.version} is already over the {FILE_LIMIT} file limit, so nothing can be added to it from here; add the traces to a smaller dataset or create a new one.")
    # The new version is the current version's file with the new traces appended; a trace already in it is not repeated.
    # A failure while the file is downloaded or read leaves no partial copy behind either.
    present, last_line, foreign_line = set(), "", False
    try:
        AIRHub.download_from_s3(source, local_path)
        with open(local_path, encoding="utf-8") as handle:
            for last_line in handle:
                if not last_line.strip():
                    continue
                try:
                    record = json.loads(last_line)
                except ValueError:
                    record = None
                if not isinstance(record, dict) or not LINE_KEYS <= set(record):
                    foreign_line = True
                    break
                present.add(record["traceId"])
    except UnicodeDecodeError:
        foreign_line = True
    except Exception:
        if os.path.exists(local_path):
            os.remove(local_path)
        raise
    if foreign_line:
        stop(f"Dataset {DATASET_NAME} version {existing.version} does not hold trace lines of the shape this template writes (traceId, spans, evaluations), so adding to it would mix shapes; add the traces to a dataset this workflow built, or create a new one.")
    if last_line and not last_line.endswith("\n"):
        separator = "\n"  # the current file's last line has no newline; the appended lines start after one
    traces_already_present = [line["traceId"] for line in lines if line["traceId"] in present]
    lines = [line for line in lines if line["traceId"] not in present]
    if traces_already_present:
        print(f"Already in version {existing.version}, not repeated: " + ", ".join(traces_already_present))
    if not lines:
        stop(f"Every selected trace is already in dataset {DATASET_NAME} version {existing.version}; nothing to add.")

with open(local_path, "a", encoding="utf-8") as handle:
    handle.write(separator + "".join(json.dumps(line, separators=(",", ":")) + "\n" for line in lines))
if os.path.getsize(local_path) > MAX_FILE_BYTES:
    with_current = " with the current version's lines" if DATASET_ACTION == "add" else ""
    stop(f"The dataset file would be over the {FILE_LIMIT} file limit{with_current}; shorten the range, select fewer traces, or use a new dataset.")
# The local copy stays as the user's record of what was registered; the SDK uploads it to the default bucket.

# Tags replace the SDK's default "method" keyword, so it is restated for a local file. Every version carries the project
# tag: the keywords the project check reads are the latest version's, so an added version without it would read as no
# project's (for add, the check above made PROJECT_ID the dataset's own project).
tags = [("method", "uploaded")]
if PROJECT_ID is not None:
    tags.append(("sagemaker:project-id", PROJECT_ID))
entry = dict(
    kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, dataset_name=DATASET_NAME, action=DATASET_ACTION,
    selection=SELECTION, endpoint_name=ENDPOINT_NAME, log_groups=LOG_GROUPS, range_start=RANGE_START, range_end=RANGE_END,
    traces_without_spans=traces_without_spans, traces_already_present=traces_already_present,
    file=local_path,  # stored relative to the project directory by the writer
)
if CONFIG_NAME is not None:
    entry["config_name"] = CONFIG_NAME  # whose results the lines carry
try:
    dataset = DataSet.create(
        name=DATASET_NAME,
        sagemaker_session=dataset_session,
        source=local_path,  # uploaded by the SDK to the default SageMaker bucket under datasets/<name>/
        dataset_file_format="Custom",
        tags=tags,
        wait=True,  # a short registration, no compute job
    )
except Exception as error:
    # The failure is recorded before it is reported, so a later step knows a registration was attempted.
    write_entry(PROJECT_DIR, status="failed", error=f"{type(error).__name__}: {CALLER.sub('<caller>', str(error))}", **entry)
    raise
entry_id = write_entry(PROJECT_DIR, status="registered", arn=dataset.arn, version=dataset.version, **entry)
print(f"{'Created' if DATASET_ACTION == 'create' else 'Added a version to'} dataset {DATASET_NAME}: version {dataset.version}, {dataset.arn}")
print(f"{len(lines)} trace(s) written; local copy {local_path}; run-log entry {entry_id}")
if DATASET_ACTION == "create" and PROJECT_ID is not None:
    # The tag drives the association; this checks that lineage wrote it.
    print(f"Confirm the project link for {PROJECT_ID}: aws sagemaker list-artifacts --source-uri {dataset.arn} --region {REGION}; one artifact of type Dataset means it is linked.")
