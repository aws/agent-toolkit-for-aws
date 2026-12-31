# Cell 0 [markdown]: Turn On Model-Quality Monitoring for a SageMaker Endpoint

# Cell 1: Setup

# boto3 and the SageMaker SDK (sagemaker v3, for the lineage classes) come from sdk-getting-started; do not
# install or upgrade them here.

# Cell 2: Configuration and validation

import json
import os
import re
import time
import uuid
from pathlib import Path

# The values the user confirmed. A leftover placeholder stops this cell before any AWS call; Cell 3 checks the
# criteria ARN's coordinates locally; every other rule (name, schedule, sampling ranges) is the service's,
# reported as a ValidationException.
REGION = "[REGION]"
CONFIG_NAME = "[CONFIG_NAME]"
ENDPOINT_NAME = "[ENDPOINT_NAME]"
# One variant of the endpoint, such as a shadow test's production or shadow variant, or the unquoted None for all of them
VARIANT_NAME = [VARIANT_NAME]
EVAL_CRITERIA_ARN = "[EVAL_CRITERIA_ARN]"
SAMPLING_PERCENTAGE = [SAMPLING_PERCENTAGE]
MAX_RECORDS = [MAX_RECORDS]
SCHEDULE_EXPRESSION = "[SCHEDULE_EXPRESSION]"
ROLE_ARN = "[ROLE_ARN]"
PROJECT_DIR = "[PROJECT_DIR]"
# Run log: the read-back is recorded through the run-log writer (directory-management)
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
# The active project, both values from conversation context, or both the unquoted None when there is none
PROJECT_ID = [PROJECT_ID]
PROJECT_ARN = [PROJECT_ARN]
TAGS = [
    {"Key": "created-by", "Value": "sagemaker-agent-skill"},
]
if PROJECT_ID is not None:
    # The project tag rides on Create (../../projects/references/resource-association.md); Cell 5 links the endpoint.
    TAGS.append({"Key": "sagemaker:project-id", "Value": PROJECT_ID})

# Minted once per generated file: re-running only the create cell repeats the same request and returns
# the original result instead of creating a second configuration.
CLIENT_TOKEN = str(uuid.uuid4())

os.environ["AWS_DEFAULT_REGION"] = REGION


def validate_config():
    """Catch a quoted placeholder the agent left unfilled; the service validates the rest."""
    for label, value in (
        ("REGION", REGION),
        ("CONFIG_NAME", CONFIG_NAME),
        ("ENDPOINT_NAME", ENDPOINT_NAME),
        ("EVAL_CRITERIA_ARN", EVAL_CRITERIA_ARN),
        ("SCHEDULE_EXPRESSION", SCHEDULE_EXPRESSION),
        ("ROLE_ARN", ROLE_ARN),
        ("PROJECT_DIR", PROJECT_DIR),
        ("RUN_LOG_WRITER_DIR", RUN_LOG_WRITER_DIR),
        ("RUN_LOG_STEP", RUN_LOG_STEP),
    ):
        if not isinstance(value, str) or not value.strip() or value.startswith("["):
            raise ValueError(f"{label} is not filled in (got {value!r}).")
    for label, value in ("PROJECT_ID", PROJECT_ID), ("PROJECT_ARN", PROJECT_ARN):
        if value is not None and (not isinstance(value, str) or not value.strip() or value.startswith("[") or value.lower() == "none"):
            raise ValueError(f"{label} is not filled in (got {value!r}); it is the unquoted None only when no project is active.")
    if VARIANT_NAME is not None and (not isinstance(VARIANT_NAME, str) or not VARIANT_NAME.strip() or VARIANT_NAME.startswith("[") or VARIANT_NAME.lower() == "none"):
        raise ValueError(f"VARIANT_NAME is not filled in (got {VARIANT_NAME!r}); it is the unquoted None to score every variant.")
    if (PROJECT_ID is None) != (PROJECT_ARN is None):
        raise ValueError("PROJECT_ID and PROJECT_ARN name the same project: fill in both, or set both to None.")


validate_config()
print(f"Configuration {CONFIG_NAME!r} for endpoint {ENDPOINT_NAME!r} in {REGION} validated.")

# Cell 3: Pre-checks (read-only)

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.helper.session_helper import Session
from sagemaker.core.lineage.association import Association
from sagemaker.core.lineage.context import Context

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

MONITORING_OPERATIONS = (
    "CreateModelMonitorConfig",
    "GetModelMonitorConfig",
    "ListModelMonitorConfigs",
)
# Best-effort signs of a criteria that needs reference answers.
GROUND_TRUTH_HINTS = re.compile(r"ground[_\s-]?truth|reference[_\s-]?(answer|output|response)|exact[_\s-]?match|expected[_\s-]?(answer|output)", re.IGNORECASE)

# The monitoring operations and the pre-check reads go through boto3; the lineage reads and the link use the SDK's
# lineage classes.
try:
    import criteria_validation
    import run_log
    from run_log import write_entry
except ImportError as error:  # a module missing, or present without the expected name
    if error.name not in ("criteria_validation", "run_log"):
        raise
    raise RuntimeError(
        "The approved artifact bundle is not importable. Copy every support module this artifact imports "
        "beside it; start the notebook kernel in that directory and restart after copying."
    ) from None
if Path(run_log.__file__).resolve() != (Path(RUN_LOG_WRITER_DIR) / "run_log.py").resolve():
    raise RuntimeError("The writer is not the approved artifact copy; restart from the artifact directory.")
if Path(criteria_validation.__file__).resolve() != (Path(RUN_LOG_WRITER_DIR) / "criteria_validation.py").resolve():
    raise RuntimeError("The criteria helper is not the approved artifact copy; restart from the artifact directory.")

sagemaker = boto3.client("sagemaker", region_name=REGION)
lineage_session = Session(boto_session=boto3.Session(region_name=REGION), sagemaker_client=sagemaker)


def check_service_model(client):
    """The monitoring operations, DescribeEndpoint's TracingConfig and its InitialSamplingPercentage need a boto3 release that includes them."""
    model = client.meta.service_model
    missing = [op for op in MONITORING_OPERATIONS if op not in model.operation_names]
    if missing:
        raise RuntimeError(
            f"The installed boto3 lacks the monitoring operations: {', '.join(missing)}; nothing was created. "
            "Upgrade boto3 and botocore in this environment, then run this again in a new Python process (in a notebook, restart the kernel)."
        )
    endpoint_members = model.operation_model("DescribeEndpoint").output_shape.members
    if "TracingConfig" not in endpoint_members:
        raise RuntimeError(
            "The installed boto3 is too old: its DescribeEndpoint has no TracingConfig; nothing was created. "
            "Upgrade boto3 and botocore in this environment, then run this again in a new Python process (in a notebook, restart the kernel)."
        )
    if "InitialSamplingPercentage" not in endpoint_members["TracingConfig"].members:
        raise RuntimeError(
            "The installed boto3 is too old: its TracingConfig has no InitialSamplingPercentage; nothing was created. "
            "Upgrade boto3 and botocore in this environment, then run this again in a new Python process (in a notebook, restart the kernel)."
        )


def describe_endpoint(client):
    """Return (status, description) of the endpoint monitoring is turned on for."""
    endpoint = client.describe_endpoint(EndpointName=ENDPOINT_NAME)
    return endpoint.get("EndpointStatus"), endpoint


def variant_names(endpoint):
    """The endpoint's variant names as DescribeEndpoint returns them: (production variants, shadow variants)."""
    production = [v.get("VariantName") for v in endpoint.get("ProductionVariants") or []]
    shadow = [v.get("VariantName") for v in endpoint.get("ShadowProductionVariants") or []]
    return production, shadow


def check_variant(endpoint):
    """Stop on a VARIANT_NAME the endpoint does not serve (the service does not check it, and a typo scores nothing);
    return a warning when no variant is named on an endpoint that serves more than one."""
    production, shadow = variant_names(endpoint)
    if VARIANT_NAME is not None:
        if VARIANT_NAME not in production + shadow:
            raise RuntimeError(
                f"Endpoint {ENDPOINT_NAME!r} has no variant named {VARIANT_NAME!r}; its variants are "
                f"{', '.join(production + shadow) or 'none'}. A configuration for it would score nothing."
            )
        return []
    if len(production) + len(shadow) > 1:
        return [f"the endpoint serves {len(production) + len(shadow)} variants ({', '.join(production + shadow)}) and no VARIANT_NAME is set, so this configuration is not limited to one of them."]
    return []


def error_text(error):
    if isinstance(error, ClientError):
        details = error.response.get("Error", {})
        return f"{details.get('Code', '')}: {details.get('Message', '')}"
    return str(error)


def newest_context(session, source_uri, context_type):
    """The ARN of the newest lineage context of `context_type` whose source is `source_uri`, or None (a name can be reused).

    ListContexts takes the source URI alone, so the type is filtered here (../../projects/references/resource-association.md).
    """
    contexts = [c for c in Context.list(source_uri=source_uri, sagemaker_session=session) if c.context_type == context_type]
    return max(contexts, key=lambda c: c.creation_time).context_arn if contexts else None


def find_project_link(session, endpoint):
    """Read whether the endpoint is in the active project; Cell 5 makes the link when it is not.

    Both lineage entities are found by source URI, as ../../projects/references/resource-association.md § Manual Association
    does for the endpoint; the newest context of the right type is used.
    """
    name = endpoint.get("EndpointName", ENDPOINT_NAME)
    if PROJECT_ID is None:
        return {"state": "no project"}
    try:
        project_context = newest_context(session, PROJECT_ARN, "Project")
        if project_context is None:
            return {"state": "no project entity", "warning": f"project {PROJECT_ID} has no lineage context of type Project with the source URI {PROJECT_ARN}, so endpoint {name!r} cannot be linked to it."}
        endpoint_context = newest_context(session, endpoint["EndpointArn"], "Endpoint")
        if endpoint_context is None:
            return {"state": "no endpoint entity", "warning": f"endpoint {name!r} has no lineage context of type Endpoint, so this workflow cannot link it to project {PROJECT_ID}."}
        linked = any(a.destination_arn == project_context for a in Association.list(source_arn=endpoint_context, sagemaker_session=session))
    except (ClientError, BotoCoreError) as error:
        return {"state": "unchecked", "warning": f"whether endpoint {name!r} is in project {PROJECT_ID} could not be checked ({error_text(error)})."}
    return {"state": "linked" if linked else "not linked", "endpoint": name, "endpoint_context": endpoint_context, "project_context": project_context}


def split_hub_content_arn(arn, *, account_id, partition):
    """arn:...:hub-content/<hub>/<type>/<name>/<version> -> (hub, type, name, version)."""
    return criteria_validation.hub_coordinates(
        arn, region=REGION, account_id=account_id, partition=partition,
    )


def check_criteria(client):
    """Return the criteria as the helper reads it and its warnings, or raise when it is not found, cannot be used, or
    is not a monitoring criteria."""
    endpoint_parts = target_endpoint["EndpointArn"].split(":", 5)
    hub, content_type, name, version = split_hub_content_arn(
        EVAL_CRITERIA_ARN, account_id=endpoint_parts[4], partition=endpoint_parts[1],
    )
    try:
        content = client.describe_hub_content(
            HubName=hub, HubContentType=content_type, HubContentName=name, HubContentVersion=version
        )
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "")
        if code in ("ResourceNotFound", "ResourceNotFoundException"):
            raise RuntimeError(f"The criteria {EVAL_CRITERIA_ARN} was not found in this region; monitoring was not created.") from None
        raise RuntimeError(f"Criteria read failed ({code}); monitoring was not created. Verify the target and access.") from None
    status = content.get("HubContentStatus")
    if status != "Available":
        raise RuntimeError(
            f"The criteria {EVAL_CRITERIA_ARN} is {status!r}, not Available; monitoring was not created."
        )
    if content.get("HubContentArn") != EVAL_CRITERIA_ARN or content.get("HubContentVersion") != version:
        raise RuntimeError("The Hub read returned different criteria coordinates; monitoring was not created.")
    try:
        criteria = criteria_validation.monitoring_criteria(content)
    except criteria_validation.CriteriaDocumentError as error:
        raise RuntimeError(f"The criteria {EVAL_CRITERIA_ARN} cannot be used: {error}.") from None
    except ValueError as error:
        raise ValueError(f"The criteria {EVAL_CRITERIA_ARN} is not a monitoring criteria; monitoring was not created. {error}") from None
    warnings = []
    evidence = " ".join(map(str, criteria["scorers"] + [condition.get("Value", "") for condition in criteria["conditions"]]))
    if GROUND_TRUTH_HINTS.search(evidence):
        warnings.append("the criteria may need reference answers, which captured traffic does not carry.")
    return criteria, warnings


check_service_model(sagemaker)
target_status, target_endpoint = describe_endpoint(sagemaker)
if target_status != "InService":
    raise RuntimeError(f"Endpoint {ENDPOINT_NAME!r} is {target_status!r}, not InService.")
# The service's Create rejects an endpoint whose TracingConfig is absent or off ("Endpoint [<name>] does not have tracing
# enabled; ..."). check_service_model found TracingConfig in the model, so an absent one means none is set.
tracing = target_endpoint.get("TracingConfig")
if not (tracing or {}).get("EnableTracing"):
    state = "absent" if tracing is None else "off"
    raise RuntimeError(
        f"Endpoint {ENDPOINT_NAME!r} does not have tracing enabled (its TracingConfig is {state}), "
        "so the service rejects monitoring on it."
    )
sampling_percentage = tracing.get("InitialSamplingPercentage")
tracing_note = f"on, sampling {sampling_percentage}% of requests" if sampling_percentage is not None else "on, with no sampling percentage returned"
precheck_warnings = []
if sampling_percentage == 0:
    precheck_warnings.append("trace capture samples 0% of requests, so scheduled runs find nothing to score.")
precheck_warnings += check_variant(target_endpoint)
criteria, criteria_warnings = check_criteria(sagemaker)
precheck_warnings += criteria_warnings
project_link = find_project_link(lineage_session, target_endpoint)

print(f"Endpoint {ENDPOINT_NAME!r} is InService.")
if VARIANT_NAME is not None:
    print(f"Variant: only the traces of variant {VARIANT_NAME!r} are scored.")
print(f"Trace capture: {tracing_note}.")
condition_count = len(criteria["conditions"])
print(f"Criteria: {EVAL_CRITERIA_ARN} has {condition_count} per-sample condition{'s' if condition_count > 1 else ''}.")
for warning in precheck_warnings:
    print(f"Warning: {warning}")
if project_link["state"] == "linked":
    print(f"Project: endpoint {project_link['endpoint']!r} is already in project {PROJECT_ID}.")
elif project_link["state"] == "not linked":
    print(f"Project: endpoint {project_link['endpoint']!r} is not in project {PROJECT_ID} yet; Cell 5 links it once the configuration is created.")
elif "warning" in project_link:
    print(f"Warning: {project_link['warning']} Monitoring itself is unaffected.")

# Cell 4: Create the monitoring configuration

def build_request():
    sampling = {"SamplingPercentage": SAMPLING_PERCENTAGE}
    if MAX_RECORDS is not None:
        sampling["MaxRecords"] = MAX_RECORDS
    source = {"EndpointName": ENDPOINT_NAME}
    if VARIANT_NAME is not None:
        source["VariantName"] = VARIANT_NAME
    return {
        "ModelMonitorConfigName": CONFIG_NAME,
        "MonitoringSource": {"SageMakerEndpoint": source},
        "EvaluationConfig": {"EvalCriteria": {"EvalCriteriaArn": EVAL_CRITERIA_ARN, "Sampling": sampling}},
        "ScheduleConfig": {"ScheduleExpression": SCHEDULE_EXPRESSION},
        "RoleArn": ROLE_ARN,
        "Tags": TAGS,
        "ClientToken": CLIENT_TOKEN,
    }


def create_config(client, request):
    """Call Create once; on a service error, report its code and message as returned."""
    try:
        return client.create_model_monitor_config(**request)["ModelMonitorConfigArn"]
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "")
        message = error.response.get("Error", {}).get("Message", "")
        raise RuntimeError(f"{code}: {message} Nothing was created.") from error


config_arn = None  # bound below only when Create returns, so Cell 5 links nothing after a failed Create
config_arn = create_config(sagemaker, build_request())
print(f"Create accepted: {config_arn}")

# Cell 5: Link the endpoint to the project

def link_endpoint_to_project(session, link):
    """Associate the endpoint's lineage entity with the project's, as Lineage does for an endpoint tagged at creation."""
    Association.create(source_arn=link["endpoint_context"], destination_arn=link["project_context"], association_type="AssociatedWith", sagemaker_session=session)


if config_arn and project_link["state"] == "not linked":
    # Read again first: a link made since Cell 3 is reported, not repeated.
    project_link = find_project_link(lineage_session, target_endpoint)
    if project_link["state"] == "linked":
        print(f"Project: endpoint {project_link['endpoint']!r} is already in project {PROJECT_ID}.")
    elif project_link["state"] != "not linked":
        print(f"Warning: {project_link['warning']} Monitoring itself is unaffected.")
    else:
        try:
            link_endpoint_to_project(lineage_session, project_link)
        except (ClientError, BotoCoreError) as error:
            print(f"Warning: endpoint {project_link['endpoint']!r} was not linked to project {PROJECT_ID} ({error_text(error)}). Monitoring itself is unaffected.")
        else:
            print(f"Linked endpoint {project_link['endpoint']!r} to project {PROJECT_ID}.")
            print(
                f"To undo: aws sagemaker delete-association --source-arn {project_link['endpoint_context']} "
                f"--destination-arn {project_link['project_context']} --region {REGION}"
            )

# Cell 6: Wait for a final state and read the configuration back

TERMINAL_STATES = {"Active", "Failed"}
POLL_SECONDS = 15
TIMEOUT_SECONDS = 600


def wait_for_final_state(client, name, poll_seconds=POLL_SECONDS, timeout_seconds=TIMEOUT_SECONDS):
    """Poll Get until Active or Failed; return the last Get response either way."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        config = client.get_model_monitor_config(ModelMonitorConfigNameOrArn=name)
        print(f"Status: {config['Status']}")
        if config["Status"] in TERMINAL_STATES or time.monotonic() >= deadline:
            return config
        time.sleep(poll_seconds)


def report(config):
    """Print the configuration as the API returned it."""
    print(f"Name:     {config.get('ModelMonitorConfigName')}")
    print(f"ARN:      {config.get('ModelMonitorConfigArn')}")
    print(f"Status:   {config.get('Status')}")
    if config.get("StatusReason"):
        print(f"Reason:   {config['StatusReason']}")
    print(f"Target:   {json.dumps(config.get('MonitoringSource'))}")
    print(f"Criteria: {json.dumps(config.get('EvaluationConfig'))}")
    print(f"Schedule: {(config.get('ScheduleConfig') or {}).get('ScheduleExpression')}")
    print(f"Role:     {config.get('RoleArn')}")
    print(f"Version:  {config.get('Version')}")
    print(f"Created:  {config.get('CreatedAt')}")


final_config = wait_for_final_state(sagemaker, CONFIG_NAME)
report(final_config)

# Cell 7: Record the read-back, then report a failure


entry_id = write_entry(
    PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
    status=final_config["Status"].lower(), arn=final_config.get("ModelMonitorConfigArn"),
    config_name=CONFIG_NAME, config=final_config,
)
print(f"Recorded the configuration as returned in run-log entry {entry_id}")
if final_config["Status"] == "Failed":
    raise RuntimeError(f"{CONFIG_NAME!r} is Failed. StatusReason: {final_config.get('StatusReason')}")
if final_config["Status"] == "Creating":
    print(f"Still Creating after {TIMEOUT_SECONDS} seconds.")
