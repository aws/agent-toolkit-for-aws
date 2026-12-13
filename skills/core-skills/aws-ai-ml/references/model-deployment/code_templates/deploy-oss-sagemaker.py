# Cell 0 [markdown]: Deploy Fine-Tuned OSS Model to SageMaker

# Cell 1: Setup

# The SDK comes from sdk-getting-started, at the baseline its Step 1 sets: that release carries TracingConfig
# and the other deploy options this template uses. Do not install or upgrade it here.

# Cell 2: Configuration

import json
import os
import time

os.environ["AWS_DEFAULT_REGION"] = "[REGION]"

from sagemaker.core import Attribution, set_attribution
from sagemaker.core.enums import EndpointType
from sagemaker.core.resources import Endpoint, InferenceComponent, ModelPackage, TrainingJob
from sagemaker.core.shapes import (
    InferenceComponentContainerSpecification,
    InferenceComponentSpecification,
    TracingConfig,
)
from sagemaker.serve import ModelBuilder

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# NOTE FOR AGENT: set whichever of these two the model arrived as (Step 1); the other to None.
TRAINING_JOB_NAME = "[TRAINING_JOB_NAME]"
MODEL_PACKAGE_ARN = "[MODEL_PACKAGE_ARN]"
# NOTE FOR AGENT: from a project leaderboard's hand-off (Step 1), the eval criteria's fully versioned
# Hub content ARN (hub-content/<hub>/JsonDoc/<name>/<version>); None if not known.
EVAL_CRITERIA_ARN = "[EVAL_CRITERIA_ARN]"
ROLE_ARN = "[ROLE_ARN]"
INSTANCE_TYPE = "[INSTANCE_TYPE]"
# True only when Step 2's --instance-type run prints True.
INSTANCE_OVERRIDE = False
ENDPOINT_NAME = "[ENDPOINT_NAME]"
PROJECT_DIR = "[PROJECT_DIR]"  # the project the run log belongs to
# Run log: Cell 7 records the deployment through the run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
# Endpoint type and deploy mode from Step 3 of the main workflow.
ENDPOINT_TYPE = "[ENDPOINT_TYPE]"  # "multi-adapter" | "single-model" (only with "new")
DEPLOY_MODE = "[DEPLOY_MODE]"  # "new" | "add" | "replace"
REPLACE_IC_NAME = "[REPLACE_IC_NAME]"  # only for "replace"
# Fallback instance types, in priority order, for a "new" endpoint without INSTANCE_OVERRIDE; on
# "multi-adapter" only from a LoRA model. Ignored for "add"/"replace" (Step 4c of the main workflow).
FALLBACK_INSTANCE_TYPES = []
# With fallbacks, how long SageMaker keeps trying for capacity across the instance pools, 300 to
# 3600 seconds (Step 4c of the main workflow).
INSTANCE_PROVISION_TIMEOUT_SECONDS = 1200
# Trace capture for a "new" endpoint (Step 4b of the main workflow). False only on the user's explicit
# request (Step 4b, or Common Issues).
TRACE_CAPTURE_ENABLED = True
TRACE_SAMPLING_PERCENTAGE = 100
# True only after the user accepts the model's license (Step 4 of the main workflow). The SDK
# requires it for a gated model: model_access "gated" in the get_model_details.py output
# (GatedBucket or HostingEulaUri set in the base model's Hub document), never the model name.
ACCEPT_EULA = [ACCEPT_EULA]
# Agent: if a SageMaker Project is active, set PROJECT_ID to the active ProjectId so what Cell 4
# creates is auto-associated via Lineage; associate an existing endpoint explicitly
# (../../projects/references/resource-association.md). Leave as None if no active project.
PROJECT_ID = None
# Cell 4 deploys a single-model real-time endpoint only as a new endpoint.
if ENDPOINT_TYPE not in ("multi-adapter", "single-model") or (
    ENDPOINT_TYPE == "single-model" and DEPLOY_MODE != "new"
):
    raise ValueError('Set ENDPOINT_TYPE to "multi-adapter", or to "single-model" with DEPLOY_MODE "new".')
if (
    isinstance(INSTANCE_PROVISION_TIMEOUT_SECONDS, bool)
    or not isinstance(INSTANCE_PROVISION_TIMEOUT_SECONDS, int)
    or not 300 <= INSTANCE_PROVISION_TIMEOUT_SECONDS <= 3600
):
    raise ValueError("Set INSTANCE_PROVISION_TIMEOUT_SECONDS to an integer from 300 to 3600.")
# A sagemaker-serve below the sdk-getting-started baseline ignores endpoint_type and adds inference components.
if ENDPOINT_TYPE == "single-model" and not hasattr(ModelBuilder, "merged_model_name"):
    raise RuntimeError("The installed sagemaker-serve cannot deploy a single-model real-time endpoint.")
# Adapter component name and, in "add"/"replace", the Model name Cell 3 builds. "add" and
# "replace" add a timestamp so they never collide, shortening the endpoint part to keep 63
# characters; "replace" switches the component name to REPLACE_IC_NAME in Cell 4.
# A single-model real-time endpoint has no inference components.
if DEPLOY_MODE in ("add", "replace"):
    _adapter_suffix = f"-adapter-{time.strftime('%Y%m%d%H%M%S')}"
    ADAPTER_IC_NAME = ENDPOINT_NAME[: 63 - len(_adapter_suffix)] + _adapter_suffix
elif ENDPOINT_TYPE == "multi-adapter":
    ADAPTER_IC_NAME = f"{ENDPOINT_NAME}-adapter"
else:
    ADAPTER_IC_NAME = None
if ADAPTER_IC_NAME:
    # The component this run creates or, in "replace", updates; the check-later reads it.
    print(f"Inference component: {REPLACE_IC_NAME if DEPLOY_MODE == 'replace' else ADAPTER_IC_NAME}")

# Cell 3: Build Model

# Exactly one source is set, with its placeholder replaced (Cell 2).
_source_id = str(TRAINING_JOB_NAME or MODEL_PACKAGE_ARN)
if bool(TRAINING_JOB_NAME) == bool(MODEL_PACKAGE_ARN) or _source_id.startswith("["):
    raise ValueError(
        "Set exactly one of TRAINING_JOB_NAME and MODEL_PACKAGE_ARN in Cell 2, and the other to None."
    )
if MODEL_PACKAGE_ARN:
    source = ModelPackage.get(model_package_name=MODEL_PACKAGE_ARN)
    print(f"Model package: {MODEL_PACKAGE_ARN}")
else:
    source = TrainingJob.get(training_job_name=TRAINING_JOB_NAME)
    print(f"Training job: {source.training_job_name}")
    print(f"Model package: {source.output_model_package_arn}")
# Recorded in the run-log entry for model monitoring; an unset field reads back as a falsy Unassigned.
SOURCE_MODEL_PACKAGE_ARN = MODEL_PACKAGE_ARN or source.output_model_package_arn or None

model_builder = ModelBuilder(
    model=source,
    role_arn=ROLE_ARN,
    instance_type=INSTANCE_TYPE,
)
# Apply the hosting config for INSTANCE_TYPE (image, env, and compute for this instance). It raises
# ValueError for an instance type the recipe does not publish. With INSTANCE_OVERRIDE, build()
# uses the Default configuration on INSTANCE_TYPE.
if not INSTANCE_OVERRIDE:
    model_builder.set_deployment_config(instance_type=INSTANCE_TYPE)
elif DEPLOY_MODE != "new" or not str(INSTANCE_TYPE).startswith("ml.") or str(INSTANCE_TYPE).count(".") != 2:
    raise ValueError("INSTANCE_OVERRIDE needs DEPLOY_MODE new and one instance type in Cell 2, such as ml.g7.24xlarge.")
# Set for every model; the SDK checks it only for a gated one (HostingEulaUri).
model_builder.accept_eula = ACCEPT_EULA
model = model_builder.build(
    model_name=ENDPOINT_NAME if DEPLOY_MODE == "new" else ADAPTER_IC_NAME
)
print(f"Model: {model.model_arn}")

# Cell 4: Deploy Endpoint

# SageMaker rejects data capture on inference-component endpoints; "new" sets trace capture below.

if DEPLOY_MODE in ("new", "add"):
    deploy_kwargs = dict(endpoint_name=ENDPOINT_NAME)
    if ENDPOINT_TYPE == "single-model":
        # The model on the endpoint's production variant. From a LoRA model, the SDK serves the
        # merged weights through a "-merged" Model it creates.
        deploy_kwargs["endpoint_type"] = EndpointType.MODEL_BASED
    else:
        deploy_kwargs["inference_component_name"] = ADAPTER_IC_NAME
    if DEPLOY_MODE == "new" and FALLBACK_INSTANCE_TYPES:  # see Cell 2
        deploy_kwargs["fallback_instance_types"] = FALLBACK_INSTANCE_TYPES
        deploy_kwargs["variant_instance_provision_timeout_in_seconds"] = INSTANCE_PROVISION_TIMEOUT_SECONDS
    if DEPLOY_MODE == "new" and TRACE_CAPTURE_ENABLED:
        # Set on the endpoint configuration deploy() creates; an existing endpoint keeps its own.
        deploy_kwargs["tracing_config"] = TracingConfig(
            enable_tracing=True, initial_sampling_percentage=TRACE_SAMPLING_PERCENTAGE
        )
    if PROJECT_ID is not None:
        # The SDK's deploy() puts the tag on each resource it creates.
        deploy_kwargs.setdefault("tags", []).append({"Key": "sagemaker:project-id", "Value": PROJECT_ID})
    try:
        endpoint = model_builder.deploy(**deploy_kwargs)
    finally:
        if ENDPOINT_TYPE == "single-model":
            # Printed even when deploy() raises; Cleanup deletes this "-merged" Model. None if none.
            print(f"Merged Model: {model_builder.merged_model_name}")
        if "fallback_instance_types" in deploy_kwargs:
            # Printed even when deploy() raises; Cleanup deletes these Models. {} if none.
            print(f"Fallback Models: {getattr(model_builder, 'instance_pool_model_names', None)}")
    if ENDPOINT_TYPE == "multi-adapter":
        # deploy() returns before the new component is InService.
        InferenceComponent.get(inference_component_name=ADAPTER_IC_NAME).wait_for_status("InService")
else:
    # "replace": point an existing inference component at the newly built model. This is
    # all-at-once and destructive — the previous model stops serving.
    ic = InferenceComponent.get(inference_component_name=REPLACE_IC_NAME)
    base_ic_name = ic.specification.base_inference_component_name
    # Set for a LoRA model: the adapter weights location deploy() would use. A private attribute of
    # the SDK's ModelBuilder (no public accessor exists).
    adapter_uri = getattr(model_builder, "_adapter_s3_uri", None)
    if base_ic_name:
        # Adapter component: only the adapter weights can change; the service keeps its base
        # component.
        if not adapter_uri:
            raise RuntimeError(
                f"{REPLACE_IC_NAME} is an adapter component, but this model is not a LoRA adapter"
            )
        specification = InferenceComponentSpecification(
            container=InferenceComponentContainerSpecification(artifact_url=adapter_uri)
        )
    else:
        # Best effort: a non-adapter component means a full fine-tune, which has no validated
        # workflow (overview Out of Scope). A LoRA Model on a base component would change nothing.
        if adapter_uri:
            raise RuntimeError(
                f"{REPLACE_IC_NAME} is not an adapter component; replace an adapter on the base "
                "component instead"
            )
        # Carry over everything except the model: compute requirements and startup parameters.
        specification = InferenceComponentSpecification(
            model_name=model.model_name,
            compute_resource_requirements=ic.specification.compute_resource_requirements,
            startup_parameters=ic.specification.startup_parameters,
        )
    ic.update(specification=specification)
    ic.wait_for_status("InService")
    ADAPTER_IC_NAME = REPLACE_IC_NAME
    endpoint = Endpoint.get(endpoint_name=ENDPOINT_NAME)

print(f"Endpoint: {endpoint.endpoint_name} ({ENDPOINT_TYPE}, deploy mode: {DEPLOY_MODE})")

# Cell 5: Verify Trace Capture

# Read again, so Cells 5-7 also run after the check-later. An endpoint without trace capture has an
# Unassigned tracing_config, which is falsy.
endpoint = Endpoint.get(endpoint_name=ENDPOINT_NAME)
tracing = endpoint.tracing_config
tracing_on = bool(tracing and tracing.enable_tracing)
trace_sampling_percentage = tracing.initial_sampling_percentage if tracing_on else None

# A warning, not an error: the endpoint exists and bills, and Cell 7 records the setting.
if DEPLOY_MODE == "new" and TRACE_CAPTURE_ENABLED and not tracing_on:
    print(f"WARNING: Trace capture is not on for {ENDPOINT_NAME}; do not report it as on (Common Issues).")
print("Trace capture:", f"on, {trace_sampling_percentage}% sampling" if tracing_on else "off")
# Report pool types when the variant has pools; otherwise INSTANCE_TYPE.
pools = endpoint.production_variants[0].instance_pools or []
provisioned = ", ".join(f"{p.instance_type} x {p.current_instance_count}" for p in pools if p.current_instance_count)
print("Instance types:", provisioned or INSTANCE_TYPE)

# Cell 6: Test Inference

output = endpoint.invoke(
    body=json.dumps(
        {
            "messages": [{"role": "user", "content": "What is the capital of France?"}],
        }
    ),
    content_type="application/json",
    # None on a single-model real-time endpoint; the SDK then omits it.
    inference_component_name=ADAPTER_IC_NAME,
)
print(f"Response: {output.body.read()}")

# Cell 7: Record the Deployment
# Record the deployment - one run-log entry, which later steps read
import sys

sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

# Every deployment, "add" and "replace" included, is a new entry, so an earlier entry, and the
# model package it records, survives.
entry_id = write_entry(
    PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="deployed",
    endpoint_name=ENDPOINT_NAME,
    endpoint_type=ENDPOINT_TYPE,
    deploy_mode=DEPLOY_MODE,
    inference_component_name=ADAPTER_IC_NAME,
    merged_model_name=getattr(model_builder, "merged_model_name", None),
    fallback_instance_types=FALLBACK_INSTANCE_TYPES if DEPLOY_MODE == "new" else [],  # see Cell 2
    instance_pool_model_names=getattr(model_builder, "instance_pool_model_names", None),
    model_package_arn=SOURCE_MODEL_PACKAGE_ARN,
    eval_criteria_arn=EVAL_CRITERIA_ARN or None,
    training_job_name=TRAINING_JOB_NAME or None,
    trace_capture=tracing_on,
    trace_sampling_percentage=trace_sampling_percentage,
)
print(f"Run-log entry: {entry_id}")
