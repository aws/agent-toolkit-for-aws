# Cell 0 [markdown]: Compose a pipeline: capture, wrap, upsert

# Prepare the training data with the user's own container, then fine-tune on it.
# Tokens: ../references/placeholders.md

# Cell 1: Setup

# The SDK comes from sdk-getting-started (../overview.md § Prerequisites).

# Cell 2: Configuration

import os

REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

# Set before the sagemaker imports, which raise NoRegionError without a region.
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.workflow.pipeline_context import PipelineSession
from sagemaker.mlops.workflow.pipeline import Pipeline
from sagemaker.mlops.workflow.steps import ProcessingStep, TrainingStep

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

PIPELINE_NAME = "[PIPELINE_NAME]"
ROLE_ARN = "[ROLE_ARN]"
BASE_MODEL = "[BASE_MODEL]"
MODEL_PACKAGE_GROUP = "[MODEL_PACKAGE_GROUP]"

INSTANCE_TYPE = "[INSTANCE_TYPE]"
PREPARE_IMAGE_URI = "[PREPARE_IMAGE_URI]"
RAW_DATA_S3_URI = "[RAW_DATA_S3_URI]"
PREPARED_DATA_S3_URI = "[PREPARED_DATA_S3_URI]"
PROCESSING_INPUT_NAME = "[PROCESSING_INPUT_NAME]"
PROCESSING_OUTPUT_NAME = "[PROCESSING_OUTPUT_NAME]"
TRAINING_DATASET = "[TRAINING_DATASET]"  # a literal: this pipeline takes no parameters
FINETUNE_OUTPUT_S3_URI = "[FINETUNE_OUTPUT_S3_URI]"
MLFLOW_APP_ARN = "[MLFLOW_APP_ARN]"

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

# Cell 3: Capture: call the producers under a PipelineSession
import sys

sys.path.append(RUN_LOG_WRITER_DIR)
from run_log import record_job

pipeline_session = PipelineSession()

from sagemaker.core.processing import Processor  # [PRODUCER_1_IMPORT], catalog: sagemaker.core.processing
from sagemaker.train.sft_trainer import SFTTrainer  # [PRODUCER_2_IMPORT], catalog: sagemaker.train.sft_trainer

from sagemaker.core.shapes import (
    ProcessingInput,
    ProcessingOutput,
    ProcessingS3Input,
    ProcessingS3Output,
)

preparer = Processor(
    image_uri=PREPARE_IMAGE_URI,
    role=ROLE_ARN,
    instance_type=INSTANCE_TYPE,
    instance_count=1,
    sagemaker_session=pipeline_session,
)

# Captures instead of executing.
prepare_args = preparer.run(
    inputs=[
        ProcessingInput(
            input_name=PROCESSING_INPUT_NAME,
            s3_input=ProcessingS3Input(
                s3_uri=RAW_DATA_S3_URI,
                s3_data_type="S3Prefix",
                local_path="/opt/ml/processing/input",
            ),
        )
    ],
    outputs=[
        ProcessingOutput(
            output_name=PROCESSING_OUTPUT_NAME,
            s3_output=ProcessingS3Output(
                s3_uri=PREPARED_DATA_S3_URI,
                s3_upload_mode="EndOfJob",
                local_path="/opt/ml/processing/output",
            ),
        )
    ],
)

# Cell 4: Wrap: the step class validates the captured args

prepare_step = ProcessingStep(name="prepare", step_args=prepare_args)

# Serverless: no instance type, and the job files the version into MODEL_PACKAGE_GROUP.
trainer = SFTTrainer(
    model=BASE_MODEL,
    model_package_group=MODEL_PACKAGE_GROUP,
    s3_output_path=FINETUNE_OUTPUT_S3_URI,
    role=ROLE_ARN,
    sagemaker_session=pipeline_session,
    mlflow_resource_arn=MLFLOW_APP_ARN or None,  # "" means no app named: None lets the SDK choose
)

# training_dataset takes only a literal, so the edge is depends_on.
train_args = trainer.train(training_dataset=TRAINING_DATASET)

train_step = TrainingStep(name="train", step_args=train_args, depends_on=[prepare_step])

# Cell 5: The DAG the user approved

STEPS = [prepare_step, train_step]

print("Pipeline DAG (approved before this script was written):")
for step in STEPS:
    print(f"  {step.name} ({type(step).__name__})")
print("  edge: prepare -> train (depends_on; train reads the prefix prepare writes)")
print("  the fine-tune files a model package version into MODEL_PACKAGE_GROUP")

# Cell 6: Upsert and start

pipeline = Pipeline(
    name=PIPELINE_NAME,
    steps=STEPS,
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
# A later run is one line on the same name:
#   Pipeline(name=PIPELINE_NAME, sagemaker_session=pipeline_session).start()

# Cell 7: Associate the execution with the project in lineage (../references/lineage-association.md)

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

# Cell 8: Watch the execution to a terminal state

# wait() raises on a Failed or Stopped execution; the status read below decides
# what that means, and a non-success end raises with the failed steps.
from botocore.exceptions import WaiterError

try:
    execution.wait(delay=60, max_attempts=480)
except WaiterError:
    pass

status = execution.describe()["PipelineExecutionStatus"]
if status in ("Failed", "Stopped"):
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
                   status=status.lower(), arn=execution.arn, failed_steps=failed_steps or [])
    except Exception as error:  # noqa: BLE001 - reported below; the failure is still raised
        print(
            f"Could not record the {status.lower()} result of {execution.arn} in the run log: {type(error).__name__}: {error}. "
            "Record it by hand with run_log.py write --project-dir "
            f"{PROJECT_DIR} --kind job --step {RUN_LOG_STEP} --iteration {RUN_LOG_ITERATION} "
            f"--status {status.lower()} --arn {execution.arn}."
        )
    if failed_steps is None:
        raise RuntimeError(
            f"{PIPELINE_NAME} ended {status}, and its failed step could not be listed. List it with "
            f"aws sagemaker list-pipeline-execution-steps --pipeline-execution-arn {execution.arn}."
        )
    raise RuntimeError(
        f"{PIPELINE_NAME} ended {status} at {failed_steps or 'no failed step'}. "
        "Inspect that step's failure reason before re-running."
    )
if status == "Succeeded":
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
