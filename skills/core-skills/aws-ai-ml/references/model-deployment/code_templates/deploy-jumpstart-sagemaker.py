# Cell 0 [markdown]: Deploy a JumpStart Foundation Model to SageMaker

# Cell 1: Setup

# The SDK comes from sdk-getting-started. Do not install or upgrade it here: that can
# change the SDK that sdk-getting-started checked, and a running kernel keeps the old one loaded.

# Cell 2: Configuration and validation

import os
import json
import re
import uuid

# CONFIG is the deployment config emitted by the model-selection reference. Do NOT re-derive any of
# these fields from the model spec here. This template is a
# thin passthrough onto the v3 SDK's from_jumpstart_config API.
CONFIG = {
    "model_id": "[MODEL_ID]",  # NECESSARY — public JumpStart model id, for example "huggingface-reasoning-qwen3-06b"
    "hub_name": "[HUB_NAME]",  # NECESSARY — the Hub the model was selected from, for example "SageMakerPublicHub"
    "hub_content_name": "[HUB_CONTENT_NAME]",  # NECESSARY — the model's name in that hub
    "model_version": "[MODEL_VERSION]",  # NECESSARY — the resolved HubContentVersion, for example "3.14.0"
    "instance_type": "[INSTANCE_TYPE]",  # NECESSARY — the instance type of the endpoint, in each mode
    "instance_count": 1,
    "inference_config_name": None,  # a name from get_config_names, or None -> SDK top-ranked config
    "model_access": "[MODEL_ACCESS]",  # NECESSARY — "open" or "gated", from the Hub document
    "license": [LICENSE],  # the Hub document License string, or None when the document has none
    "example_payload": [EXAMPLE_PAYLOAD],  # NECESSARY — {"content_type": ..., "body": ...} from the Hub document, with "custom_attributes" when it has one
    "accept_eula": False,  # True ONLY after explicit acceptance of a gated model's license
    "env_vars": None,  # optional; merged over the config's defaults
    "fallback_instance_types": [],            # in priority order after instance_type (Step 4c of the main workflow)
    "capacity_reservation": None,             # None, or the block references/reserved-capacity.md records
    "async_inference": None,                  # None (real-time endpoint), or the block references/async-inference.md records
}

# Runtime fields owned by deployment (NOT emitted by model-selection).
REGION = "[REGION]"
DEPLOY_INSTANCE_TYPE = None  # deploy on this type instead of CONFIG["instance_type"], which the model is built for
# With fallbacks, how long SageMaker keeps trying for capacity across the instance pools, 300 to
# 3600 seconds (Step 4c of the main workflow).
INSTANCE_PROVISION_TIMEOUT_SECONDS = 1200
ROLE_ARN = "[ROLE_ARN]"
ENDPOINT_NAME = "[ENDPOINT_NAME]"
MODEL_NAME = "[MODEL_NAME]"
PROJECT_DIR = "[PROJECT_DIR]"  # the project the run log belongs to
# Run log: Cell 7 records the deployment through the run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
# Trace capture (Step 4b of the main workflow). False only on the user's explicit request (Step 4b, or
# Common Issues).
TRACE_CAPTURE_ENABLED = True
TRACE_SAMPLING_PERCENTAGE = 100
# First request of an asynchronous endpoint (Cells 6 and 8). A real-time endpoint reads none of the three.
WAIT_FOR_ASYNC_RESULT = False  # True when the user chose the wait: Cell 8 then waits for the result of the first request
WAIT_SECONDS = None  # the longest wait of Cell 8 in seconds, or None for the invocation timeout plus 300
POLL_SECONDS = 15  # the time between two reads of the output location and the failure location
TAGS = [
    {"Key": "created-by", "Value": "sagemaker-agent-skill"},
]  # add user-provided tags too, in the same "Key"/"Value" shape

# Agent: if a SageMaker Project is active in conversation context, set PROJECT_ID
# to the active ProjectId so the endpoint is auto-associated via Lineage.
# Leave as None if no active project. See ../../projects/references/resource-association.md.
PROJECT_ID = None

if PROJECT_ID is not None:
    TAGS.append({"Key": "sagemaker:project-id", "Value": PROJECT_ID})

os.environ["AWS_DEFAULT_REGION"] = REGION


def validate_deployment_config(cfg):
    """Fail fast with a clear, actionable message if the model-selection config is missing or
    malformed. This guards the deployment against a broken hand-off — a bad config should stop
    here with a readable error, not fail deep inside the SDK or (worse) silently misbehave.
    """
    if not isinstance(cfg, dict):
        raise ValueError(
            f"Deployment config from model-selection must be a dict, got {type(cfg).__name__}. "
            "Re-run the model-selection reference to produce a valid config."
        )
    # The Hub identity and the instance are necessary for an endpoint of each mode. Reject empty values
    # and un-substituted placeholders (for example "[MODEL_ID]").
    for key in ("model_id", "hub_name", "hub_content_name", "model_version", "instance_type"):
        val = cfg.get(key)
        if not isinstance(val, str) or not val.strip() or val.startswith("["):
            raise ValueError(
                f"Deployment config is missing a valid '{key}' (got {val!r}). "
                "model-selection must emit it before deployment can proceed."
            )
    # instance_count must be a positive integer (bool is a subclass of int — reject it explicitly).
    ic = cfg.get("instance_count", 1)
    if isinstance(ic, bool) or not isinstance(ic, int) or ic < 1:
        raise ValueError(
            f"'instance_count' must be an integer >= 1, got {ic!r}. "
            "model-selection must emit a valid instance_count."
        )
    # inference_config_name is tri-state: a non-empty config name, or None for the SDK top-ranked
    # config. An empty string would be treated as a real config name and fail deep in the SDK.
    icn = cfg.get("inference_config_name")
    if icn is not None and (not isinstance(icn, str) or not icn.strip()):
        raise ValueError(
            "'inference_config_name' must be a non-empty config name or None "
            "(use None for the SDK's top-ranked config)."
        )
    # accept_eula MUST be a real bool. A non-bool such as the string "false" is truthy in Python
    # and could silently auto-accept a gated model's license — a safety issue, so reject it.
    eula = cfg.get("accept_eula", False)
    if not isinstance(eula, bool):
        raise ValueError(
            f"'accept_eula' must be a boolean, got {type(eula).__name__} ({eula!r}). "
            "A non-bool value could silently auto-accept a gated model's license."
        )
    # env_vars is None or a flat dict of string -> string.
    ev = cfg.get("env_vars")
    if ev is not None and (
        not isinstance(ev, dict)
        or not all(isinstance(k, str) and isinstance(v, str) for k, v in ev.items())
    ):
        raise ValueError(
            "'env_vars' must be None or a dict of string keys to string values. "
            "model-selection must emit it in that shape."
        )
    # fallback_instance_types is a list (missing -> []) of instance types: non-empty strings, not
    # un-substituted placeholders.
    fb = cfg.get("fallback_instance_types", [])
    if not isinstance(fb, list) or not all(
        isinstance(t, str) and t.strip() and not t.startswith("[") for t in fb
    ):
        raise ValueError(
            f"'fallback_instance_types' must be a list of instance types, got {fb!r}. "
            "Set it to the confirmed fallbacks, in priority order."
        )
    validate_hub_access(cfg)


def validate_hub_access(cfg):
    """Validate the fields model-selection copied from the live Hub document. The access value gates
    the EULA flag, and the example request is what the first invocation sends, so a wrong or
    missing value here fails a real deployment or its first request.
    """
    # A SageMaker Marketplace subscription is necessary for a subscription model, and no validated
    # workflow exists here. The list step emits "unknown" for a summary with no @model-access
    # keyword. The model-selection Step 5A document read replaces that value before the hand-off.
    # Thus "unknown" or another value here means model-selection skipped the Hub document read.
    access = cfg.get("model_access")
    if access not in ("open", "gated"):
        raise ValueError(
            f"'model_access' must be 'open' or 'gated' from the Hub document, got {access!r}. "
            "This template has no validated workflow for a SageMaker Marketplace 'subscription' "
            "model: subscribe through model_subscription_link and follow best-effort guidance."
        )
    # A gated model deploys only after the user explicitly accepted its license.
    if access == "gated" and cfg.get("accept_eula") is not True:
        raise ValueError(
            "This model is gated (GatedBucket or HostingEulaUri is set in its Hub document). "
            "Set accept_eula=True only after the user explicitly accepts the license terms."
        )
    lic = cfg.get("license")
    if lic is not None and not isinstance(lic, str):
        raise ValueError(f"'license' must be a string or None, got {type(lic).__name__}.")
    # Cell 6 sends this request after Cell 4 deploys a billable endpoint, so a missing request
    # stops here, before the build.
    payload = cfg.get("example_payload")
    if payload is None:
        raise ValueError(
            "The Hub document has no example request for this model. Read the model's "
            "HubContentMarkdown for the request format and set CONFIG['example_payload'] "
            "before the build."
        )
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("content_type"), str)
        or not payload["content_type"].strip()
        or payload.get("body") in (None, "", b"", [], {})
    ):
        raise ValueError(
            "'example_payload' must be a dict with a non-empty 'content_type' and a non-empty "
            "'body' copied from the Hub document."
        )
    # The container routes on this header, so a wrong value sends the first request to no route.
    attributes = payload.get("custom_attributes")
    if attributes is not None and (not isinstance(attributes, str) or not attributes.strip()):
        raise ValueError(
            "'example_payload' can hold 'custom_attributes' only as the non-empty string copied "
            f"from the Hub document, got {attributes!r}."
        )


# The resource types an endpoint's MlReservationArn accepts (SageMaker API model): a training
# plan or an ML reservation. A reserved-capacity/... ARN names one block inside a training plan.
_RESERVATION_ARN = re.compile(
    r"arn:aws[a-z-]*:sagemaker:([a-z0-9-]+):[0-9]{12}:(training-plan|ml-reservation)/\S+"
)
_RESERVATION_RESOURCE = {"training_plan": "training-plan", "ml_reservation": "ml-reservation"}


def validate_capacity_reservation(cfg, region, deploy_instance_type=None):
    """Check the reserved-capacity block before any API call. botocore does not check the
    MlReservationArn pattern client-side, so a malformed ARN would otherwise fail
    CreateEndpointConfig after the model is built. None (or "none") means on-demand capacity.
    """
    cr = cfg.get("capacity_reservation")
    if cr in (None, "none"):
        return
    if not isinstance(cr, dict):
        raise ValueError(
            f"'capacity_reservation' must be None or the block reserved-capacity.md records, "
            f"got {type(cr).__name__}."
        )
    arn = cr.get("arn")
    match = _RESERVATION_ARN.fullmatch(arn) if isinstance(arn, str) else None
    if match is None or _RESERVATION_RESOURCE.get(cr.get("kind")) != match.group(2):
        # Name the reservation, not its ARN, which contains an account ID.
        name = arn.rsplit("/", 1)[-1] if isinstance(arn, str) else arn
        raise ValueError(
            "'capacity_reservation' needs kind training_plan with a training-plan/ ARN, or kind "
            f"ml_reservation with an ml-reservation/ ARN; got kind={cr.get('kind')!r}, "
            f"reservation={name!r}."
        )
    if match.group(1) != region:
        raise ValueError(f"The reservation is in {match.group(1)}, but this deployment is in {region}.")
    # SageMaker requires the variant's InstanceType to equal the reserved instance type.
    reserved = cr.get("instance_types")
    if not isinstance(reserved, list) or cfg["instance_type"] not in reserved:
        raise ValueError(
            f"instance_type {cfg['instance_type']!r} is not a reserved instance type {reserved!r}. "
            "Use a reserved type (reserved-capacity.md Step 3) or deploy without the reservation."
        )
    # No instance pools or different deploy type on a reservation (reserved-capacity.md Step 3).
    if cfg.get("fallback_instance_types"):
        raise ValueError("'fallback_instance_types' must be empty when deploying onto a reservation.")
    if deploy_instance_type:
        raise ValueError("DEPLOY_INSTANCE_TYPE must be None when deploying onto a reservation.")


# The S3 prefix of an asynchronous endpoint: a prefix in a bucket, with no trailing slash. The
# requests, the results, and the failures go below it. A bucket alone is no S3 prefix: the cleanup deletes
# below <s3_uri>/input/, <s3_uri>/output/, and <s3_uri>/failure/, and other objects of the bucket can be there.
_ASYNC_S3_URI = re.compile(r"s3://[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]/\S*[^\s/]")
# The longest processing time InvokeEndpointAsync accepts for one request.
_ASYNC_MAX_INVOCATION_TIMEOUT_SECONDS = 3600
# The values below are fixed, for the first request of an asynchronous endpoint (Cells 6 and 8). A
# user sets WAIT_FOR_ASYNC_RESULT, WAIT_SECONDS, and POLL_SECONDS above.
# The default wait past the invocation timeout: the queue, the request download, and the result upload.
_ASYNC_QUEUE_SECONDS = 300
# The most that Cell 8 shows of the result, in bytes.
_ASYNC_PREVIEW_LENGTH = 2000
# The directory of the project that gets the result file.
_ASYNC_RESULT_SUBDIRECTORY = "async-results"
# Each run-log entry of the first request has this kind, step, and iteration. Step 3 of
# async-inference.md reads the entries by the step.
_ASYNC_REQUEST_ENTRY = dict(kind="artifact", step="async-inference-request", iteration=RUN_LOG_ITERATION)


def validate_async_inference(cfg):
    """Check the asynchronous-inference block before any API call. The endpoint configuration keeps
    its S3 prefix, so a wrong one shows only after the endpoint exists and bills. None means a
    real-time endpoint.
    """
    block = cfg.get("async_inference")
    if block is None:
        return
    if not isinstance(block, dict):
        raise ValueError(
            f"'async_inference' must be None or the block async-inference.md records, "
            f"got {type(block).__name__}."
        )
    s3_uri = block.get("s3_uri")
    if not isinstance(s3_uri, str) or not _ASYNC_S3_URI.fullmatch(s3_uri):
        raise ValueError(
            "'async_inference' must hold 's3_uri': a prefix in an S3 bucket with no trailing slash, "
            f"such as s3://<bucket>/<prefix>, and not a bucket alone. Got {s3_uri!r}."
        )
    timeout = block.get("invocation_timeout_seconds")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not (
        1 <= timeout <= _ASYNC_MAX_INVOCATION_TIMEOUT_SECONDS
    ):
        raise ValueError(
            "'async_inference' must hold 'invocation_timeout_seconds': an integer from 1 to "
            f"{_ASYNC_MAX_INVOCATION_TIMEOUT_SECONDS}, got {timeout!r}."
        )


validate_deployment_config(CONFIG)
validate_capacity_reservation(CONFIG, REGION, DEPLOY_INSTANCE_TYPE)
validate_async_inference(CONFIG)
if (
    isinstance(INSTANCE_PROVISION_TIMEOUT_SECONDS, bool)
    or not isinstance(INSTANCE_PROVISION_TIMEOUT_SECONDS, int)
    or not 300 <= INSTANCE_PROVISION_TIMEOUT_SECONDS <= 3600
):
    raise ValueError(
        "INSTANCE_PROVISION_TIMEOUT_SECONDS must be an integer from 300 to 3600, "
        f"got {INSTANCE_PROVISION_TIMEOUT_SECONDS!r}."
    )
# The settings of the first asynchronous request, and the run-log writer's rule for the iteration.
# A wrong value stops the template here, because Cell 6 records that request after the endpoint queues it.
if isinstance(RUN_LOG_ITERATION, bool) or not isinstance(RUN_LOG_ITERATION, int) or RUN_LOG_ITERATION < 0:
    raise ValueError(f"RUN_LOG_ITERATION must be a whole number, 0 or more (got {RUN_LOG_ITERATION!r}).")
if not isinstance(WAIT_FOR_ASYNC_RESULT, bool):
    raise ValueError(f"WAIT_FOR_ASYNC_RESULT must be True or False, got {WAIT_FOR_ASYNC_RESULT!r}.")
_async_timings = {"POLL_SECONDS": POLL_SECONDS}
if WAIT_SECONDS is not None:
    _async_timings["WAIT_SECONDS"] = WAIT_SECONDS
for _name, _seconds in _async_timings.items():
    if isinstance(_seconds, bool) or not isinstance(_seconds, int) or _seconds < 1:
        raise ValueError(f"{_name} must be a positive integer, got {_seconds!r}.")
# reserved-capacity.md records `none` for on-demand capacity; from here on every cell reads None.
if CONFIG.get("capacity_reservation") == "none":
    CONFIG["capacity_reservation"] = None

# Cell 3: Build the model from the JumpStart config

# Cell 2 is intentionally SDK-free (stdlib only) so validate_deployment_config runs without the
# SageMaker SDK installed/importable; the SDK imports and set_attribution therefore live here in
# the build cell rather than the config cell.
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.jumpstart.configs import JumpStartConfig
from sagemaker.core.resources import Hub
from sagemaker.core.training.configs import Compute
from sagemaker.serve import ModelBuilder

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# Pass the Hub's ARN, not its name: with the ARN the SDK takes the model artifact URI from that Hub.
HUB_ARN = Hub.get(hub_name=CONFIG["hub_name"], region=REGION).hub_arn

# Map the validated config dict onto the two v3 SDK config objects. The SDK resolves the serving
# container, environment, and inference-component sizing internally from inference_config_name
# (None -> the spec's top-ranked config). The Hub ARN and hub_content_name make the SDK resolve
# the content from the selected hub (a private hub stores it as a ModelReference) at the pinned
# model_version instead of the public hub. accept_eula is a field on JumpStartConfig.
js = JumpStartConfig(
    model_id=CONFIG["model_id"],
    model_version=CONFIG["model_version"],
    hub_name=HUB_ARN,
    hub_content_name=CONFIG["hub_content_name"],
    inference_config_name=CONFIG.get("inference_config_name"),
    accept_eula=CONFIG.get("accept_eula", False),
)
compute = Compute(
    instance_type=CONFIG["instance_type"],
    instance_count=CONFIG.get("instance_count", 1),
)
mb = ModelBuilder.from_jumpstart_config(
    jumpstart_config=js,
    compute=compute,
    role_arn=ROLE_ARN,
    env_vars=CONFIG.get("env_vars") or None,
)
model = mb.build(model_name=MODEL_NAME)
print(f"Model built: {getattr(model, 'model_arn', MODEL_NAME)}")

# Cell 4: Deploy and wait for InService

# deploy() takes this AsyncInferenceConfig, not the API shape of the same name in sagemaker.core.shapes.
from sagemaker.core.inference_config import AsyncInferenceConfig
from sagemaker.core.s3 import S3Uploader
from sagemaker.core.shapes import TracingConfig

# from_jumpstart_config() deploys a single-model endpoint: real-time, or asynchronous with
# CONFIG["async_inference"]. deploy() blocks until the endpoint is InService and returns a core
# Endpoint (Cell 6 sends it the first request). It puts TAGS on the endpoint configuration and
# endpoint it creates, which is necessary for Lineage auto-association.
# The next cell reads trace capture and the endpoint mode back from the endpoint config.
deploy_kwargs = dict(endpoint_name=ENDPOINT_NAME, tags=TAGS)
if TRACE_CAPTURE_ENABLED:
    deploy_kwargs["tracing_config"] = TracingConfig(
        enable_tracing=True, initial_sampling_percentage=TRACE_SAMPLING_PERCENTAGE
    )
if CONFIG.get("fallback_instance_types"):
    # Instance pools: instance_type first, then these in order.
    deploy_kwargs["fallback_instance_types"] = CONFIG["fallback_instance_types"]
    deploy_kwargs["variant_instance_provision_timeout_in_seconds"] = INSTANCE_PROVISION_TIMEOUT_SECONDS
if DEPLOY_INSTANCE_TYPE:
    deploy_kwargs["instance_type"] = DEPLOY_INSTANCE_TYPE

# An asynchronous endpoint reads each request from S3 and writes each result, or each failure, to
# S3. The endpoint configuration keeps the output path and the failure path, and the mode cannot
# change without a new configuration.
async_inference = CONFIG.get("async_inference")
if async_inference:
    # The first request goes to S3 before the deploy: an S3 prefix this caller cannot write
    # stops the cell here, before the endpoint exists and bills. Each run of this cell gets its own
    # prefix below <s3_uri>/input, so a later run cannot replace a request that waits in the queue.
    first_request = CONFIG["example_payload"]["body"]
    input_location = S3Uploader.upload_string_as_file_body(
        first_request if isinstance(first_request, (str, bytes)) else json.dumps(first_request),
        f"{async_inference['s3_uri']}/input/{uuid.uuid4().hex}/first-request",
        sagemaker_session=mb.sagemaker_session,
    )
    deploy_kwargs["inference_config"] = AsyncInferenceConfig(
        output_path=f"{async_inference['s3_uri']}/output",
        failure_path=f"{async_inference['s3_uri']}/failure",
    )

# Reserved capacity: deploy() has no reservation argument, so a botocore event handler adds
# CapacityReservationConfig to each production variant of the endpoint config deploy() creates.
# Everything else in the request (tags, tracing, the model's container settings) is deploy()'s own.
capacity_reservation = CONFIG.get("capacity_reservation")
_RESERVATION_EVENT = "provide-client-params.sagemaker.CreateEndpointConfig"
reservation_configs = []


def _add_capacity_reservation(params, **_):
    reservation_config = {"MlReservationArn": capacity_reservation["arn"]}
    if capacity_reservation["kind"] == "training_plan":
        # CreateEndpointConfig rejects a training plan without this preference, so the
        # endpoint launches only into the plan and fails rather than using on-demand capacity.
        reservation_config["CapacityReservationPreference"] = "capacity-reservations-only"
    for variant in params.get("ProductionVariants", []):
        variant["CapacityReservationConfig"] = dict(reservation_config)
    reservation_configs.append(params.get("EndpointConfigName"))


if capacity_reservation:
    _client_events = mb.sagemaker_session.sagemaker_client.meta.events
    _client_events.register(_RESERVATION_EVENT, _add_capacity_reservation)
try:
    endpoint = mb.deploy(**deploy_kwargs)
except Exception as exc:
    if any(text in str(exc) for text in ("InsufficientInstanceCapacity",
                                          "Unable to provision requested ML compute capacity")):
        # For the agent: offer the ways forward before deleting or retrying anything.
        if capacity_reservation:
            # A reservation deploy never falls back to other instance types.
            print("Capacity error on the reservation: follow model-deployment/references/reserved-capacity.md Step 4")
        else:
            print("Capacity error: follow model-deployment/references/capacity-error.md")
    raise
finally:
    if capacity_reservation:
        _client_events.unregister(_RESERVATION_EVENT, _add_capacity_reservation)
    if "fallback_instance_types" in deploy_kwargs:
        # Printed even when deploy() raises; Cleanup deletes these Models. {} if none.
        print(f"Fallback Models: {getattr(mb, 'instance_pool_model_names', None)}")
if capacity_reservation and not reservation_configs:
    # The handler never saw a CreateEndpointConfig, so the endpoint was created without the
    # reservation and bills on demand. Report it now, not after it has been running.
    raise RuntimeError(
        f"deploy() did not send CreateEndpointConfig through the hooked client, so {ENDPOINT_NAME} "
        "is not on the reservation and bills on demand. Ask the user to keep it or delete it as "
        "Cleanup in the Post-Deployment Summary of deploy-jumpstart-sagemaker.md describes "
        "(reserved-capacity.md Step 4)."
    )
print(f"Deployed {CONFIG['model_id']} to endpoint '{ENDPOINT_NAME}'.")

# Cell 5: Verify Trace Capture

from sagemaker.core.resources import Endpoint, EndpointConfig

endpoint_description = Endpoint.get(endpoint_name=ENDPOINT_NAME)
endpoint_config_name = endpoint_description.endpoint_config_name
endpoint_config = EndpointConfig.get(endpoint_config_name=endpoint_config_name)
# An unset tracing_config reads back as Unassigned(), which is falsy.
tracing = endpoint_config.tracing_config
tracing_on = bool(tracing and tracing.enable_tracing)
trace_sampling_percentage = tracing.initial_sampling_percentage if tracing_on else None

# A warning, not an error: the endpoint exists and bills, and Cell 7 records the setting.
if TRACE_CAPTURE_ENABLED and not tracing_on:
    print(f"WARNING: Trace capture is not on for {ENDPOINT_NAME}; do not report it as on (Common Issues).")

print("Trace capture:", f"on, {trace_sampling_percentage}% sampling" if tracing_on else "off")
# An unset async_inference_config reads back as Unassigned(), which is falsy.
async_on = bool(endpoint_config.async_inference_config)
if CONFIG.get("async_inference") and not async_on:
    print(f"WARNING: {ENDPOINT_NAME} is not an asynchronous endpoint. Do not report it as one (Common Issues).")
print("Endpoint mode:", "asynchronous" if async_on else "real-time")
# Instance pools name each provisioned type and its count; without them the variant runs on the
# deployed type.
pools = endpoint_description.production_variants[0].instance_pools or []
provisioned = ", ".join(f"{p.instance_type} x {p.current_instance_count}" for p in pools if p.current_instance_count)
print("Instance types:", provisioned or DEPLOY_INSTANCE_TYPE or CONFIG["instance_type"])

# Reserved capacity: SageMaker reports where the variant landed. Name the reservation, not its
# ARN, which contains an account ID. The template creates exactly one production variant.
on_reservation = None
_reservation = CONFIG.get("capacity_reservation")
if _reservation:
    _variant = endpoint_description.production_variants[0]
    live = _variant.capacity_reservation_config
    _used = (live.used_by_current_endpoint or 0) if live and live.ml_reservation_arn == _reservation["arn"] else 0
    _total = getattr(_variant, "current_instance_count", None)
    if _total is None:
        _total = CONFIG.get("instance_count", 1)
    # Every instance must be on the reservation; an ML reservation can place some on demand.
    on_reservation = bool(_used) and _used >= _total
    _reservation_name = _reservation["arn"].rsplit("/", 1)[-1]
    if on_reservation:
        print(f"Reserved capacity: {_reservation_name}, {_used} instance(s) in use")
    elif _used:
        print(f"WARNING: {_used} of {_total} instances of {ENDPOINT_NAME} are on {_reservation_name}; "
              "the rest run on on-demand capacity and are billed on demand. Ask the user "
              "(reserved-capacity.md Step 4).")
    else:
        print(f"WARNING: {ENDPOINT_NAME} is not running on {_reservation_name}; it runs on on-demand "
              "capacity and is billed on demand. Ask the user (reserved-capacity.md Step 4).")

# Cell 6: Test Inference

import sys

# The run-log writer, loaded before the request: Cell 6 records the first request of an
# asynchronous endpoint. A writer that does not load thus leaves no request without an entry.
sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

# The Hub document's example request matches the serving container's request schema ("inputs" for
# TGI/LMI text containers, "messages" for OpenAI-compatible vLLM/SGLang containers). A fixed
# payload fails on the containers that expect the other shape. Cell 2 rejected a missing request.
request_headers = {"content_type": CONFIG["example_payload"]["content_type"]}
if CONFIG["example_payload"].get("custom_attributes"):
    # The container routes on this header (for example route=/v1/videos/sync).
    request_headers["custom_attributes"] = CONFIG["example_payload"]["custom_attributes"]

if async_on:
    # An asynchronous endpoint (as Cell 5 read it) rejects a real-time request. It queues the
    # request Cell 4 put in S3 and answers at once with the output location and the failure
    # location: the result goes to the first, a failure to the second.
    invocation_timeout_seconds = CONFIG["async_inference"]["invocation_timeout_seconds"]
    accepted = endpoint.invoke_async(
        input_location=input_location,
        invocation_timeout_seconds=invocation_timeout_seconds,
        **request_headers,
    )
    print(f"Input location: {input_location}")
    print(f"Inference ID: {accepted.inference_id}")
    print(f"Output location: {accepted.output_location}")
    print(f"Failure location: {accepted.failure_location}")
    # The request is recorded before the wait of Cell 8, so a later turn finds its result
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
else:
    example_body = CONFIG["example_payload"]["body"]
    request_body = example_body if isinstance(example_body, (str, bytes)) else json.dumps(example_body)
    result = endpoint.invoke(body=request_body, **request_headers)
    print(f"Response: {result.body.read().decode('utf-8')}")

# Cell 7: Record the Deployment
# Record the deployment - one run-log entry, which later steps read
import sys

sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

entry_id = write_entry(
    PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="deployed",
    endpoint_name=ENDPOINT_NAME,
    endpoint_region=REGION,
    model_name=MODEL_NAME,
    model_id=CONFIG["model_id"],
    hub_name=CONFIG["hub_name"],
    hub_content_name=CONFIG["hub_content_name"],
    model_version=CONFIG["model_version"],
    instance_type=DEPLOY_INSTANCE_TYPE or CONFIG["instance_type"],
    inference_config_name=CONFIG.get("inference_config_name"),
    model_access=CONFIG["model_access"],
    license=CONFIG.get("license"),
    accept_eula=CONFIG.get("accept_eula", False),
    fallback_instance_types=CONFIG.get("fallback_instance_types", []),
    instance_pool_model_names=getattr(mb, "instance_pool_model_names", None),
    trace_capture=tracing_on,
    trace_sampling_percentage=trace_sampling_percentage,
    capacity_reservation=CONFIG.get("capacity_reservation"),
    on_reservation=on_reservation,
    async_inference=CONFIG.get("async_inference") if async_on else None,
)
print(f"Run-log entry: {entry_id}")

# Cell 8: Wait for the Result of the First Request

import time

from sagemaker.core.s3 import S3Downloader

# For an asynchronous endpoint alone, and only when the user chose the wait: a first request can
# run for one hour. Cell 7 recorded the deployment before this wait, because the endpoint exists
# and bills. A request that fails raises here. A wait that ends with no result raises here too.
if async_on and WAIT_FOR_ASYNC_RESULT:
    session = mb.sagemaker_session
    # invoke_async() returns the output location and the failure location, and no waiter, so poll the
    # two. A failed request writes no result, so a loop that reads the output location alone never ends.
    wait_seconds = invocation_timeout_seconds + _ASYNC_QUEUE_SECONDS if WAIT_SECONDS is None else WAIT_SECONDS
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
    # The result can be a video, so it goes to a file and not to memory. With an absolute path, the
    # run-log writer stores a file in the project by its place in the project.
    result_files = [
        os.path.abspath(name)
        for name in S3Downloader.download(
            accepted.output_location, os.path.join(PROJECT_DIR, _ASYNC_RESULT_SUBDIRECTORY), sagemaker_session=session
        )
    ]
    result_entry_id = write_entry(
        PROJECT_DIR, status="completed", request_entry=request_entry_id, result_files=result_files,
        **_ASYNC_REQUEST_ENTRY,
    )
    print(f"Result saved: {result_files}")
    print(f"Run-log entry: {result_entry_id}")
    with open(result_files[0], "rb") as result_file:
        response_head = result_file.read(_ASYNC_PREVIEW_LENGTH)
    # A NUL byte marks a binary result (a video, an image): show its size, not its bytes.
    preview = "binary data" if b"\x00" in response_head else response_head.decode("utf-8", errors="replace")
    print(f"Response ({os.path.getsize(result_files[0])} bytes): {preview}")
elif async_on:
    print("Cell 8 does not wait for the result. Step 3 of async-inference.md reads the result later.")
