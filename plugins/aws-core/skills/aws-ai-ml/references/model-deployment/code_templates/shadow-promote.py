# Cell 0 [markdown]: Promote the Shadow Model of a Shadow Test

# Cell 1: Setup

# The SDK comes from sdk-getting-started. Do not install or upgrade it here.

# Cell 2: Configuration

import os
import sys
import time

REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

from sagemaker.core import Attribution, set_attribution
from sagemaker.core.resources import Endpoint, EndpointConfig
from sagemaker.core.shapes import Tag

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# From the shadow test's start entry in the run log, or, with none, from what Find the Test read
# (references/shadow-test/manage-workflow.md).
ENDPOINT_NAME = "[ENDPOINT_NAME]"
ORIGINAL_CONFIG_NAME = "[ORIGINAL_CONFIG_NAME]"  # the configuration an undo returns to
SHADOW_CONFIG_NAME = "[SHADOW_CONFIG_NAME]"
PRODUCTION_VARIANT_NAME = "[PRODUCTION_VARIANT_NAME]"
SHADOW_VARIANT_NAME = "[SHADOW_VARIANT_NAME]"
START_ENTRY_ID = "[START_ENTRY_ID]"  # None when the run log has no start entry for this test
PROJECT_DIR = "[PROJECT_DIR]"  # the project the run log belongs to
# Run log: Cell 6 records the promotion through the run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
# Agent: if a SageMaker Project is active, set PROJECT_ID to the active ProjectId. Leave as None if not.
PROJECT_ID = None

for _label, _value in (
    ("REGION", REGION), ("ENDPOINT_NAME", ENDPOINT_NAME), ("ORIGINAL_CONFIG_NAME", ORIGINAL_CONFIG_NAME),
    ("SHADOW_CONFIG_NAME", SHADOW_CONFIG_NAME), ("PRODUCTION_VARIANT_NAME", PRODUCTION_VARIANT_NAME),
    ("SHADOW_VARIANT_NAME", SHADOW_VARIANT_NAME),
    ("PROJECT_DIR", PROJECT_DIR), ("RUN_LOG_WRITER_DIR", RUN_LOG_WRITER_DIR), ("RUN_LOG_STEP", RUN_LOG_STEP),
):
    if not isinstance(_value, str) or not _value.strip() or _value.startswith("["):
        raise ValueError(f"{_label} is not filled in (got {_value!r}).")
if START_ENTRY_ID is not None and (not isinstance(START_ENTRY_ID, str) or not START_ENTRY_ID.strip() or START_ENTRY_ID.startswith("[")):
    raise ValueError(f"START_ENTRY_ID is not filled in (got {START_ENTRY_ID!r}); use None when there is no start entry.")
# The run-log writer's rule for the iteration, checked before anything changes.
if isinstance(RUN_LOG_ITERATION, bool) or not isinstance(RUN_LOG_ITERATION, int) or RUN_LOG_ITERATION < 0:
    raise ValueError(f"RUN_LOG_ITERATION must be a whole number, 0 or more (got {RUN_LOG_ITERATION!r}).")
# A sagemaker-core whose EndpointConfig has no tracing_config reads no trace capture from the shadow configuration,
# so Cell 4 would create the promoted configuration without the test's.
if "tracing_config" not in EndpointConfig.model_fields:
    raise RuntimeError(
        "The installed sagemaker-core cannot carry trace capture to the promoted endpoint configuration. "
        "Nothing was changed; set the SDK up again through sdk-getting-started."
    )
# The new configuration; the timestamp keeps a second promotion on the same endpoint from colliding.
_config_suffix = f"-promoted-{time.strftime('%Y%m%d%H%M%S')}"
PROMOTED_CONFIG_NAME = ENDPOINT_NAME[: 63 - len(_config_suffix)] + _config_suffix
# The run-log writer Cell 6 uses, loaded before anything changes so a bad path stops here.
sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

# Cell 3: Check the Shadow Test

# Read-only. An unset field reads back as a falsy Unassigned.
endpoint = Endpoint.get(endpoint_name=ENDPOINT_NAME)
production = endpoint.production_variants or []
shadows = endpoint.shadow_production_variants or []
if endpoint.endpoint_status != "InService" or endpoint.endpoint_config_name != SHADOW_CONFIG_NAME:
    raise ValueError(
        f"Endpoint '{ENDPOINT_NAME}' is {endpoint.endpoint_status} on '{endpoint.endpoint_config_name}', "
        f"not InService on the shadow test's configuration '{SHADOW_CONFIG_NAME}'. Nothing was changed."
    )
if tuple(v.variant_name for v in production) != (PRODUCTION_VARIANT_NAME,):
    raise ValueError(f"Endpoint '{ENDPOINT_NAME}' does not have exactly one production variant named {PRODUCTION_VARIANT_NAME}.")
if SHADOW_VARIANT_NAME not in [v.variant_name for v in shadows]:
    raise ValueError(f"Endpoint '{ENDPOINT_NAME}' has no shadow variant named {SHADOW_VARIANT_NAME}.")
shadow_config = EndpointConfig.get(endpoint_config_name=SHADOW_CONFIG_NAME)
production_spec = shadow_config.production_variants[0]
shadow_spec = next(v for v in shadow_config.shadow_production_variants if v.variant_name == SHADOW_VARIANT_NAME)
# The shadow model's hosting configuration is for its own instance type; this test ran no other type.
if shadow_spec.instance_type != production_spec.instance_type:
    raise ValueError(
        f"The shadow model runs on {shadow_spec.instance_type} and production on "
        f"{production_spec.instance_type}; this template promotes only on the same instance type."
    )
# The shadow variant has no capacity reservation, so a variant built from it would run on on-demand capacity.
if production_spec.capacity_reservation_config:
    raise ValueError(
        f"Production variant {PRODUCTION_VARIANT_NAME} runs on reserved capacity; the promoted variant would run on "
        "on-demand capacity, so this template does not promote it. Nothing was changed."
    )
production_count = production[0].current_instance_count or production_spec.initial_instance_count
print(f"Shadow model: {shadow_spec.model_name} on {shadow_spec.instance_type}")
print(f"Production variant {PRODUCTION_VARIANT_NAME}: {production_count} instance(s), kept")

# Cell 4: Create the Promoted Endpoint Configuration

# One production variant and no shadow: the shadow model, with production's variant name, instance type and
# current instance count, so a monitoring configuration scoped to that variant keeps scoring it, and a scaling
# policy registered on it stays: SageMaker allows a model change on an autoscaled variant.
# The start (Cell 5 of shadow-start.py) set the shadow variant's name, Model, instance type and count, so the variant
# settings that are not about the model (routing, core dump, instance provisioning timeout) come from production's
# variant. The Model is the one the shadow variant names, from any source: a LoRA fine-tune's "-merged" Model, else
# the Model that Cell 4 of shadow-start.py built (a full fine-tune or a JumpStart model). Production's model settings
# (download and startup timeouts, volume size, AMI version) are not carried: the promoted variant keeps whatever model
# settings the shadow variant has, which the shadow model ran with in the test. SSM access is not carried either:
# sagemaker-core writes enable_ssm_access as EnableSsmAccess, which CreateEndpointConfig does not accept.
production_settings = {
    name: getattr(production_spec, name)
    for name in ("routing_config", "core_dump_config", "variant_instance_provision_timeout_in_seconds")
    if getattr(production_spec, name, None)
}
variant = shadow_spec.model_copy(update={
    "variant_name": PRODUCTION_VARIANT_NAME,
    "initial_instance_count": production_count,
    "initial_variant_weight": 1.0,
    **production_settings,
})
tags = [Tag(key="created-by", value="sagemaker-agent-skill"), Tag(key="created-by-workflow", value="shadow-test")]
if PROJECT_ID is not None:
    tags.append(Tag(key="sagemaker:project-id", value=PROJECT_ID))
# Settings of the shadow configuration that apply to the whole endpoint, trace capture included.
endpoint_settings = {
    name: getattr(shadow_config, name)
    for name in ("tracing_config", "metrics_config", "kms_key_id", "execution_role_arn")
    if getattr(shadow_config, name, None)
}
EndpointConfig.create(
    endpoint_config_name=PROMOTED_CONFIG_NAME, production_variants=[variant], tags=tags, **endpoint_settings
)
print(f"Promoted endpoint config: {PROMOTED_CONFIG_NAME}")

# Cell 5: Update the Endpoint

# Retaining variant properties keeps production's current (possibly autoscaled) instance count; a
# deployment configuration (canary or linear rollout, rollback alarms) is kept for the update.
retain = {"retain_all_variant_properties": True}
if endpoint.last_deployment_config:
    retain["retain_deployment_config"] = True
# Endpoint.update sends the endpoint's endpoint_config_name; wait_for_status prints the status as it polls, and
# raises FailedStatusError on a failed status. No timeout: a kept deployment configuration can run the update for
# up to 28,800 seconds.
endpoint.endpoint_config_name = PROMOTED_CONFIG_NAME
endpoint.update(**retain)
endpoint.wait_for_status("InService")
endpoint = Endpoint.get(endpoint_name=ENDPOINT_NAME)
promoted = endpoint.endpoint_config_name == PROMOTED_CONFIG_NAME and not endpoint.shadow_production_variants
if not promoted:
    raise RuntimeError(
        f"Endpoint '{ENDPOINT_NAME}' is on '{endpoint.endpoint_config_name}', not '{PROMOTED_CONFIG_NAME}' "
        f"with no shadow variant: SageMaker may have rolled the update back. FailureReason: {endpoint.failure_reason}"
    )
print(f"Endpoint {ENDPOINT_NAME} serves the shadow model as {PRODUCTION_VARIANT_NAME}; the shadow variant is gone.")

# Cell 6: Record the Promotion

entry_id = write_entry(
    PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="promoted",
    # The start entry holds the endpoint, variants and the configuration to roll back to. With none, name the endpoint
    # and that configuration: the clean-up deletes the shadow configuration, whose tag was the only other record.
    **({"start_entry_id": START_ENTRY_ID} if START_ENTRY_ID
       else {"endpoint_name": ENDPOINT_NAME, "original_endpoint_config_name": ORIGINAL_CONFIG_NAME}),
    promoted_endpoint_config_name=PROMOTED_CONFIG_NAME,
    shadow_model_name=shadow_spec.model_name,
)
print(f"Run-log entry: {entry_id}")
