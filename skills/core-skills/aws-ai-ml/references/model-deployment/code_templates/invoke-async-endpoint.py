# Cell 0 [markdown]: Send a Request to an Asynchronous SageMaker Endpoint

# Cell 1: Setup

# The SDK comes from sdk-getting-started. Do not install or upgrade it here: that can
# change the SDK that sdk-getting-started checked, and a running kernel keeps the old one loaded.

# Cell 2: Configuration and validation

import os
import re
import sys
import uuid
from pathlib import Path

REGION = "[REGION]"
ENDPOINT_NAME = "[ENDPOINT_NAME]"
REQUEST_FILE = "[REQUEST_FILE]"  # local file with the request body, in the form the model's container reads
CONTENT_TYPE = "[CONTENT_TYPE]"  # the MIME type of that body, for example "application/json"
INPUT_S3_PREFIX = "[INPUT_S3_PREFIX]"  # the input prefix: an S3 bucket or prefix that gets the request object
RESULT_DIR = "[RESULT_DIR]"  # local directory the result is saved in
PROJECT_DIR = "[PROJECT_DIR]"  # the project the run log belongs to
# Run log: Cell 3 records the request and Cell 4 its result through the run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
CUSTOM_ATTRIBUTES = None  # the CustomAttributes value the container reads, for example "route=/v1/videos/sync"
INVOCATION_TIMEOUT_SECONDS = 3600  # the longest the endpoint can work on the request, 1 to 3600
WAIT_FOR_ASYNC_RESULT = False  # True when the user chose the wait: Cell 4 then waits for the result of the request
WAIT_SECONDS = None  # the longest wait of Cell 4 in seconds, or None for the invocation timeout plus 300
POLL_SECONDS = 15  # the time between two reads of the output location and the failure location

# The values below are fixed. A user sets the values above.
# A bucket, or a prefix in one, with no trailing slash.
_S3_PREFIX = re.compile(r"s3://[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](/\S*[^\s/])?")
# The longest processing time InvokeEndpointAsync accepts for one request.
_MAX_INVOCATION_TIMEOUT_SECONDS = 3600
# The default wait past the invocation timeout: the queue, the request download, and the result upload.
_ASYNC_QUEUE_SECONDS = 300

for _name, _value in (
    ("REGION", REGION),
    ("ENDPOINT_NAME", ENDPOINT_NAME),
    ("REQUEST_FILE", REQUEST_FILE),
    ("CONTENT_TYPE", CONTENT_TYPE),
    ("RESULT_DIR", RESULT_DIR),
    ("PROJECT_DIR", PROJECT_DIR),
    ("RUN_LOG_WRITER_DIR", RUN_LOG_WRITER_DIR),
):
    if not isinstance(_value, str) or not _value.strip() or _value.startswith("["):
        raise ValueError(f"{_name} is not set (got {_value!r}).")
if not isinstance(INPUT_S3_PREFIX, str) or not _S3_PREFIX.fullmatch(INPUT_S3_PREFIX):
    raise ValueError(
        "INPUT_S3_PREFIX must be an S3 bucket or prefix with no trailing slash, such as "
        f"s3://<bucket>/<prefix>. Got {INPUT_S3_PREFIX!r}."
    )
# The container routes on this header, so a wrong value sends the request to no route.
if CUSTOM_ATTRIBUTES is not None and (not isinstance(CUSTOM_ATTRIBUTES, str) or not CUSTOM_ATTRIBUTES.strip()):
    raise ValueError(
        "CUSTOM_ATTRIBUTES must be None or the non-empty CustomAttributes string that the container "
        f"reads. Got {CUSTOM_ATTRIBUTES!r}."
    )
_timings = {"INVOCATION_TIMEOUT_SECONDS": INVOCATION_TIMEOUT_SECONDS, "POLL_SECONDS": POLL_SECONDS}
if WAIT_SECONDS is not None:
    _timings["WAIT_SECONDS"] = WAIT_SECONDS
for _name, _seconds in _timings.items():
    if isinstance(_seconds, bool) or not isinstance(_seconds, int) or _seconds < 1:
        raise ValueError(f"{_name} must be a positive integer, got {_seconds!r}.")
if INVOCATION_TIMEOUT_SECONDS > _MAX_INVOCATION_TIMEOUT_SECONDS:
    raise ValueError(
        f"INVOCATION_TIMEOUT_SECONDS must be {_MAX_INVOCATION_TIMEOUT_SECONDS} or less, "
        f"got {INVOCATION_TIMEOUT_SECONDS}."
    )
if not isinstance(WAIT_FOR_ASYNC_RESULT, bool):
    raise ValueError(f"WAIT_FOR_ASYNC_RESULT must be True or False, got {WAIT_FOR_ASYNC_RESULT!r}.")
if not Path(REQUEST_FILE).is_file() or Path(REQUEST_FILE).stat().st_size == 0:
    raise ValueError(f"REQUEST_FILE {REQUEST_FILE!r} must be a file that holds the request body.")
# The run-log writer's rule for the iteration, checked before the endpoint gets the request.
if isinstance(RUN_LOG_ITERATION, bool) or not isinstance(RUN_LOG_ITERATION, int) or RUN_LOG_ITERATION < 0:
    raise ValueError(f"RUN_LOG_ITERATION must be a whole number, 0 or more (got {RUN_LOG_ITERATION!r}).")
if not (Path(RUN_LOG_WRITER_DIR) / "run_log.py").is_file():
    raise ValueError(f"RUN_LOG_WRITER_DIR {RUN_LOG_WRITER_DIR!r} must hold the run-log writer, run_log.py.")

# The writer is loaded and the region is set after each value passes. Thus a rejected value changes
# nothing in the process, and a writer that does not load stops the template before the request.
sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

# Each run-log entry of this request has this kind, step, and iteration. Step 3 of async-inference.md
# reads the entries by the step.
_ASYNC_REQUEST_ENTRY = dict(kind="artifact", step="async-inference-request", iteration=RUN_LOG_ITERATION)
os.environ["AWS_DEFAULT_REGION"] = REGION

# Cell 3: Send the Request

from sagemaker.core import Attribution, set_attribution
from sagemaker.core.helper.session_helper import Session
from sagemaker.core.resources import Endpoint
from sagemaker.core.s3 import S3Uploader

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

endpoint = Endpoint.get(endpoint_name=ENDPOINT_NAME)
# An unset async_inference_config reads back as Unassigned(), which is falsy.
if not endpoint.async_inference_config:
    raise RuntimeError(
        f"{ENDPOINT_NAME} is a real-time endpoint, which rejects an asynchronous request. "
        "Send it a real-time request instead (async-inference.md Step 1)."
    )
session = Session()
# Each request gets its own prefix below the input prefix, so a later request cannot replace one
# that waits in the queue.
input_location = S3Uploader.upload(
    REQUEST_FILE, f"{INPUT_S3_PREFIX}/{uuid.uuid4().hex}", sagemaker_session=session
)
request_headers = {"content_type": CONTENT_TYPE}
if CUSTOM_ATTRIBUTES:
    request_headers["custom_attributes"] = CUSTOM_ATTRIBUTES
# The endpoint queues the request and answers at once with the output location and the failure
# location: the result goes to the first, a failure to the second.
accepted = endpoint.invoke_async(
    input_location=input_location,
    invocation_timeout_seconds=INVOCATION_TIMEOUT_SECONDS,
    **request_headers,
)
print(f"Input location: {input_location}")
print(f"Inference ID: {accepted.inference_id}")
print(f"Output location: {accepted.output_location}")
print(f"Failure location: {accepted.failure_location}")
# The request is recorded before the wait of Cell 4, so a later turn finds its result
# (async-inference.md Step 3).
request_entry_id = write_entry(
    PROJECT_DIR, status="submitted",
    endpoint_name=ENDPOINT_NAME,
    inference_id=accepted.inference_id,
    input_location=input_location,
    output_location=accepted.output_location,
    # An endpoint without S3FailurePath returns no failure location.
    failure_location=accepted.failure_location or None,
    **_ASYNC_REQUEST_ENTRY,
)
print(f"Run-log entry: {request_entry_id}")

# Cell 4: Wait for the Result

import time

from sagemaker.core.s3 import S3Downloader

# Only when the user chose the wait: a request can run for one hour. A request that fails raises
# here. A wait that ends with no result raises here too.
if WAIT_FOR_ASYNC_RESULT:
    # invoke_async() returns the output location and the failure location, and no waiter, so poll the
    # two. A failed request writes no result, so a loop that reads the output location alone never ends.
    wait_seconds = INVOCATION_TIMEOUT_SECONDS + _ASYNC_QUEUE_SECONDS if WAIT_SECONDS is None else WAIT_SECONDS
    started = time.monotonic()
    while not S3Downloader.list(accepted.output_location, sagemaker_session=session):
        # An endpoint without S3FailurePath returns no failure location.
        if accepted.failure_location and S3Downloader.list(accepted.failure_location, sagemaker_session=session):
            # The failure is recorded before it is reported. Its text stays in the failure object, which the
            # entry of the request names.
            write_entry(PROJECT_DIR, status="failed", request_entry=request_entry_id, **_ASYNC_REQUEST_ENTRY)
            # A container can copy the request into its error, so the message names the failure object and
            # holds no text of it.
            raise RuntimeError(
                f"Asynchronous inference {accepted.inference_id} failed. The model wrote the failure object "
                f"{accepted.failure_location}. Its text can hold content of the request."
            )
        if time.monotonic() - started > wait_seconds:
            raise TimeoutError(
                f"No result or failure for {accepted.inference_id} after {wait_seconds} s. The request "
                "can still be in the queue: read the output location and the failure location later "
                "(async-inference.md Step 3)."
            )
        print(f"Waiting for the result: {int(time.monotonic() - started)} s")
        time.sleep(POLL_SECONDS)
    # The downloader returns each path as RESULT_DIR gives it. With an absolute path, the run-log writer
    # stores a file in the project by its place in the project, from each working directory.
    result_files = [
        os.path.abspath(name)
        for name in S3Downloader.download(accepted.output_location, RESULT_DIR, sagemaker_session=session)
    ]
    result_entry_id = write_entry(
        PROJECT_DIR, status="completed", request_entry=request_entry_id, result_files=result_files, **_ASYNC_REQUEST_ENTRY
    )
    print(f"Result saved: {result_files}")
    print(f"Run-log entry: {result_entry_id}")
else:
    print("Cell 4 does not wait for the result. Step 3 of async-inference.md reads the result later.")
