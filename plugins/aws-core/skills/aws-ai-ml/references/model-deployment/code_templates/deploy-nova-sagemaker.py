# Cell 0 [markdown]: Deploy Nova Fine-Tuned Model to SageMaker

# Cell 1: Setup

# The SDK comes from sdk-getting-started. Do not install or upgrade it here: that can
# change the SDK that sdk-getting-started checked, and a running kernel keeps the old one loaded.

# Cell 2: Configuration

import json
import os

os.environ["AWS_DEFAULT_REGION"] = "[REGION]"

from sagemaker.core import Attribution, set_attribution
from sagemaker.core.resources import Endpoint, ModelPackage, TrainingJob
from sagemaker.core.shapes import TracingConfig
from sagemaker.serve import ModelBuilder

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# NOTE FOR AGENT: set whichever of these two the model arrived as (Step 1); the other to None.
TRAINING_JOB_NAME = "[TRAINING_JOB_NAME]"
MODEL_PACKAGE_ARN = "[MODEL_PACKAGE_ARN]"
ROLE_ARN = "[ROLE_ARN]"
INSTANCE_TYPE = "[INSTANCE_TYPE]"
# Fallback instance types, in priority order (Step 4c of the main workflow).
FALLBACK_INSTANCE_TYPES = []
# With fallbacks, how long SageMaker keeps trying for capacity across the instance pools, 300 to
# 3600 seconds (Step 4c of the main workflow).
INSTANCE_PROVISION_TIMEOUT_SECONDS = 1200
ENDPOINT_NAME = "[ENDPOINT_NAME]"
PROJECT_DIR = "[PROJECT_DIR]"  # the project the run log belongs to
# Run log: Cell 7 records the deployment through the run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
# Trace capture (Step 4b of the main workflow). False only on the user's explicit request (Step 4b, or
# Common Issues).
TRACE_CAPTURE_ENABLED = True
TRACE_SAMPLING_PERCENTAGE = 100
# Agent: if a SageMaker Project is active in conversation context, set PROJECT_ID
# to the active ProjectId so the endpoint is auto-associated via Lineage.
# Leave as None if no active project. See ../../projects/references/resource-association.md.
PROJECT_ID = None

# Cell 3: Build Model

# Exactly one source is set, with its placeholder replaced (Cell 2).
_source_id = str(TRAINING_JOB_NAME or MODEL_PACKAGE_ARN)
if bool(TRAINING_JOB_NAME) == bool(MODEL_PACKAGE_ARN) or _source_id.startswith("["):
    raise ValueError(
        "Set exactly one of TRAINING_JOB_NAME and MODEL_PACKAGE_ARN in Cell 2, and the other to None."
    )
if (
    isinstance(INSTANCE_PROVISION_TIMEOUT_SECONDS, bool)
    or not isinstance(INSTANCE_PROVISION_TIMEOUT_SECONDS, int)
    or not 300 <= INSTANCE_PROVISION_TIMEOUT_SECONDS <= 3600
):
    raise ValueError("Set INSTANCE_PROVISION_TIMEOUT_SECONDS in Cell 2 to an integer from 300 to 3600.")
# ModelBuilder reads the Nova variant and hosting config from the model package either way.
if MODEL_PACKAGE_ARN:
    source = ModelPackage.get(model_package_name=MODEL_PACKAGE_ARN)
    print(f"Model package: {MODEL_PACKAGE_ARN}")
    # For any other package the SDK needs the training job (Step 1 of the reference).
    if source.managed_storage_type != "Restricted":
        raise RuntimeError(
            f"{MODEL_PACKAGE_ARN} is not a Restricted model package. Set TRAINING_JOB_NAME to the "
            "training job that produced it and MODEL_PACKAGE_ARN to None."
        )
else:
    source = TrainingJob.get(training_job_name=TRAINING_JOB_NAME)
    print(f"Training job: {source.training_job_name}")
    print(f"Model package: {source.output_model_package_arn}")
# Recorded in the run-log entry; an unset field reads back as a falsy Unassigned.
SOURCE_MODEL_PACKAGE_ARN = MODEL_PACKAGE_ARN or source.output_model_package_arn or None

model_builder = ModelBuilder(
    model=source,
    role_arn=ROLE_ARN,
    instance_type=INSTANCE_TYPE,
)
model = model_builder.build()
print(f"Model: {model.model_name}")
print(f"Image: {model_builder.image_uri}")
print(f"Env vars: {model_builder.env_vars}")

# Cell 4: Deploy Endpoint

deploy_kwargs = dict(endpoint_name=ENDPOINT_NAME)
if TRACE_CAPTURE_ENABLED:
    # Set on the endpoint configuration deploy() creates.
    deploy_kwargs["tracing_config"] = TracingConfig(
        enable_tracing=True, initial_sampling_percentage=TRACE_SAMPLING_PERCENTAGE
    )
if PROJECT_ID is not None:
    deploy_kwargs.setdefault("tags", []).append({"Key": "sagemaker:project-id", "Value": PROJECT_ID})
if FALLBACK_INSTANCE_TYPES:
    # Instance pools: INSTANCE_TYPE first, then these in order.
    deploy_kwargs["fallback_instance_types"] = FALLBACK_INSTANCE_TYPES
    deploy_kwargs["variant_instance_provision_timeout_in_seconds"] = INSTANCE_PROVISION_TIMEOUT_SECONDS

try:
    endpoint = model_builder.deploy(**deploy_kwargs)
finally:
    if "fallback_instance_types" in deploy_kwargs:
        # Printed even when deploy() raises; Cleanup deletes these Models. {} if none.
        print(f"Fallback Models: {getattr(model_builder, 'instance_pool_model_names', None)}")
print(f"Endpoint: {endpoint.endpoint_name}")
print(f"Status: {endpoint.endpoint_status}")

# Cell 5: Verify Trace Capture

# An endpoint without trace capture has an Unassigned tracing_config, which is falsy.
endpoint_description = Endpoint.get(endpoint_name=ENDPOINT_NAME)
tracing = endpoint_description.tracing_config
tracing_on = bool(tracing and tracing.enable_tracing)
trace_sampling_percentage = tracing.initial_sampling_percentage if tracing_on else None

# A warning, not an error: the endpoint exists and bills, and Cell 7 records the setting.
if TRACE_CAPTURE_ENABLED and not tracing_on:
    print(f"WARNING: Trace capture is not on for {ENDPOINT_NAME}; do not report it as on (Common Issues).")
print("Trace capture:", f"on, {trace_sampling_percentage}% sampling" if tracing_on else "off")
# Instance pools name each provisioned type and its count; without them the variant runs on INSTANCE_TYPE.
pools = endpoint_description.production_variants[0].instance_pools or []
provisioned = ", ".join(f"{p.instance_type} x {p.current_instance_count}" for p in pools if p.current_instance_count)
print("Instance types:", provisioned or INSTANCE_TYPE)

# Cell 6: Test Inference

output = endpoint.invoke(
    body=json.dumps(
        {
            "messages": [{"role": "user", "content": "What is the capital of France?"}],
            "max_tokens": 50,
        }
    ),
    content_type="application/json",
)
print(f"Response: {json.loads(output.body.read())}")

# Cell 7: Record the Deployment
# Record the deployment - one run-log entry, which later steps read
import sys

sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

entry_id = write_entry(
    PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="deployed",
    endpoint_name=ENDPOINT_NAME,
    model_package_arn=SOURCE_MODEL_PACKAGE_ARN,
    training_job_name=TRAINING_JOB_NAME or None,
    fallback_instance_types=FALLBACK_INSTANCE_TYPES,
    instance_pool_model_names=getattr(model_builder, "instance_pool_model_names", None),
    trace_capture=tracing_on,
    trace_sampling_percentage=trace_sampling_percentage,
)
print(f"Run-log entry: {entry_id}")
