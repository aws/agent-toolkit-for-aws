# Cell 0 [markdown]: Gate a pipeline branch on an upstream property

# Read a value from an earlier step, compare it, and put a FailStep on the miss (else) branch.
# Tokens: ../references/placeholders.md
# JsonGet with property_file given by name raises unless the step it names is a ProcessingStep
# that declares it. If the value is already on an upstream step's properties, read it there (../references/wiring.md § Gated branch).

# Cell 1: Setup

# The SDK comes from sdk-getting-started (../overview.md § Prerequisites).

# Cell 2: Configuration

import os

REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

from sagemaker.core import Attribution, set_attribution
from sagemaker.core.workflow.conditions import ConditionGreaterThanOrEqualTo
from sagemaker.core.workflow.functions import JsonGet
from sagemaker.core.workflow.pipeline_context import PipelineSession
from sagemaker.core.workflow.properties import PropertyFile
from sagemaker.mlops.workflow.condition_step import ConditionStep
from sagemaker.mlops.workflow.fail_step import FailStep
from sagemaker.mlops.workflow.pipeline import Pipeline
from sagemaker.mlops.workflow.steps import ProcessingStep

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

PIPELINE_NAME = "[PIPELINE_NAME]"
ROLE_ARN = "[ROLE_ARN]"
INSTANCE_TYPE = "[INSTANCE_TYPE]"
EVALUATE_IMAGE_URI = "[EVALUATE_IMAGE_URI]"
INPUT_S3_URI = "[INPUT_S3_URI]"
OUTPUT_S3_URI = "[OUTPUT_S3_URI]"
PROCESSING_INPUT_NAME = "[PROCESSING_INPUT_NAME]"
PROCESSING_OUTPUT_NAME = "[PROCESSING_OUTPUT_NAME]"

# Four distinct identifiers (placeholders.md). PropertyFile.output_name reuses PROCESSING_OUTPUT_NAME.
METRIC_PROPERTY_FILE = "[METRIC_PROPERTY_FILE]"
METRIC_FILE_PATH = "[METRIC_FILE_PATH]"
METRIC_JSON_PATH = "[METRIC_JSON_PATH]"

# From its owning entity where one exists, else the user's stated value. Unquoted: a string
# compares wrongly against the Float JsonGet resolves.
METRIC_THRESHOLD = [METRIC_THRESHOLD]

# When the user names a project: ../overview.md workflow step 8.
PROJECT_ID = "[PROJECT_ID]"
PROJECT_ARN = "[PROJECT_ARN]"

PROJECT_TAGS = ([{"Key": "sagemaker:project-id", "Value": PROJECT_ID}] if PROJECT_ID and not PROJECT_ID.startswith("[") else []) + [{"Key": "created-by", "Value": "sagemaker-agent-skill"}]

# The run-log writer records the execution's launch and its result.
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
RUN_LOG_FIELDS = [RUN_LOG_FIELDS]  # extra fields for the launch entry; {} for none

# Cell 3: The upstream step whose property the gate reads
import sys

sys.path.append(RUN_LOG_WRITER_DIR)
from run_log import record_job

pipeline_session = PipelineSession()

# Processor is the USER'S OWN scoring container. When the user names the capability's
# evaluation, the scorer is GenAIEvaluator in a JobStep instead, with a reader ProcessingStep
# before the gate (../references/wiring.md § Gating on the capability's evaluation).
from sagemaker.core.processing import Processor  # [PRODUCER_IMPORT], catalog: sagemaker.core.processing

from sagemaker.core.shapes import (
    ProcessingInput,
    ProcessingOutput,
    ProcessingS3Input,
    ProcessingS3Output,
)

evaluator = Processor(
    image_uri=EVALUATE_IMAGE_URI,
    role=ROLE_ARN,
    instance_type=INSTANCE_TYPE,
    instance_count=1,
    sagemaker_session=pipeline_session,
)

measure_args = evaluator.run(
    inputs=[
        ProcessingInput(
            input_name=PROCESSING_INPUT_NAME,
            s3_input=ProcessingS3Input(
                s3_uri=INPUT_S3_URI,
                s3_data_type="S3Prefix",
                local_path="/opt/ml/processing/input",
            ),
        )
    ],
    outputs=[
        ProcessingOutput(
            output_name=PROCESSING_OUTPUT_NAME,
            s3_output=ProcessingS3Output(
                s3_uri=OUTPUT_S3_URI,
                s3_upload_mode="EndOfJob",
                local_path="/opt/ml/processing/output",
            ),
        )
    ],
)

# property_files defaults to [], so omitting this declaration breaks the DAG at author time.
metric_property_file = PropertyFile(
    name=METRIC_PROPERTY_FILE,
    output_name=PROCESSING_OUTPUT_NAME,
    path=METRIC_FILE_PATH,
)

measure_step = ProcessingStep(
    name="measure",
    step_args=measure_args,
    property_files=[metric_property_file],
)

# Cell 4: Read the property and gate on it

# Reference the file by NAME: the object form skips the declaration lookup.
metric = JsonGet(
    step_name=measure_step.name,
    property_file=METRIC_PROPERTY_FILE,
    json_path=METRIC_JSON_PATH,
)

gate_failed = FailStep(
    name="gate-failed",
    error_message=f"{METRIC_JSON_PATH} did not meet the required threshold {METRIC_THRESHOLD}.",
)

# Steps that run on a pass go in if_steps. Never a FailStep there. Nothing to run = if_steps=[].
gate = ConditionStep(
    name="gate",
    conditions=[ConditionGreaterThanOrEqualTo(left=metric, right=METRIC_THRESHOLD)],
    if_steps=[],
    else_steps=[gate_failed],
)

# Cell 5: The DAG the user approved, then upsert

PIPELINE_PARAMETERS = []  # every Parameter a step reads (placeholders.md)

STEPS = [measure_step, gate]

print("Pipeline DAG (approved before this script was written):")
for step in STEPS:
    print(f"  {step.name} ({type(step).__name__})")
print(f"  gate: {METRIC_JSON_PATH} >= {METRIC_THRESHOLD}")
print("  miss branch: gate-failed (FailStep)")

pipeline = Pipeline(
    name=PIPELINE_NAME,
    steps=STEPS,
    parameters=PIPELINE_PARAMETERS,
    sagemaker_session=pipeline_session,
)

pipeline.upsert(role_arn=ROLE_ARN, tags=PROJECT_TAGS)
execution = pipeline.start()
print(f"Started {PIPELINE_NAME}: {execution.arn}")
# The run is already live, so a run-log failure is reported and the later cells still run.
try:
    record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
               status="launched", arn=execution.arn, **RUN_LOG_FIELDS)
except Exception as error:  # noqa: BLE001 - reported below; the execution itself is unaffected
    print(
        f"Could not record the launch of {execution.arn} in the run log: {type(error).__name__}: {error}. "
        "The run itself is unaffected; record it by hand with run_log.py write --project-dir "
        f"{PROJECT_DIR} --kind job --step {RUN_LOG_STEP} --iteration {RUN_LOG_ITERATION} "
        f"--status launched --arn {execution.arn}."
    )

# Cell 6: Associate the execution with the project in lineage (../references/lineage-association.md)

# An unfilled "[...]" placeholder counts as not set.
PROJECT_LINKED = all(v and not v.startswith("[") for v in (PROJECT_ID, PROJECT_ARN))

if not PROJECT_LINKED:
    print("Skipping project association: project id or ARN not set.")
else:
    from sagemaker.core.helper.session_helper import Session
    from sagemaker.core.lineage.artifact import Artifact
    from sagemaker.core.lineage.association import Association
    from sagemaker.core.lineage.context import Context

    # The run is already live, so a lineage failure is reported and the watch cell still runs.
    try:
        lineage_session = Session()  # a plain Session: these writes must happen now

        execution_artifact = Artifact.create(
            source_uri=execution.arn,
            artifact_type="PipelineExecution",
            sagemaker_session=lineage_session,
        )

        contexts = list(Context.list(source_uri=PROJECT_ARN, sagemaker_session=lineage_session))
        if len(contexts) > 1:
            print(f"Warning: {len(contexts)} lineage Contexts match {PROJECT_ARN}; using {contexts[0].context_arn}.")

        if contexts:
            Association.create(
                source_arn=execution_artifact.artifact_arn,
                destination_arn=contexts[0].context_arn,
                association_type="ContributedTo",
                sagemaker_session=lineage_session,
            )
            print(f"Associated the execution with project {PROJECT_ID} in lineage.")
        else:
            print(
                f"No lineage Context found for {PROJECT_ARN}, so this execution is not linked to "
                f"{PROJECT_ID}. The run itself is unaffected; it will not appear in the project's "
                "resource list until it is associated."
            )
    except Exception as error:  # noqa: BLE001 - reported below; the execution itself is unaffected
        print(
            f"Could not associate {execution.arn} with project {PROJECT_ID} in lineage: "
            f"{type(error).__name__}: {error}. The run itself is unaffected; associate it by hand "
            "per lineage-association.md."
        )

# Cell 7: Watch the execution to a terminal state

# A gate miss surfaces as Failed, so wait() raises when the gate works (placeholders.md).
from botocore.exceptions import WaiterError


class GateMissed(RuntimeError):
    pass


try:
    execution.wait(delay=60, max_attempts=480)
except WaiterError:
    pass

status = execution.describe()["PipelineExecutionStatus"]
if status == "Failed":
    # The run is over, so a failed step listing is reported and the outcome still raises.
    try:
        failed_steps = [
            s.get("StepName", "an unnamed step") for s in execution.list_steps() if s.get("StepStatus") == "Failed"
        ]
    except Exception as error:  # noqa: BLE001 - reported below; the outcome is still reported
        failed_steps = None  # unknown, not empty
        print(
            f"Could not list the steps of {execution.arn}: {type(error).__name__}: {error}. "
            "Find the failed step by hand with aws sagemaker list-pipeline-execution-steps "
            f"--pipeline-execution-arn {execution.arn}."
        )
    # The failure is raised below, so a run-log failure is reported rather than hiding it.
    try:
        record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
                   status="failed", arn=execution.arn, failed_steps=failed_steps or [])
    except Exception as error:  # noqa: BLE001 - reported below; the failure is still raised
        print(
            f"Could not record the failed result of {execution.arn} in the run log: {type(error).__name__}: {error}. "
            "Record it by hand with run_log.py write --project-dir "
            f"{PROJECT_DIR} --kind job --step {RUN_LOG_STEP} --iteration {RUN_LOG_ITERATION} "
            f"--status failed --arn {execution.arn}."
        )
    if failed_steps is None:
        raise RuntimeError(
            f"{PIPELINE_NAME} failed, and its steps could not be listed, so it could not tell whether "
            "the gate or another step failed. List them with aws sagemaker list-pipeline-execution-steps "
            f"--pipeline-execution-arn {execution.arn}."
        )
    if "gate-failed" in failed_steps:
        raise GateMissed(
            f"{PIPELINE_NAME} stopped at the gate: the miss branch's FailStep fired, "
            "which is the gate working as intended. Its error message names the metric "
            "and threshold."
        )
    raise RuntimeError(
        f"{PIPELINE_NAME} failed at {failed_steps or 'an unknown step'}. An upstream "
        "step failed, not the gate. Inspect that step's failure reason before re-running."
    )
elif status == "Stopped":
    # The failure is raised below, so a run-log failure is reported rather than hiding it.
    try:
        record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
                   status="stopped", arn=execution.arn)
    except Exception as error:  # noqa: BLE001 - reported below; the failure is still raised
        print(
            f"Could not record the stopped result of {execution.arn} in the run log: {type(error).__name__}: {error}. "
            "Record it by hand with run_log.py write --project-dir "
            f"{PROJECT_DIR} --kind job --step {RUN_LOG_STEP} --iteration {RUN_LOG_ITERATION} "
            f"--status stopped --arn {execution.arn}."
        )
    raise RuntimeError(f"{PIPELINE_NAME} was stopped before it finished.")
elif status == "Succeeded":
    # The run succeeded, so a run-log failure is reported and the rest of this cell still runs.
    try:
        record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
                   status="completed", arn=execution.arn)
    except Exception as error:  # noqa: BLE001 - reported below; the run itself succeeded
        print(
            f"Could not record the completed result of {execution.arn} in the run log: {type(error).__name__}: {error}. "
            "Record it by hand with run_log.py write --project-dir "
            f"{PROJECT_DIR} --kind job --step {RUN_LOG_STEP} --iteration {RUN_LOG_ITERATION} "
            f"--status completed --arn {execution.arn}."
        )
    print(f"{PIPELINE_NAME} reached a terminal state: {status}")
else:
    # Still running: the step that later collects the result records it.
    print(f"{PIPELINE_NAME} did not reach a terminal state within the wait window: {status}")
