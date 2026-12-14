# Cell 0 [markdown]: Start a Shadow Test on a SageMaker Endpoint

# Cell 1: Setup

# The SDK comes from sdk-getting-started, at the baseline its Step 1 sets: that release has ModelBuilder.deploy(shadow=True),
# which also adds a JumpStart model as the shadow variant, TracingConfig and the shadow eligibility check.
# Do not install or upgrade it here.

# Cell 2: Configuration

import os
import re
import sys
import time

REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

from sagemaker.core import Attribution, set_attribution
from sagemaker.core.resources import Endpoint, EndpointConfig, Model, ModelPackage, TrainingJob
from sagemaker.core.shapes import DesiredWeightAndCapacity, TracingConfig
from sagemaker.serve import ModelBuilder

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# NOTE FOR AGENT: set the one the shadow model came as, and the others to None.
TRAINING_JOB_NAME = "[TRAINING_JOB_NAME]"
MODEL_PACKAGE_ARN = "[MODEL_PACKAGE_ARN]"
# A JumpStart model's ID: the segment after Model/ in its hub content ARN.
JUMPSTART_MODEL_ID = "[JUMPSTART_MODEL_ID]"
# NOTE FOR AGENT: with JUMPSTART_MODEL_ID, the version the plan names (the HubContentVersion that
# references/shadow-test/start-workflow.md Step 3 read); else None, unquoted.
JUMPSTART_MODEL_VERSION = "[JUMPSTART_MODEL_VERSION]"
# NOTE FOR AGENT: the eval criteria's fully versioned Hub content ARN when the request or the conversation
# names one (references/shadow-test/start-workflow.md Step 1), or None if not known.
EVAL_CRITERIA_ARN = "[EVAL_CRITERIA_ARN]"
ROLE_ARN = "[ROLE_ARN]"
# The production endpoint, which gets the shadow variant.
ENDPOINT_NAME = "[ENDPOINT_NAME]"
# The shadow variant's hosting configuration and size.
SHADOW_INSTANCE_TYPE = "[SHADOW_INSTANCE_TYPE]"
SHADOW_INSTANCE_COUNT = [SHADOW_INSTANCE_COUNT]
SHADOW_VARIANT_NAME = "[SHADOW_VARIANT_NAME]"
# Shadow traffic rate, in percent: the plan's rate (100 by default), a whole number from 1 to 100, unquoted. Cell 7
# sets production's weight to 100 and the shadow's to this value; SageMaker copies shadow / production of the requests
# to the shadow.
SHADOW_PERCENT = [SHADOW_PERCENT]
# Trace capture for both variants, on the shadow endpoint configuration.
TRACE_SAMPLING_PERCENTAGE = 100
# True only after the user accepts the shadow model's license (references/shadow-test/start-workflow.md Step 5).
ACCEPT_EULA = [ACCEPT_EULA]
# Replace mode (references/shadow-test/start-workflow.md): True, unquoted, to put this shadow model in place of the
# shadow variant of the test running on ENDPOINT_NAME; else False.
REPLACE_SHADOW = [REPLACE_SHADOW]
# NOTE FOR AGENT: the running test's values in replace mode; else None, unquoted.
# The configuration before the running test, which a stop returns to: its start entry's
# original_endpoint_config_name, else its shadow configuration's shadow-test-original-endpoint-config tag.
ORIGINAL_CONFIG_NAME = "[ORIGINAL_CONFIG_NAME]"
# The running shadow variant's name.
CURRENT_SHADOW_VARIANT_NAME = "[CURRENT_SHADOW_VARIANT_NAME]"
# The running test's start entry id; None also in replace mode when the run log has no start entry for it.
REPLACES_ENTRY_ID = "[REPLACES_ENTRY_ID]"
PROJECT_DIR = "[PROJECT_DIR]"  # the project the run log belongs to
# Run log: Cell 6 records the test and Cell 8 what it read back, with the run-log writer
# (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
# Agent: if a SageMaker Project is active, set PROJECT_ID to the active ProjectId so what Cell 5
# creates is auto-associated via Lineage. Leave as None if no active project.
PROJECT_ID = None

if isinstance(SHADOW_PERCENT, bool) or not isinstance(SHADOW_PERCENT, int) or not 1 <= SHADOW_PERCENT <= 100:
    raise ValueError(f"SHADOW_PERCENT must be a whole number from 1 to 100, unquoted (got {SHADOW_PERCENT!r}).")
if isinstance(SHADOW_INSTANCE_COUNT, bool) or not isinstance(SHADOW_INSTANCE_COUNT, int) or SHADOW_INSTANCE_COUNT < 1:
    raise ValueError(f"SHADOW_INSTANCE_COUNT must be a whole number, 1 or more (got {SHADOW_INSTANCE_COUNT!r}).")
# The SDK reads a quoted "False" as true, which accepts the license.
if not isinstance(ACCEPT_EULA, bool):
    raise ValueError(f"ACCEPT_EULA must be True or False, unquoted (got {ACCEPT_EULA!r}).")
# A quoted "False" reads as true here too.
if not isinstance(REPLACE_SHADOW, bool):
    raise ValueError(f"REPLACE_SHADOW must be True or False, unquoted (got {REPLACE_SHADOW!r}).")
# A missing value stops here, before Cell 4 creates anything. SageMaker reads the shadow variant's name only after
# Cells 4 and 5 created Models, and Cell 6 records the run-log values after Cell 5 changed the endpoint.
for _label, _value in (
    ("REGION", REGION), ("ENDPOINT_NAME", ENDPOINT_NAME), ("ROLE_ARN", ROLE_ARN),
    ("SHADOW_INSTANCE_TYPE", SHADOW_INSTANCE_TYPE), ("SHADOW_VARIANT_NAME", SHADOW_VARIANT_NAME),
    ("PROJECT_DIR", PROJECT_DIR), ("RUN_LOG_WRITER_DIR", RUN_LOG_WRITER_DIR), ("RUN_LOG_STEP", RUN_LOG_STEP),
):
    if not isinstance(_value, str) or not _value.strip() or _value.startswith("["):
        raise ValueError(f"{_label} is not filled in (got {_value!r}).")
# Exactly one source of the shadow model is set, with its placeholder replaced.
_source_ids = [_value for _value in (TRAINING_JOB_NAME, MODEL_PACKAGE_ARN, JUMPSTART_MODEL_ID) if _value]
if len(_source_ids) != 1 or str(_source_ids[0]).startswith("["):
    raise ValueError(
        "Set exactly one of TRAINING_JOB_NAME, MODEL_PACKAGE_ARN and JUMPSTART_MODEL_ID in Cell 2, and the others "
        "to None."
    )
# A JumpStart model builds the version the plan names: without one, the SDK builds the latest version at build time.
if JUMPSTART_MODEL_ID and (
    not isinstance(JUMPSTART_MODEL_VERSION, str) or not JUMPSTART_MODEL_VERSION.strip()
    or JUMPSTART_MODEL_VERSION.startswith("[")
):
    raise ValueError(f"JUMPSTART_MODEL_VERSION is not filled in (got {JUMPSTART_MODEL_VERSION!r}).")
if not JUMPSTART_MODEL_ID and JUMPSTART_MODEL_VERSION is not None:
    raise ValueError("JUMPSTART_MODEL_VERSION is for a JumpStart model only: set it to None.")
# SageMaker's VariantName rule: the service model's pattern, and at most 63 characters.
if len(SHADOW_VARIANT_NAME) > 63 or not re.fullmatch(r"[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}", SHADOW_VARIANT_NAME):
    raise ValueError(
        "SHADOW_VARIANT_NAME must be at most 63 letters, digits and hyphens, with a letter or digit at each end "
        f"(got {SHADOW_VARIANT_NAME!r})."
    )
# Replace mode needs the running test's values; a new test takes none of them.
if REPLACE_SHADOW:
    for _label, _value in (
        ("ORIGINAL_CONFIG_NAME", ORIGINAL_CONFIG_NAME), ("CURRENT_SHADOW_VARIANT_NAME", CURRENT_SHADOW_VARIANT_NAME),
    ):
        if not isinstance(_value, str) or not _value.strip() or _value.startswith("["):
            raise ValueError(f"{_label} is not filled in (got {_value!r}); replace mode needs it.")
    if REPLACES_ENTRY_ID is not None and (
        not isinstance(REPLACES_ENTRY_ID, str) or not REPLACES_ENTRY_ID.strip() or REPLACES_ENTRY_ID.startswith("[")
    ):
        raise ValueError(
            f"REPLACES_ENTRY_ID is not filled in (got {REPLACES_ENTRY_ID!r}); use None when there is no start entry."
        )
    # deploy(shadow=True) refuses a variant name the endpoint already has.
    if SHADOW_VARIANT_NAME == CURRENT_SHADOW_VARIANT_NAME:
        raise ValueError("SHADOW_VARIANT_NAME must differ from the running shadow variant's name.")
elif (ORIGINAL_CONFIG_NAME, CURRENT_SHADOW_VARIANT_NAME, REPLACES_ENTRY_ID) != (None, None, None):
    raise ValueError(
        "ORIGINAL_CONFIG_NAME, CURRENT_SHADOW_VARIANT_NAME and REPLACES_ENTRY_ID are for replace mode only: "
        "set each to None when REPLACE_SHADOW is False."
    )
# The run-log writer's rule for the iteration.
if isinstance(RUN_LOG_ITERATION, bool) or not isinstance(RUN_LOG_ITERATION, int) or RUN_LOG_ITERATION < 0:
    raise ValueError(f"RUN_LOG_ITERATION must be a whole number, 0 or more (got {RUN_LOG_ITERATION!r}).")
# Recorded in Cell 6 as well; None means not known.
if EVAL_CRITERIA_ARN is not None and (
    not isinstance(EVAL_CRITERIA_ARN, str) or not EVAL_CRITERIA_ARN.strip() or EVAL_CRITERIA_ARN.startswith("[")
):
    raise ValueError(f"EVAL_CRITERIA_ARN is not filled in (got {EVAL_CRITERIA_ARN!r}); use None if not known.")
# A sagemaker-serve below the sdk-getting-started baseline has no shadow deployment.
if not hasattr(ModelBuilder, "shadow_ineligibility_reason"):
    raise RuntimeError("The installed sagemaker-serve cannot deploy a shadow variant.")
# The Model of Cell 4. The timestamp prevents a name collision with a second test on the endpoint.
_model_suffix = f"-shadow-{time.strftime('%Y%m%d%H%M%S')}"
BUILT_MODEL_NAME = ENDPOINT_NAME[: 63 - len(_model_suffix)] + _model_suffix
# The run-log writer of Cells 6 and 8, loaded here so each can run again on its own (Step 9).
sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

# Cell 3: Check the Production Endpoint

# Read-only. The same check deploy(shadow=True) makes before it creates anything. It also refuses an endpoint
# with other than one production variant ("has <n> production variants"), so Cell 7 sets the only one.
reason = ModelBuilder.shadow_ineligibility_reason(ENDPOINT_NAME)
if reason:
    raise ValueError(f"Endpoint '{ENDPOINT_NAME}' cannot take a shadow variant: {reason}.")
endpoint = Endpoint.get(endpoint_name=ENDPOINT_NAME)
# The checks below read the current configuration: Cell 5 copies its production variant and settings.
CURRENT_CONFIG_NAME = endpoint.endpoint_config_name
current_config = EndpointConfig.get(endpoint_config_name=CURRENT_CONFIG_NAME)
# Cell 5 replaces an existing shadow variant, which ends the test that runs: only replace mode does that, and only
# for the shadow variant it names.
_shadow_names = tuple(v.variant_name for v in current_config.shadow_production_variants or [])
if _shadow_names and not REPLACE_SHADOW:
    raise ValueError(
        f"Endpoint '{ENDPOINT_NAME}' already has a shadow variant ({', '.join(_shadow_names)}) on "
        f"'{CURRENT_CONFIG_NAME}'; only replace mode replaces it."
    )
if REPLACE_SHADOW and not _shadow_names:
    raise ValueError(f"Endpoint '{ENDPOINT_NAME}' has no shadow variant on '{CURRENT_CONFIG_NAME}' to replace.")
if REPLACE_SHADOW and _shadow_names != (CURRENT_SHADOW_VARIANT_NAME,):
    raise ValueError(
        f"Endpoint '{ENDPOINT_NAME}' runs shadow variant {', '.join(_shadow_names)} on '{CURRENT_CONFIG_NAME}', "
        f"not {CURRENT_SHADOW_VARIANT_NAME}."
    )
production_variant = current_config.production_variants[0]
PRODUCTION_VARIANT_NAME = production_variant.variant_name
if REPLACE_SHADOW:
    # A stop still returns to the configuration before the running test, so it must exist (the read raises when it
    # does not), have no shadow variant, and serve production's Model.
    original_config = EndpointConfig.get(endpoint_config_name=ORIGINAL_CONFIG_NAME)
    if original_config.shadow_production_variants:
        raise ValueError(
            f"'{ORIGINAL_CONFIG_NAME}' has a shadow variant, so it is not the configuration before the test."
        )
    if [v.model_name for v in original_config.production_variants or []] != [production_variant.model_name]:
        raise ValueError(
            f"'{ORIGINAL_CONFIG_NAME}' does not serve production's Model '{production_variant.model_name}', so a "
            "stop to it would change production."
        )
else:
    # The configuration before the test, which a stop returns to.
    ORIGINAL_CONFIG_NAME = CURRENT_CONFIG_NAME
# Cell 5 copies the data capture setting to the new configuration, and SageMaker rejects
# DataCaptureConfig.EnableCapture and TracingConfig.EnableTracing both true. Data capture switched off is refused
# too: SageMaker reads an absent EnableCapture as true, and the SDK drops a False one from the request. An unset
# DataCaptureConfig reads back as a falsy Unassigned.
_data_capture = current_config.data_capture_config
if _data_capture:
    raise ValueError(
        f"'{CURRENT_CONFIG_NAME}' has data capture configured, which the shadow configuration cannot keep beside "
        "trace capture."
    )
# deploy(shadow=True) sends production's variant back as it reads it, and sagemaker-core writes enable_ssm_access as
# EnableSsmAccess, which CreateEndpointConfig does not accept, so SSM access on production stops here.
if getattr(production_variant, "enable_ssm_access", None):
    raise ValueError(
        f"Endpoint '{ENDPOINT_NAME}' has SSM access on its production variant, which the shadow configuration "
        "cannot keep."
    )
# SageMaker refuses these. For instance pools, it returns "ShadowProductionVariants are not supported for
# heterogeneous endpoints using InstancePools". It accepts managed instance scaling only on an endpoint configuration
# for inference components, which takes no shadow variant. It takes no shadow variant on ml.inf1 instances. An unset
# field reads back as a falsy Unassigned.
if production_variant.instance_pools:
    raise ValueError(f"Endpoint '{ENDPOINT_NAME}' uses instance pools, which take no shadow variant.")
if production_variant.managed_instance_scaling:
    raise ValueError(
        f"Endpoint '{ENDPOINT_NAME}' uses managed instance scaling, which takes no shadow variant."
    )
if str(production_variant.instance_type).startswith("ml.inf1."):
    raise ValueError(f"Endpoint '{ENDPOINT_NAME}' runs on ml.inf1 instances, which take no shadow variant.")
if SHADOW_VARIANT_NAME == PRODUCTION_VARIANT_NAME:
    raise ValueError("SHADOW_VARIANT_NAME must differ from the production variant's name.")
production_model = Model.get(model_name=production_variant.model_name)
# A shadow variant mirrors one container's model, and SageMaker takes none beside a multi-model one.
production_containers = (
    [production_model.primary_container]
    if production_model.primary_container
    else list(production_model.containers or [])
)
if len(production_containers) != 1:
    raise ValueError(
        f"Production Model '{production_model.model_name}' has {len(production_containers)} containers; "
        "a shadow variant needs one."
    )
production_container = production_containers[0]
if str(production_container.mode) == "MultiModel":
    raise ValueError(
        f"Production Model '{production_model.model_name}' is a multi-model container, which takes no "
        "shadow variant."
    )
# The template does not carry production's VPC or network isolation settings to the shadow model.
if production_model.vpc_config or production_model.enable_network_isolation:
    raise ValueError(
        f"Production Model '{production_model.model_name}' runs in a VPC or with network isolation, "
        "which this template does not carry to the shadow model."
    )
# What production serves, which Cell 4 compares the shadow model with.
PRODUCTION_IMAGE = str(production_container.image)
PRODUCTION_ARTIFACTS = str(
    production_container.model_data_url
    or getattr(getattr(production_container.model_data_source, "s3_data_source", None), "s3_uri", None)
    or ""
)
print(f"Production endpoint: {ENDPOINT_NAME} on {CURRENT_CONFIG_NAME}")
print(f"Production variant: {PRODUCTION_VARIANT_NAME}")
print(f"Original endpoint config: {ORIGINAL_CONFIG_NAME}")

# Cell 4: Build the Shadow Model

if JUMPSTART_MODEL_ID:
    # A JumpStart model has no model package. The SDK takes its hosting configuration for SHADOW_INSTANCE_TYPE.
    source = JUMPSTART_MODEL_ID
    SOURCE_MODEL_PACKAGE_ARN = None
else:
    if MODEL_PACKAGE_ARN:
        source = ModelPackage.get(model_package_name=MODEL_PACKAGE_ARN)
    else:
        source = TrainingJob.get(training_job_name=TRAINING_JOB_NAME)
    # An unset field reads back as a falsy Unassigned.
    SOURCE_MODEL_PACKAGE_ARN = MODEL_PACKAGE_ARN or source.output_model_package_arn or None
    # A Serverless Model Customization training job registers a model package. A job without one is
    # another kind of model, which this template does not take.
    if SOURCE_MODEL_PACKAGE_ARN is None:
        raise ValueError(
            f"Training job '{TRAINING_JOB_NAME}' registered no model package, so it is not a fine-tuned "
            "model from SageMaker Serverless Model Customization."
        )
print(f"Shadow model package: {SOURCE_MODEL_PACKAGE_ARN}")

model_builder = ModelBuilder(model=source, role_arn=ROLE_ARN, instance_type=SHADOW_INSTANCE_TYPE)
if JUMPSTART_MODEL_ID:
    # The version the plan names; unset, the SDK builds the latest one ("*").
    model_builder.model_version = JUMPSTART_MODEL_VERSION
else:
    # Applies the published hosting configuration for SHADOW_INSTANCE_TYPE; raises for a type the
    # recipe does not publish.
    model_builder.set_deployment_config(instance_type=SHADOW_INSTANCE_TYPE)
# Set for every model; the SDK checks it only for a gated one (HostingEulaUri).
model_builder.accept_eula = ACCEPT_EULA
model = model_builder.build(model_name=BUILT_MODEL_NAME)
print(f"Built Model: {model.model_name}")

# The shadow serves a LoRA fine-tune's merged weights (Cell 5 builds a "-merged" Model from them), else
# the artifacts of the Model just built. Production's own model is a valid shadow model on another instance type
# (the test compares the types); on production's type too, the two variants would be the same.
# A fine-tune's build() creates the Model with a one-element Containers list, which reads back in place of
# PrimaryContainer.
_shadow_containers = [model.primary_container] if model.primary_container else list(model.containers or [])
if len(_shadow_containers) != 1:
    raise ValueError(f"Built Model '{model.model_name}' has {len(_shadow_containers)} containers; expected one.")
_shadow_container = _shadow_containers[0]
SHADOW_ARTIFACTS = str(
    (None if JUMPSTART_MODEL_ID else model_builder.get_merged_weights_s3_uri())
    or _shadow_container.model_data_url
    or getattr(getattr(_shadow_container.model_data_source, "s3_data_source", None), "s3_uri", None)
    or ""
)
if (
    PRODUCTION_ARTIFACTS
    and str(_shadow_container.image) == PRODUCTION_IMAGE
    and SHADOW_ARTIFACTS.rstrip("/") == PRODUCTION_ARTIFACTS.rstrip("/")
    and SHADOW_INSTANCE_TYPE == str(production_variant.instance_type)
):
    raise ValueError(
        f"The shadow model runs production's image and model artifacts ({PRODUCTION_ARTIFACTS}) on production's "
        f"instance type, so the two variants would be the same model on the same type. Choose another instance type "
        f"or another shadow model. Model '{model.model_name}' was built and serves nothing."
    )
print(f"Shadow model artifacts: {SHADOW_ARTIFACTS}")

# Cell 5: Add the Shadow Variant

tags = [
    # Labels that mark what this workflow created.
    {"Key": "created-by", "Value": "sagemaker-agent-skill"},
    {"Key": "created-by-workflow", "Value": "shadow-test"},
    # The configuration before the test (in replace mode, before the test it replaces), which a stop
    # returns to. A stop with no run-log entry reads this tag.
    {"Key": "shadow-test-original-endpoint-config", "Value": ORIGINAL_CONFIG_NAME},
]
if PROJECT_ID is not None:
    tags.append({"Key": "sagemaker:project-id", "Value": PROJECT_ID})
try:
    # Creates the shadow endpoint configuration (production variant as is, the shadow model as the
    # shadow variant, in place of a running one), updates the endpoint to it in place, and waits until InService.
    # The shadow serves a LoRA fine-tune's "-merged" Model, which deploy() creates, else the Model of Cell 4.
    model_builder.deploy(
        endpoint_name=ENDPOINT_NAME,
        shadow=True,
        shadow_variant_name=SHADOW_VARIANT_NAME,
        instance_type=SHADOW_INSTANCE_TYPE,
        initial_instance_count=SHADOW_INSTANCE_COUNT,
        tracing_config=TracingConfig(enable_tracing=True, initial_sampling_percentage=TRACE_SAMPLING_PERCENTAGE),
        tags=tags,
        wait=True,
    )
finally:
    # Printed even when deploy() raises, so a failure still names what exists. None if not created.
    print(f"Merged Model: {getattr(model_builder, 'merged_model_name', None)}")
    print(f"Shadow endpoint config: {getattr(model_builder, 'shadow_endpoint_config_name', None)}")
SHADOW_CONFIG_NAME = model_builder.shadow_endpoint_config_name
MERGED_MODEL_NAME = getattr(model_builder, "merged_model_name", None)

# Cell 6: Record the Shadow Test

# Recorded when the shadow serves, so a stop finds the test if a later cell fails. It uses only the
# plain values above, so it can run again on its own (Step 9).
START_ENTRY_ID = write_entry(
    PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="running",
    test_type="shadow-test",
    endpoint_name=ENDPOINT_NAME,
    original_endpoint_config_name=ORIGINAL_CONFIG_NAME,
    shadow_endpoint_config_name=SHADOW_CONFIG_NAME,
    production_variant_name=PRODUCTION_VARIANT_NAME,
    shadow_variant_name=SHADOW_VARIANT_NAME,
    shadow_instance_type=SHADOW_INSTANCE_TYPE,
    shadow_instance_count=SHADOW_INSTANCE_COUNT,
    shadow_percent=SHADOW_PERCENT,
    built_model_name=BUILT_MODEL_NAME,
    merged_model_name=MERGED_MODEL_NAME,
    model_package_arn=SOURCE_MODEL_PACKAGE_ARN,
    eval_criteria_arn=EVAL_CRITERIA_ARN or None,
    training_job_name=TRAINING_JOB_NAME or None,
    jumpstart_model_id=JUMPSTART_MODEL_ID or None,
    jumpstart_model_version=JUMPSTART_MODEL_VERSION,
    # Replace mode: the test this one replaced.
    **({"replaces_entry_id": REPLACES_ENTRY_ID, "replaced_shadow_variant_name": CURRENT_SHADOW_VARIANT_NAME}
       if REPLACE_SHADOW else {}),
)
print(f"Run-log entry: {START_ENTRY_ID}")
# The replaced test has ended: Find the Test (references/shadow-test/manage-workflow.md) skips a start entry that
# a later replaced entry names.
if REPLACE_SHADOW and REPLACES_ENTRY_ID:
    replaced_entry_id = write_entry(
        PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="replaced",
        start_entry_id=REPLACES_ENTRY_ID,
        replaced_by_entry_id=START_ENTRY_ID,
    )
    print(f"Run-log entry: {replaced_entry_id}")

# Cell 7: Set the Shadow Traffic Rate

# Cell 5 keeps production's weight and gives the shadow 1.0: until this cell runs,
# SageMaker copies 1.0 / production's old weight of the requests. Production weight 100 changes no
# live traffic, because it is the only production variant.
endpoint = Endpoint.get(endpoint_name=ENDPOINT_NAME)
endpoint.update_weights_and_capacities(
    desired_weights_and_capacities=[
        DesiredWeightAndCapacity(variant_name=PRODUCTION_VARIANT_NAME, desired_weight=100),
        DesiredWeightAndCapacity(variant_name=SHADOW_VARIANT_NAME, desired_weight=SHADOW_PERCENT),
    ]
)
endpoint.wait_for_status("InService")

# Cell 8: Verify the Shadow Test

endpoint = Endpoint.get(endpoint_name=ENDPOINT_NAME)
weights = {v.variant_name: v.current_weight for v in endpoint.production_variants or []}
shadow_weights = {v.variant_name: v.current_weight for v in endpoint.shadow_production_variants or []}
tracing = endpoint.tracing_config
tracing_on = bool(tracing and tracing.enable_tracing)
trace_sampling_percentage = tracing.initial_sampling_percentage if tracing_on else None
# The shadow traffic rate: SageMaker copies min(100, shadow / production) of the requests; None when either weight
# is unreadable. An unset weight reads back as Unassigned, which is not a number.
production_weight = weights.get(PRODUCTION_VARIANT_NAME)
shadow_weight = shadow_weights.get(SHADOW_VARIANT_NAME)
traffic_rate = (
    min(100, round(100 * shadow_weight / production_weight))
    if isinstance(production_weight, (int, float)) and isinstance(shadow_weight, (int, float)) and production_weight
    else None
)
problems = []
if endpoint.endpoint_config_name != SHADOW_CONFIG_NAME:
    problems.append(f"the endpoint serves {endpoint.endpoint_config_name}, not {SHADOW_CONFIG_NAME}")
if SHADOW_VARIANT_NAME not in shadow_weights:
    problems.append(f"no shadow variant named {SHADOW_VARIANT_NAME}")
if traffic_rate is None:
    problems.append("the shadow traffic rate could not be read from the variant weights")
elif traffic_rate != SHADOW_PERCENT:
    problems.append(f"the shadow traffic rate is {traffic_rate}%, not {SHADOW_PERCENT}%")
if not tracing_on:
    problems.append("trace capture is off")
# A warning, not an error: the shadow variant exists and bills, and the entry below records what was read.
for problem in problems:
    print(f"WARNING: {problem}.")
print(
    f"Shadow traffic rate: {traffic_rate}% (production weight {production_weight}, "
    f"shadow weight {shadow_weight})"
)
print("Trace capture:", f"on, {trace_sampling_percentage}% sampling" if tracing_on else "off")
check_entry_id = write_entry(
    PROJECT_DIR, kind="analysis", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="checked",
    start_entry_id=START_ENTRY_ID,
    shadow_traffic_rate=traffic_rate,
    trace_capture=tracing_on,
    trace_sampling_percentage=trace_sampling_percentage,
    warnings=problems,
)
print(f"Run-log entry: {check_entry_id}")
