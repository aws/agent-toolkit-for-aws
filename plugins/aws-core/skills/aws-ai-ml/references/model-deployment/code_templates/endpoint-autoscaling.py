# Cell 0 [markdown]: Autoscale a SageMaker Endpoint
# The SDK comes from sdk-getting-started; do not install or upgrade it here. Application Auto Scaling
# and CloudWatch have no SageMaker Python SDK resource, so Cells 2-4 call them through boto3, which
# comes with the SDK.

# Cell 1: Configuration and validation

import os

REGION = "[REGION]"
ENDPOINT_NAME = "[ENDPOINT_NAME]"
SCALE_KIND = "[SCALE_KIND]"  # "variant" (instance count) or "inference-component" (copy count)
VARIANT_NAME = None  # None for the endpoint's only production variant, else its name
INFERENCE_COMPONENT_NAME = None  # "inference-component" only: the component to scale
ACTION = "[ACTION]"  # "apply" (turn on or change) or "remove"
# What Step 1 of references/autoscaling.md found; Cell 2 stops when the endpoint no longer matches.
EXPECT_REGISTERED = [EXPECT_REGISTERED]
EXPECT_OTHER_POLICIES = [EXPECT_OTHER_POLICIES]  # names of scaling policies this workflow did not create
EXPECT_SCHEDULED_ACTIONS = [EXPECT_SCHEDULED_ACTIONS]  # names of scheduled actions on the target
DEREGISTER_TARGET = [DEREGISTER_TARGET]  # "remove" only; False deletes only this workflow's policies
MIN_CAPACITY = [MIN_CAPACITY]  # instances or copies: at least 1, or 0 with SCALE_TO_ZERO; None for "remove"
MAX_CAPACITY = [MAX_CAPACITY]  # the cost ceiling; None for "remove"
METRIC = "[METRIC]"  # "concurrent-requests" or "invocations"
TARGET_VALUE = [TARGET_VALUE]  # per instance or copy; None for "remove"
SCALE_TO_ZERO = False  # "inference-component" only: scale in to 0 copies, and out from 0 on the first request
SCALE_OUT_COOLDOWN = 300  # seconds, unless the user gave one
SCALE_IN_COOLDOWN = 300
SCALE_IN_ENABLED = True  # False keeps the policy from removing capacity (DisableScaleIn)
PROJECT_DIR = "[PROJECT_DIR]"  # Cell 5 records the change in this project's run log
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
OWNER_TAG = {"created-by": "sagemaker-agent-skill"}  # on the target and alarm this workflow creates

METRICS = {
    "variant": {
        "concurrent-requests": "SageMakerVariantConcurrentRequestsPerModelHighResolution",
        "invocations": "SageMakerVariantInvocationsPerInstance",
    },
    "inference-component": {
        "concurrent-requests": "SageMakerInferenceComponentConcurrentRequestsPerCopyHighResolution",
        "invocations": "SageMakerInferenceComponentInvocationsPerCopy",
    },
}
DIMENSIONS = {
    "variant": "sagemaker:variant:DesiredInstanceCount",
    "inference-component": "sagemaker:inference-component:DesiredCopyCount",
}
# Placeholder names never appear inside a subscript here, so a text fill cannot change code.
SCALABLE_DIMENSION = DIMENSIONS.get(SCALE_KIND)
METRIC_TYPE = METRICS.get(SCALE_KIND, {}).get(METRIC)
UNIT = "copies" if SCALE_KIND == "inference-component" else "instances"

os.environ["AWS_DEFAULT_REGION"] = REGION


def _int_at_least(name, value, minimum):
    # bool is a subclass of int; reject it explicitly.
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}, got {value!r}.")


def _names(name, value):
    if not isinstance(value, list) or not all(isinstance(n, str) for n in value):
        raise ValueError(f"{name} must be a list of names, got {value!r}.")


def validate_autoscaling_config():
    """Fail before any AWS call when a setting is missing, a placeholder or out of range."""
    # The run-log settings are used after Cell 3 writes, so a bad one must stop here.
    for name, value in (("REGION", REGION), ("ENDPOINT_NAME", ENDPOINT_NAME), ("PROJECT_DIR", PROJECT_DIR),
                        ("RUN_LOG_WRITER_DIR", RUN_LOG_WRITER_DIR), ("RUN_LOG_STEP", RUN_LOG_STEP)):
        if not isinstance(value, str) or not value.strip() or value.startswith("["):
            raise ValueError(f"Set {name} (got {value!r}).")
    _int_at_least("RUN_LOG_ITERATION", RUN_LOG_ITERATION, 0)
    if not os.path.isfile(os.path.join(RUN_LOG_WRITER_DIR, "run_log.py")):
        raise ValueError(f"RUN_LOG_WRITER_DIR has no run_log.py: {RUN_LOG_WRITER_DIR!r}.")
    if SCALABLE_DIMENSION is None:
        raise ValueError(f"SCALE_KIND must be one of {sorted(DIMENSIONS)}, got {SCALE_KIND!r}.")
    if VARIANT_NAME is not None and (not isinstance(VARIANT_NAME, str) or not VARIANT_NAME.strip()):
        raise ValueError(f"VARIANT_NAME must be None or a variant name, got {VARIANT_NAME!r}.")
    if SCALE_KIND == "inference-component":
        if not isinstance(INFERENCE_COMPONENT_NAME, str) or not INFERENCE_COMPONENT_NAME.strip():
            raise ValueError("Set INFERENCE_COMPONENT_NAME to the inference component to scale.")
    elif INFERENCE_COMPONENT_NAME is not None or SCALE_TO_ZERO:
        raise ValueError("INFERENCE_COMPONENT_NAME and SCALE_TO_ZERO apply to SCALE_KIND 'inference-component' only.")
    if ACTION not in ("apply", "remove"):
        raise ValueError(f"ACTION must be 'apply' or 'remove', got {ACTION!r}.")
    _names("EXPECT_OTHER_POLICIES", EXPECT_OTHER_POLICIES)
    _names("EXPECT_SCHEDULED_ACTIONS", EXPECT_SCHEDULED_ACTIONS)
    for name, value in (("EXPECT_REGISTERED", EXPECT_REGISTERED), ("DEREGISTER_TARGET", DEREGISTER_TARGET),
                        ("SCALE_TO_ZERO", SCALE_TO_ZERO), ("SCALE_IN_ENABLED", SCALE_IN_ENABLED)):
        if not isinstance(value, bool):
            raise ValueError(f"{name} must be True or False, got {value!r}.")
    if ACTION == "remove":
        if not EXPECT_REGISTERED:
            raise ValueError("ACTION 'remove' needs a registered target: set EXPECT_REGISTERED = True.")
        if DEREGISTER_TARGET and (EXPECT_OTHER_POLICIES or EXPECT_SCHEDULED_ACTIONS):
            # Deregistering deletes them too.
            raise ValueError("DEREGISTER_TARGET must be False while other policies or scheduled actions are on the target.")
        return
    if DEREGISTER_TARGET:
        raise ValueError("DEREGISTER_TARGET applies to ACTION 'remove' only.")
    # A real-time variant keeps at least 1 instance; only an inference component scales to 0.
    _int_at_least("MIN_CAPACITY", MIN_CAPACITY, 0 if SCALE_TO_ZERO else 1)
    if SCALE_TO_ZERO and MIN_CAPACITY != 0:
        raise ValueError("SCALE_TO_ZERO needs MIN_CAPACITY = 0.")
    _int_at_least("MAX_CAPACITY", MAX_CAPACITY, 1)
    if MIN_CAPACITY > MAX_CAPACITY:
        raise ValueError(f"MIN_CAPACITY ({MIN_CAPACITY}) must not exceed MAX_CAPACITY ({MAX_CAPACITY}).")
    if METRIC_TYPE is None:
        raise ValueError(f"METRIC must be 'concurrent-requests' or 'invocations', got {METRIC!r}.")
    if isinstance(TARGET_VALUE, bool) or not isinstance(TARGET_VALUE, (int, float)) or TARGET_VALUE <= 0:
        raise ValueError(f"TARGET_VALUE must be a number > 0, got {TARGET_VALUE!r}.")
    _int_at_least("SCALE_OUT_COOLDOWN", SCALE_OUT_COOLDOWN, 0)
    _int_at_least("SCALE_IN_COOLDOWN", SCALE_IN_COOLDOWN, 0)


validate_autoscaling_config()

# Cell 2: Read the endpoint and check that it can autoscale

import boto3
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.resources import Endpoint, EndpointConfig, InferenceComponent

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

endpoint = Endpoint.get(endpoint_name=ENDPOINT_NAME)
if endpoint.endpoint_status != "InService":
    raise RuntimeError(
        f"{ENDPOINT_NAME} is {endpoint.endpoint_status}, not InService. Run this cell again once it is "
        "InService; nothing was changed."
    )
endpoint_config = EndpointConfig.get(endpoint_config_name=endpoint.endpoint_config_name)
if endpoint.async_inference_config or endpoint_config.async_inference_config:
    raise RuntimeError(f"{ENDPOINT_NAME} is an asynchronous endpoint (references/autoscaling.md, Out of Scope).")

variants = {v.variant_name: v for v in endpoint.production_variants or []}
if VARIANT_NAME is None:
    if len(variants) != 1:
        raise RuntimeError(
            f"{ENDPOINT_NAME} has {len(variants)} production variants {sorted(variants)}: set VARIANT_NAME."
        )
    VARIANT_NAME = next(iter(variants))
if VARIANT_NAME not in variants:
    raise RuntimeError(f"{ENDPOINT_NAME} has no production variant {VARIANT_NAME!r}; it has {sorted(variants)}.")
variant = variants.get(VARIANT_NAME)
config_variant = next(v for v in endpoint_config.production_variants if v.variant_name == VARIANT_NAME)
if config_variant.serverless_config:
    raise RuntimeError(f"Variant {VARIANT_NAME} of {ENDPOINT_NAME} is serverless (references/autoscaling.md, Out of Scope).")
managed = variant.managed_instance_scaling or config_variant.managed_instance_scaling
managed_on = bool(managed) and managed.status == "ENABLED"
adapters = []

if SCALE_KIND == "variant":
    # A variant without a model_name serves inference components: scale those (SCALE_KIND below).
    if not config_variant.model_name or managed_on:
        raise RuntimeError(
            f"Variant {VARIANT_NAME} of {ENDPOINT_NAME} serves inference components or uses managed instance "
            "scaling: set SCALE_KIND = 'inference-component' (references/autoscaling.md § Inference components)."
        )
    RESOURCE_ID = f"endpoint/{ENDPOINT_NAME}/variant/{VARIANT_NAME}"
    NAME_BASE = f"{ENDPOINT_NAME}-{VARIANT_NAME}"
    current_count = variant.current_instance_count
else:
    if config_variant.model_name:
        raise RuntimeError(f"{ENDPOINT_NAME} hosts a model on its variant, not inference components: set SCALE_KIND = 'variant'.")
    # Without managed instance scaling the endpoint cannot add instances, so copies could only fill
    # the instances it has (references/autoscaling.md § Inference components). "remove" still runs.
    if not managed_on and ACTION == "apply":
        raise RuntimeError(
            f"Managed instance scaling is off on {ENDPOINT_NAME}, so it cannot add instances for new copies "
            "(references/autoscaling.md § Inference components). Nothing was changed."
        )
    component = InferenceComponent.get(inference_component_name=INFERENCE_COMPONENT_NAME)
    if component.endpoint_name != ENDPOINT_NAME:
        raise RuntimeError(f"{INFERENCE_COMPONENT_NAME} is on {component.endpoint_name}, not {ENDPOINT_NAME}.")
    # Scaling itself sets the component Updating; turning autoscaling off then must still work.
    if component.inference_component_status not in (("InService",) if ACTION == "apply" else ("InService", "Updating")):
        raise RuntimeError(f"{INFERENCE_COMPONENT_NAME} is {component.inference_component_status}, not InService; nothing was changed.")
    base = component.specification.base_inference_component_name if component.specification else None
    if base:
        # A LoRA adapter runs on its base component's copies, so the base is what scales.
        raise RuntimeError(f"{INFERENCE_COMPONENT_NAME} is an adapter on {base}: set INFERENCE_COMPONENT_NAME = {base!r}.")
    _sm = boto3.client("sagemaker", region_name=REGION)
    for _page in _sm.get_paginator("list_inference_components").paginate(EndpointNameEquals=ENDPOINT_NAME):
        for _summary in _page["InferenceComponents"]:
            _name = _summary["InferenceComponentName"]
            if _name != INFERENCE_COMPONENT_NAME:
                _spec = InferenceComponent.get(inference_component_name=_name).specification
                if _spec and _spec.base_inference_component_name == INFERENCE_COMPONENT_NAME:
                    adapters.append(_name)
    if adapters and ACTION == "apply" and METRIC == "invocations":
        # A request names its adapter; only concurrent requests are known to count on the base.
        raise RuntimeError(f"{INFERENCE_COMPONENT_NAME} has adapters {adapters}: use METRIC 'concurrent-requests'.")
    if SCALE_TO_ZERO and ACTION == "apply":
        if managed.min_instance_count != 0:
            raise RuntimeError(
                f"Managed instance scaling on {ENDPOINT_NAME} keeps at least {managed.min_instance_count} "
                "instance(s), so the endpoint cannot reach zero (references/autoscaling.md § Scale to zero)."
            )
        if adapters:
            # Requests name an adapter, so the scale-out alarm would watch the wrong component.
            raise RuntimeError(f"Scale to zero is not validated for a base component with adapters {adapters} "
                               "(references/autoscaling.md, Out of Scope).")
    RESOURCE_ID = f"inference-component/{INFERENCE_COMPONENT_NAME}"
    NAME_BASE = INFERENCE_COMPONENT_NAME
    current_count = component.runtime_config.current_copy_count if component.runtime_config else None

TARGET = dict(ServiceNamespace="sagemaker", ResourceId=RESOURCE_ID, ScalableDimension=SCALABLE_DIMENSION)
POLICY_NAME = f"{NAME_BASE}-target-tracking"
STEP_POLICY_NAME = f"{NAME_BASE}-scale-out-from-zero"  # SCALE_TO_ZERO only
ALARM_NAME = f"{NAME_BASE}-no-capacity-invocations"  # SCALE_TO_ZERO only; it drives STEP_POLICY_NAME
OUR_POLICIES = (POLICY_NAME, STEP_POLICY_NAME)
autoscaling = boto3.client("application-autoscaling", region_name=REGION)
cloudwatch = boto3.client("cloudwatch", region_name=REGION)


def read_scaling(client):
    """The scalable target (or None), its scaling policies, and the names of its scheduled actions."""
    targets = client.describe_scalable_targets(ServiceNamespace="sagemaker", ResourceIds=[RESOURCE_ID],
                                               ScalableDimension=SCALABLE_DIMENSION)["ScalableTargets"]
    policies = client.describe_scaling_policies(**TARGET)["ScalingPolicies"]
    actions = client.describe_scheduled_actions(**TARGET)["ScheduledActions"]
    return (targets[0] if targets else None), policies, sorted(a["ScheduledActionName"] for a in actions)


current_target, current_policies, scheduled_actions = read_scaling(autoscaling)
if bool(current_target) != EXPECT_REGISTERED:
    state = "registered" if current_target else "not registered"
    raise RuntimeError(
        f"{RESOURCE_ID} is {state} with Application Auto Scaling, which is not what the confirmed summary "
        "showed. Nothing was changed: read it again and confirm the new state."
    )
other_policies = sorted(p["PolicyName"] for p in current_policies if p["PolicyName"] not in OUR_POLICIES)
if other_policies != sorted(EXPECT_OTHER_POLICIES) or scheduled_actions != sorted(EXPECT_SCHEDULED_ACTIONS):
    raise RuntimeError(
        f"{RESOURCE_ID} has other policies {other_policies} and scheduled actions {scheduled_actions}, not the "
        f"{sorted(EXPECT_OTHER_POLICIES)} and {sorted(EXPECT_SCHEDULED_ACTIONS)} the confirmed summary showed. "
        "Nothing was changed: read it again and confirm the new state."
    )
# This workflow tags a target it registers; the tag, not the run log, says whose target it is.
ours_target = bool(current_target) and autoscaling.list_tags_for_resource(
    ResourceARN=current_target["ScalableTargetARN"]
).get("Tags", {}).get("created-by") == OWNER_TAG.get("created-by")
if ACTION == "remove" and DEREGISTER_TARGET and not ours_target:
    raise RuntimeError(f"{RESOURCE_ID} was not registered by this workflow (no created-by tag): set "
                       "DEREGISTER_TARGET = False to delete only this workflow's policies. Nothing was changed.")
print(f"{RESOURCE_ID}: {current_count} {UNIT} now")
if SCALE_KIND == "inference-component" and managed_on:
    print(f"Managed instance scaling: {managed.min_instance_count}-{managed.max_instance_count} instances")
    if adapters:
        print(f"Adapters on it (they follow its copies): {adapters}")
if current_target:
    print(f"Registered: {current_target['MinCapacity']}-{current_target['MaxCapacity']} {UNIT}"
          f"{' (by this workflow)' if ours_target else ''}")
if other_policies:
    print(f"Other scaling policies stay on the target: {other_policies}")
if scheduled_actions:
    print(f"Scheduled actions (they stay): {scheduled_actions}")
pools = variant.instance_pools or []
if ACTION == "apply" and pools:
    print("Instance pools:", ", ".join(f"{p.instance_type} x {p.current_instance_count}" for p in pools))

# Cell 3: Apply or remove autoscaling

import sys

from botocore.exceptions import ClientError

sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

def record(status, **fields):
    """One run-log entry for this change (Cleanup and a later change read it)."""
    return write_entry(PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status=status,
                       endpoint_name=ENDPOINT_NAME, endpoint_region=REGION, scale_kind=SCALE_KIND,
                       variant_name=VARIANT_NAME, inference_component_name=INFERENCE_COMPONENT_NAME,
                       scalable_target_resource_id=RESOURCE_ID,
                       scalable_target_registered_by_this_run=registered_now, **fields)


have = {p["PolicyName"] for p in current_policies}
registered_now = False
step_policy_arn = None


def _delete_alarm():
    # A step policy's alarm outlives the policy (DeleteScalingPolicy and deregistering leave it).
    # Only a component has one, and only an alarm on this component's metric is ours to delete.
    if SCALE_KIND != "inference-component":
        return
    for alarm in cloudwatch.describe_alarms(AlarmNames=[ALARM_NAME])["MetricAlarms"]:
        if alarm.get("MetricName") == "NoCapacityInvocationFailures" and {"Name": "InferenceComponentName",
                                                                          "Value": INFERENCE_COMPONENT_NAME} in alarm.get("Dimensions", []):
            cloudwatch.delete_alarms(AlarmNames=[ALARM_NAME])


if ACTION == "apply":
    # Registering updates an existing target's bounds and moves the capacity inside them.
    # With scale to zero, register a minimum of 1 until the alarm that scales out from 0 exists, so a
    # failed alarm write cannot leave a component that scales in to 0 and never back out.
    lower_last = SCALE_TO_ZERO and not (current_target and current_target["MinCapacity"] == 0)
    registered_min = 1 if lower_last else MIN_CAPACITY
    autoscaling.register_scalable_target(**TARGET, MinCapacity=registered_min, MaxCapacity=MAX_CAPACITY,
                                         **({} if current_target else {"Tags": OWNER_TAG}))
    registered_now = not current_target
    try:
        autoscaling.put_scaling_policy(
            **TARGET, PolicyName=POLICY_NAME, PolicyType="TargetTrackingScaling",
            TargetTrackingScalingPolicyConfiguration={
                "TargetValue": float(TARGET_VALUE),
                "PredefinedMetricSpecification": {"PredefinedMetricType": METRIC_TYPE},
                "ScaleOutCooldown": SCALE_OUT_COOLDOWN,
                "ScaleInCooldown": SCALE_IN_COOLDOWN,
                "DisableScaleIn": not SCALE_IN_ENABLED,
            },
        )
        if SCALE_TO_ZERO:
            # Target tracking cannot scale out from 0 copies (there is no metric to track), so a step
            # policy adds one copy when a request finds no capacity.
            step_policy_arn = autoscaling.put_scaling_policy(
                **TARGET, PolicyName=STEP_POLICY_NAME, PolicyType="StepScaling",
                StepScalingPolicyConfiguration={
                    "AdjustmentType": "ChangeInCapacity", "MetricAggregationType": "Maximum", "Cooldown": 60,
                    "StepAdjustments": [{"MetricIntervalLowerBound": 0, "ScalingAdjustment": 1}],
                },
            )["PolicyARN"]
            cloudwatch.put_metric_alarm(
                AlarmName=ALARM_NAME, AlarmActions=[step_policy_arn],
                AlarmDescription=f"Adds a copy of {INFERENCE_COMPONENT_NAME} when a request finds none.",
                Namespace="AWS/SageMaker", MetricName="NoCapacityInvocationFailures",
                Dimensions=[{"Name": "InferenceComponentName", "Value": INFERENCE_COMPONENT_NAME}],
                Statistic="Sum", Period=60, EvaluationPeriods=1, DatapointsToAlarm=1, Threshold=1,
                ComparisonOperator="GreaterThanOrEqualToThreshold", TreatMissingData="notBreaching",
                Tags=[{"Key": k, "Value": v} for k, v in OWNER_TAG.items()],
            )
            if lower_last:
                autoscaling.register_scalable_target(**TARGET, MinCapacity=0, MaxCapacity=MAX_CAPACITY)
                registered_min = 0
        elif STEP_POLICY_NAME in have:
            # A change from scale-to-zero back to a minimum of 1 or more.
            autoscaling.delete_scaling_policy(**TARGET, PolicyName=STEP_POLICY_NAME)
            _delete_alarm()
    except ClientError:
        # Registered without all of this workflow's policies: record that, then raise (Common Issues).
        print(f"WARNING: {RESOURCE_ID} is registered ({registered_min}-{MAX_CAPACITY} {UNIT}) but a policy "
              "or alarm write failed.")
        record("autoscaling-partial", min_capacity=registered_min, max_capacity=MAX_CAPACITY)
        raise
    print(f"Autoscaling on: {RESOURCE_ID}, {MIN_CAPACITY}-{MAX_CAPACITY} {UNIT}, {METRIC} target {TARGET_VALUE}"
          f"{', scale to zero' if SCALE_TO_ZERO else ''}")
elif DEREGISTER_TARGET:
    # This workflow registered the target and nothing else is on it: deregistering deletes its
    # policies. The capacity stays where scaling left it.
    autoscaling.deregister_scalable_target(**TARGET)
    _delete_alarm()
    print(f"Autoscaling off: {RESOURCE_ID} deregistered; it keeps its current {UNIT}")
else:
    # Delete only this workflow's policies (and the alarm); the target and the rest stay.
    mine = [name for name in OUR_POLICIES if name in have]
    if not mine:
        raise RuntimeError(f"{RESOURCE_ID} has none of {list(OUR_POLICIES)} to remove. Nothing was changed.")
    for name in mine:
        autoscaling.delete_scaling_policy(**TARGET, PolicyName=name)
    _delete_alarm()
    print(f"Autoscaling off: {mine} deleted; the target stays, with policies {other_policies or 'none'}")

# Cell 4: Read back the scaling configuration

import time

# RegisterScalableTarget and DeregisterScalableTarget are eventually consistent: retry the read briefly.
for _attempt in range(6):
    target, policies, _ = read_scaling(autoscaling)
    names = {p["PolicyName"] for p in policies}
    ours = next((p for p in policies if p["PolicyName"] == POLICY_NAME), None)
    if ACTION == "apply":
        settled = bool(target and ours) and (STEP_POLICY_NAME in names) == SCALE_TO_ZERO
    else:
        settled = not target if DEREGISTER_TARGET else not (names & set(OUR_POLICIES))
    if settled:
        break
    time.sleep(5)
else:
    # Cell 3's write was accepted; record it so Cleanup and a later change can find it, then stop.
    record("autoscaling-unverified", action=ACTION, min_capacity=MIN_CAPACITY, max_capacity=MAX_CAPACITY)
    raise RuntimeError(f"The {ACTION} of {RESOURCE_ID} was accepted, but 30 s of read-back does not show it yet.")
if ACTION == "apply":
    applied = ours["TargetTrackingScalingPolicyConfiguration"]
    print(f"Scalable target: {target['MinCapacity']}-{target['MaxCapacity']} {UNIT}")
    print(f"Policy: {ours['PolicyName']}, {applied['PredefinedMetricSpecification']['PredefinedMetricType']} "
          f"target {applied['TargetValue']}, scale-in {'off' if applied.get('DisableScaleIn') else 'on'}")
    print("Alarms:", ", ".join(a["AlarmName"] for a in ours.get("Alarms", [])) or "none yet")
    if SCALE_TO_ZERO:
        print(f"Scale-out from zero: {STEP_POLICY_NAME}, alarm {ALARM_NAME}")
elif DEREGISTER_TARGET:
    print(f"No scalable target for {RESOURCE_ID}.")
else:
    print(f"Target stays: {target['MinCapacity']}-{target['MaxCapacity']} {UNIT}, policies {sorted(names) or 'none'}")
if SCALE_KIND == "variant":
    _now = {v.variant_name: v for v in Endpoint.get(endpoint_name=ENDPOINT_NAME).production_variants or []}
    print(f"Instances now: {_now.get(VARIANT_NAME).current_instance_count if VARIANT_NAME in _now else 'unknown'}")
else:
    _rc = InferenceComponent.get(inference_component_name=INFERENCE_COMPONENT_NAME).runtime_config
    print(f"Copies now: {_rc.current_copy_count if _rc else 'unknown'}")

# Cell 5: Record the change

on = ACTION == "apply"
applied_fields = dict(
    min_capacity=MIN_CAPACITY, max_capacity=MAX_CAPACITY, scaling_policy_name=POLICY_NAME,
    scaling_policy_arn=ours["PolicyARN"] if on else None, scaling_metric=METRIC_TYPE,
    target_value=float(TARGET_VALUE) if on else None, scale_in_enabled=SCALE_IN_ENABLED, scale_to_zero=SCALE_TO_ZERO,
    scale_out_from_zero_alarm=ALARM_NAME if SCALE_TO_ZERO else None,
)
entry_id = record(
    "autoscaling-on" if on else "autoscaling-off",
    deregistered_target=None if on else DEREGISTER_TARGET,
    scale_out_from_zero_policy_arn=step_policy_arn,
    **{k: (v if on else None) for k, v in applied_fields.items()},
)
print(f"Run-log entry: {entry_id}")
