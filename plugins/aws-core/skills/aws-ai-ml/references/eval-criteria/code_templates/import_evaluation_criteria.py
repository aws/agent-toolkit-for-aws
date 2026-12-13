# Cell 0 [markdown]: Persist EvaluationCriteria to SageMaker Hub

# Cell 1: Configuration

# Set AWS region before creating the SageMaker client
import os
from pathlib import Path
import json
REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

# Use the verified sdk-getting-started environment; do not install or upgrade packages here.

import boto3
from botocore.exceptions import ClientError
from sagemaker.core import Attribution, set_attribution

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

ACCOUNT_ID = "[ACCOUNT_ID]"  # 12-digit AWS account id

# "" selects the account's AI Registry hub; otherwise use the confirmed HubName.
# Every scorer Evaluator must be in this hub; Evaluator.create writes to the AI Registry hub.
# Registered-criteria changes supply this through the route's coordinate selection.
HUB_NAME_OVERRIDE = "[HUB_NAME_OVERRIDE]"  # "" (default) or a specific HubName

HUB_CONTENT_NAME = "[HUB_CONTENT_NAME]"  # <=63 chars, [a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}
HUB_CONTENT_VERSION = "[HUB_CONTENT_VERSION]"  # e.g. 1.0.0 (increment for updates)
# The JsonDoc envelope's schema version. Hub selects the EvaluationCriteria schema from the
# entity's SchemaVersion "0.1.0".
DOCUMENT_SCHEMA_VERSION = "2.0.0"

# Path to the local EvaluationCriteria entity authored by the skill
EVALUATION_CRITERIA_PATH = "[EVALUATION_CRITERIA_PATH]"  # absolute, e.g. /work/projects/claims/specs/evaluation_criteria_v1.0.0.json

# Agent: if a SageMaker Project is active in conversation context, set PROJECT_ID
# to the active ProjectId so the EvaluationCriteria is auto-associated via Lineage.
# For a registered change, use the registered route's output-scope table.
# See ../../projects/references/resource-association.md.
PROJECT_ID = None

# Run log: the submitted import's ARN is recorded through the shared writer
# (directory-management § Run Log documents these placeholders).
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"  # e.g. register-evaluation-criteria
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]



# Resolve the AI Registry hub name. The AIRegistry hub is not literally named
# "AIRegistry" — "AiRegistry-<region>-<account>" is only its display name; its real
# HubName is the base32hex SHA-256 of that display name. Let the PySDK compute it
# (AIRHub, same value the SageMaker Hub SDK uses) rather than reimplementing the hash.
from sagemaker.ai_registry.air_hub import AIRHub

if HUB_NAME_OVERRIDE:
    HUB_NAME = HUB_NAME_OVERRIDE
else:
    AIRHub._generate_hub_names(REGION, ACCOUNT_ID)
    HUB_NAME = AIRHub.hubName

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

# Cell 2: Build the HubContentDocument envelope

# The entity file is the EvaluationCriteria JSON (PascalCase, matches the Hub schema).
with open(EVALUATION_CRITERIA_PATH, encoding="utf-8") as f:
    entity = json.load(f)

# HubContentDocument wraps the entity: JsonContent is a *stringified* JSON per the
# Hub API contract, so json.dumps is applied twice (once here, once by the client).
# "AWS/EvaluationCriteria" is the SubType and belongs HERE, inside the document — the
# HubContentType arg on the import call (Cell 3) stays "JsonDoc".
hub_content_document = json.dumps(
    {"SubType": "AWS/EvaluationCriteria", "JsonContent": json.dumps(entity)}
)

# Cell 3: Import to Hub

# No PySDK wrapper exists for AWS/EvaluationCriteria, so we use the boto3
# sagemaker client directly. AWS API: import-hub-content (SageMaker service).
# TLS verification stays on (default) — the endpoint's certificate validates against
# the standard trust store. The client uses the default regional SageMaker endpoint.
sagemaker = boto3.client("sagemaker", region_name=REGION)

try:
    import_kwargs = dict(
        HubName=HUB_NAME,
        HubContentName=HUB_CONTENT_NAME,
        # HubContentType is the wire type and MUST be the literal "JsonDoc". Do NOT set it
        # to "EvaluationCriteria" / "AWS/EvaluationCriteria" — that value is the *SubType*
        # and lives inside HubContentDocument (Cell 2), not here.
        HubContentType="JsonDoc",
        HubContentVersion=HUB_CONTENT_VERSION,
        DocumentSchemaVersion=DOCUMENT_SCHEMA_VERSION,
        HubContentDocument=hub_content_document,
    )

    if PROJECT_ID is not None:
        # Lineage reads a hub content's project from its versionless name, so the tag
        # attributes the criteria and not HUB_CONTENT_VERSION alone.
        import_kwargs["Tags"] = [{"Key": "sagemaker:project-id", "Value": PROJECT_ID}]

    response = sagemaker.import_hub_content(**import_kwargs)
    print("EvaluationCriteria import accepted; availability is pending Step 6c verification.")
    print(f"HubContentArn: {response['HubContentArn']}")
    # Echo the address so Step 6c can verify against the same hub this wrote to.
    print(f"HubName: {HUB_NAME}")
    print(f"EndpointUrl: {sagemaker.meta.endpoint_url}")
    # The API accepted the import; Step 6c records registration after Available.
    write_entry(PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
                status="submitted", arn=response["HubContentArn"],
                document=EVALUATION_CRITERIA_PATH)
except ClientError as e:
    # Surface the failure with its likely cause. Fix and re-run if possible; otherwise the
    # criteria file remains the deliverable (see the skill's Step 6 for how to decide).
    print(f"❌ ImportHubContent failed: {e}")
    print(
        "Check, then re-run:\n"
        "  - account and region match the verified SDK environment (troubleshooting.md);\n"
        "  - credentials are current for that account;\n"
        "  - each scorer Evaluator is a real AWS/Evaluator hub-content ARN that declares OutputMetrics;\n"
        "  - each scorer Evaluator is in HubName, the hub this import writes to;\n"
        "  - every name the conditions and aggregations reference is a scorer metric, a per-sample condition, an\n"
        "    aggregation, or, as <Name>.<metric>, a metric a custom aggregation's OutputMetrics declares."
    )
    raise
