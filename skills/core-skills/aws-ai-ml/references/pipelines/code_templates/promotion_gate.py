# Cell 0 [markdown]: Gate a fine-tuned model's promotion, not its registration

# The walkthrough is ../references/wiring.md § Fine-tune, score and gate.
# Tokens: ../references/placeholders.md

# The trainer runs serverless (no compute=), so it requires a model_package_group and train()
# files a Pending model package version. The version exists before the gate runs, and the gate
# only decides whether to approve it. Without model_package_group the trainer raises at construction.
# Add no register step for the pass branch.

# The scoring step runs the user's OWN container, given by its image. If the user names the
# evaluation capability, or an evaluation job with no image, it is the Evaluate row
# (../references/step-catalog.md, Evaluate note).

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
from sagemaker.mlops.workflow.steps import ProcessingStep, TrainingStep

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

PIPELINE_NAME = "[PIPELINE_NAME]"
ROLE_ARN = "[ROLE_ARN]"
INSTANCE_TYPE = "[INSTANCE_TYPE]"
BASE_MODEL = "[BASE_MODEL]"
FINETUNE_OUTPUT_S3_URI = "[FINETUNE_OUTPUT_S3_URI]"
MLFLOW_APP_ARN = "[MLFLOW_APP_ARN]"

TRAINING_DATASET = "[TRAINING_DATASET]"

MODEL_PACKAGE_GROUP = "[MODEL_PACKAGE_GROUP]"  # required on this path

SCORE_IMAGE_URI = "[SCORE_IMAGE_URI]"
SCORE_OUTPUT_S3_URI = "[SCORE_OUTPUT_S3_URI]"
PROCESSING_INPUT_NAME = "[PROCESSING_INPUT_NAME]"
PROCESSING_OUTPUT_NAME = "[PROCESSING_OUTPUT_NAME]"

# Four distinct identifiers (placeholders.md). PropertyFile.output_name reuses PROCESSING_OUTPUT_NAME.
METRIC_PROPERTY_FILE = "[METRIC_PROPERTY_FILE]"
METRIC_FILE_PATH = "[METRIC_FILE_PATH]"
METRIC_JSON_PATH = "[METRIC_JSON_PATH]"

# Unquoted: a string compares wrongly against the Float JsonGet resolves.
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

# Cell 3: Fine-tune, the step that also creates the model package version
import sys

sys.path.append(RUN_LOG_WRITER_DIR)
from run_log import record_job

pipeline_session = PipelineSession()

from sagemaker.train.sft_trainer import SFTTrainer  # [FINETUNE_TRAINER_IMPORT], catalog: sagemaker.train.sft_trainer

trainer = SFTTrainer(
    model=BASE_MODEL,
    model_package_group=MODEL_PACKAGE_GROUP,
    s3_output_path=FINETUNE_OUTPUT_S3_URI,
    role=ROLE_ARN,
    sagemaker_session=pipeline_session,
    mlflow_resource_arn=MLFLOW_APP_ARN or None,  # "" means no app named: None lets the SDK choose
)

finetune_args = trainer.train(training_dataset=TRAINING_DATASET)

finetune_step = TrainingStep(name="finetune", step_args=finetune_args)

# Cell 4: Score the trained model with the user's own scoring job

from sagemaker.core.processing import Processor  # [SCORER_IMPORT], catalog: sagemaker.core.processing

from sagemaker.core.shapes import (
    ProcessingInput,
    ProcessingOutput,
    ProcessingS3Input,
    ProcessingS3Output,
)

scorer = Processor(
    image_uri=SCORE_IMAGE_URI,
    role=ROLE_ARN,
    instance_type=INSTANCE_TYPE,
    instance_count=1,
    sagemaker_session=pipeline_session,
)

# Reading the model artifacts makes the fine-tune -> score edge. No depends_on beside it.
score_args = scorer.run(
    inputs=[
        ProcessingInput(
            input_name=PROCESSING_INPUT_NAME,
            s3_input=ProcessingS3Input(
                s3_uri=finetune_step.properties.ModelArtifacts.S3ModelArtifacts,
                s3_data_type="S3Prefix",
                local_path="/opt/ml/processing/model",
            ),
        )
    ],
    outputs=[
        ProcessingOutput(
            output_name=PROCESSING_OUTPUT_NAME,
            s3_output=ProcessingS3Output(
                s3_uri=SCORE_OUTPUT_S3_URI,
                s3_upload_mode="EndOfJob",
                local_path="/opt/ml/processing/output",
            ),
        )
    ],
)

# The JsonGet resolves only because this step declares the file.
metric_property_file = PropertyFile(
    name=METRIC_PROPERTY_FILE,
    output_name=PROCESSING_OUTPUT_NAME,
    path=METRIC_FILE_PATH,
)

score_step = ProcessingStep(
    name="score",
    step_args=score_args,
    property_files=[metric_property_file],
)

# Cell 5: Gate on the score

# Reference the file by NAME: the object form skips the declaration lookup.
metric = JsonGet(
    step_name=score_step.name,
    property_file=METRIC_PROPERTY_FILE,
    json_path=METRIC_JSON_PATH,
)

below_bar = FailStep(
    name="below-bar",
    error_message=f"{METRIC_JSON_PATH} did not reach {METRIC_THRESHOLD}; version not promoted.",
)

# if_steps is empty on purpose: the version already exists, and promotion is the user's call
# in Cell 8. A FailStep there would fail every passing run.
gate = ConditionStep(
    name="gate",
    conditions=[ConditionGreaterThanOrEqualTo(left=metric, right=METRIC_THRESHOLD)],
    if_steps=[],
    else_steps=[below_bar],
)

# Cell 6: The DAG the user approved, then upsert

PIPELINE_PARAMETERS = []  # every Parameter a step reads (placeholders.md)

STEPS = [finetune_step, score_step, gate]

print("Pipeline DAG (approved before this script was written):")
for step in STEPS:
    print(f"  {step.name} ({type(step).__name__})")
print("  edge: finetune -> score (implied by the property reference on the model artifacts)")
print(f"  gate: {METRIC_JSON_PATH} >= {METRIC_THRESHOLD}")
print("  miss branch: below-bar (FailStep)")
print(
    f"  note: the fine-tune job files a Pending version into {MODEL_PACKAGE_GROUP} when it runs, "
    "before the gate. The gate decides whether that version gets approved."
)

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

# Cell 8: Watch the execution, then promote only if the gate passed

# A gate miss surfaces as Failed, so wait() raises when the gate works (placeholders.md).
from botocore.exceptions import WaiterError


class GateMissed(RuntimeError):
    pass


try:
    execution.wait(delay=60, max_attempts=480)
except WaiterError:
    pass

status = execution.describe()["PipelineExecutionStatus"]
# The run is over, so a failed step listing is reported and the rest of this cell still runs.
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

if status in ("Failed", "Stopped"):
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

if status == "Failed" and failed_steps is None:
    raise RuntimeError(
        f"{PIPELINE_NAME} failed, and its steps could not be listed, so it could not tell whether "
        "the gate or another step failed. List them with aws sagemaker list-pipeline-execution-steps "
        f"--pipeline-execution-arn {execution.arn}."
    )
elif status == "Failed" and "below-bar" in failed_steps:
    raise GateMissed(
        f"{METRIC_JSON_PATH} came in under {METRIC_THRESHOLD}. The version stays Pending in "
        f"{MODEL_PACKAGE_GROUP}; nothing to promote."
    )
elif status == "Failed":
    raise RuntimeError(
        f"{PIPELINE_NAME} failed at {failed_steps or 'an unknown step'}. A step failed, not the "
        "gate. Inspect that step's failure reason before re-running."
    )
elif status == "Stopped":
    raise RuntimeError(f"{PIPELINE_NAME} was stopped before it finished; nothing to promote.")
elif status != "Succeeded":
    # Still running: the step that later collects the result records it.
    print(f"{PIPELINE_NAME} did not reach a terminal state within the wait window: {status}")
else:
    # Moving a version to Approved is the user's decision (wiring.md § Gated branch).
    # The group is shared across runs, so this run's version comes from its own training job.
    from sagemaker.core.resources import ModelPackage, TrainingJob

    # The run succeeded, so a failed version lookup is reported with the way to find it by hand.
    try:
        finetune_run = next((s for s in execution.list_steps() if s.get("StepName") == finetune_step.name), None)
        if finetune_run is None:
            raise LookupError(f"the execution has no step named {finetune_step.name}")
        training_job_arn = finetune_run.get("Metadata", {}).get("TrainingJob", {}).get("Arn")
        if not training_job_arn:
            raise LookupError(f"step {finetune_step.name} has no training job ARN in its metadata")
        version_arn = TrainingJob.get(training_job_name=training_job_arn.split("/")[-1]).output_model_package_arn
        if not version_arn:
            raise LookupError(f"training job {training_job_arn} has no output model package")
        version = ModelPackage.get(model_package_name=version_arn)
        summary = (
            f"Gate passed. This run's version in {MODEL_PACKAGE_GROUP}: "
            f"v{version.model_package_version} ({version.model_approval_status}) {version_arn}"
        )
    except Exception as error:  # noqa: BLE001 - reported below; the run itself succeeded
        version_arn = None
        print(
            f"Gate passed, but this run's version in {MODEL_PACKAGE_GROUP} could not be looked up: "
            f"{type(error).__name__}: {error}. Find it by hand: aws sagemaker list-pipeline-execution-steps "
            f"--pipeline-execution-arn {execution.arn} gives the {finetune_step.name} step's training job, and "
            "aws sagemaker describe-training-job --training-job-name <that job> gives its OutputModelPackageArn; "
            f"the console lists the same version under Model registry > {MODEL_PACKAGE_GROUP}."
        )
    if version_arn:
        print(summary)
        print("Approve it with this call once you have reviewed it:")
        print(
            f'  ModelPackage.get(model_package_name="{version_arn}")'
            f'.update(model_approval_status="Approved", '
            f'approval_description="{METRIC_JSON_PATH} >= {METRIC_THRESHOLD}")'
        )
