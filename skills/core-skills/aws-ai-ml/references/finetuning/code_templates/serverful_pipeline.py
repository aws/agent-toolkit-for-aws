# Cell 0 [markdown]: Serverful fine-tune, register and evaluate as one pipeline

# Train on serverful compute, register the output with its base model, link it into the
# project's lineage, then evaluate the registered version when an evaluation was asked for.
# Placeholders: ../references/serverful-pipeline.md § Placeholders
# NOTEBOOK_EXEMPT: a pipeline script; status and close-out run through scripts/finish_serverful_run.py.

# Cell 1: Configuration

import json
import os
import sys
import time

REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

from sagemaker.core import Attribution, set_attribution
from sagemaker.core.shapes.shapes import BaseModel
from sagemaker.core.workflow.functions import Join
from sagemaker.core.workflow.pipeline_context import PipelineSession
from sagemaker.mlops.workflow.lineage_step import LineageAssociation, LineageEntityReference, LineageStep
from sagemaker.mlops.workflow.model_step import ModelStep
from sagemaker.mlops.workflow.pipeline import Pipeline
from sagemaker.mlops.workflow.steps import JobStep, TrainingStep
from sagemaker.serve.model_builder import ModelBuilder
from sagemaker.train.common import TrainingType
from sagemaker.train.[TRAINER_MODULE] import [TRAINER_CLASS]

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

PIPELINE_NAME = "[PIPELINE_NAME]"
ROLE_ARN = "[ROLE_ARN]"
BASE_MODEL_ID = "[BASE_MODEL_ID]"  # the Hub model name
HUB_CONTENT_VERSION = "[HUB_CONTENT_VERSION]"
TECHNIQUE = "[TECHNIQUE]"  # SFT, DPO, RLVR or RLAIF
PEFT = "[PEFT]"  # LORA or FULLRANK, the values the onboarding register script writes
TRAINING_TYPE = TrainingType.[TRAINING_TYPE]
MODEL_PACKAGE_GROUP = "[MODEL_PACKAGE_GROUP]"
TRAIN_S3_URI = "[TRAIN_S3_URI]"
VALIDATION_S3_URI = [VALIDATION_S3_URI]  # a quoted S3 URI, or None (unquoted) when there is none
# Where the job writes the trained weights, uncompressed. Default: s3://<project bucket>/<project>/training-output/.
# Without it the SDK cannot turn compression off, the job writes model.tar.gz, and register fails.
OUTPUT_S3_URI = "[OUTPUT_S3_URI]"
# The prepared config compute selection produced (path: serverful), pasted as given: a dict, or its
# JSON text. The serverful helpers below read the instance list, recipe and length ceiling from it.
COMPUTE_CHOICE = [COMPUTE_CHOICE]
# The job's storage volume in GB, shown in the approval summary
# (finetuning/references/serverful-launch.md). An instance type with local NVMe storage ignores it.
# TODO: derive this from the base model's unpacked size and the job's inputs, or settle the lookup,
# instead of a fixed default.
VOLUME_SIZE_GB = 100
# Literals only: a serverful trainer writes them into the recipe while the pipeline is built.
HYPERPARAMETERS = [HYPERPARAMETERS]
# The technique's own trainer arguments (RLVR: the reward function; RLAIF: the judge and its builtin prompt).
TRAINER_EXTRA_KWARGS = [TRAINER_EXTRA_KWARGS]

GROUP_CONTEXT_ARN = "[GROUP_CONTEXT_ARN]"  # the group's ModelGroup context; "" to look it up after the group exists
TRIAL_COMPONENT_ARN_PREFIX = f"arn:aws:sagemaker:{REGION}:[ACCOUNT_ID]:experiment-trial-component/"

EVALUATE = [EVALUATE]  # True when an evaluation was asked for
CRITERIA_ARN = "[CRITERIA_ARN]"
EVAL_DATASET_S3_URI = "[EVAL_DATASET_S3_URI]"
EVAL_OUTPUT_S3_URI = "[EVAL_OUTPUT_S3_URI]"
ACCEPT_EULA = [ACCEPT_EULA]

MLFLOW_APP_ARN = [MLFLOW_APP_ARN]  # a quoted ARN, or None (unquoted) when no app was given

# The project, domain and user-profile tags reach the training job through the pipeline's tags.
PROJECT_TAGS = [PROJECT_TAGS]

PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
RUN_LOG_FIELDS = [RUN_LOG_FIELDS]  # extra fields for the launch entry; {} for none

# Serverful helpers. The SDK and mlflow imports run only inside a call.
def serverful_choice(choice):
    """Return the prepared compute choice when its ``path`` is serverful, else None (serverless).

    ``choice`` is the config itself, as a dict or as its JSON text. A config that picks serverful
    must carry the instance list compute selection prepared.
    """
    import json

    if not choice:
        return None
    if isinstance(choice, str):
        if choice.lstrip().startswith("["):
            raise ValueError("COMPUTE_CHOICE is still a placeholder: paste the prepared config from compute selection.")
        choice = json.loads(choice)
    if choice.get("path") != "serverful":
        return None
    serverful = choice.get("serverful") or {}
    if not serverful.get("instance_preferences"):
        raise ValueError("The compute choice picks serverful but has no serverful.instance_preferences; rerun compute selection.")
    return choice


def instance_preferences(choice):
    """The prepared instance list as ``InstancePreference`` objects, in order, None for serverless."""
    if choice is None:
        return None
    from sagemaker.core.shapes import InstancePreference

    return [
        InstancePreference(
            instance_type=entry["instance_type"],
            instance_count=entry["instance_count"],
            **({"training_plan_arns": [entry["training_plan_arn"]]} if entry.get("training_plan_arn") else {}),
        )
        for entry in choice["serverful"]["instance_preferences"]
    ]


def build_compute(choice, volume_size_in_gb=None):
    """The trainer's ``compute=`` for a serverful choice, None for serverless.

    ``volume_size_in_gb`` is the job's storage volume; None keeps the SDK's default.
    """
    if choice is None:
        return None
    from sagemaker.train import Compute

    volume = {"volume_size_in_gb": volume_size_in_gb} if volume_size_in_gb is not None else {}
    return Compute(instance_preferences=instance_preferences(choice), **volume)


def serverful_trainer_kwargs(choice, technique, base_model, scope_tags=(), volume_size_in_gb=None):
    """Return ``(kwargs, tags)`` to add to a serverful trainer call.

    ``kwargs`` holds ``compute``, ``enforce_sequence_length`` (``recipe_length_is_ceiling``) and
    ``recipe_name``. ``tags`` holds the technique and Hub model tags the service adds only on a
    serverless job, then the project's domain and user-profile tags.
    """
    serverful = choice["serverful"]
    if not serverful.get("recipe"):
        # Without recipe_name the SDK takes the first Hub recipe, not the one the customer approved.
        raise ValueError("The compute choice has no serverful.recipe; rerun compute selection.")
    kwargs = {
        "compute": build_compute(choice, volume_size_in_gb),
        "enforce_sequence_length": serverful.get("recipe_length_is_ceiling", True) is not False,
        "recipe_name": serverful["recipe"],
    }
    tags = [
        {"key": "sagemaker:customization-technique", "value": technique},
        {"key": "sagemaker-studio:jumpstart-model-id", "value": base_model},
        *scope_tags,
    ]
    return kwargs, tags


def create_serverful_mlflow_run(app_arn, experiment_name, technique, base_model, project_id=None):
    """Create the MLflow run a serverful job logs to and return ``(trainer_kwargs, run_id)``.

    The SDK links a serverful job to a run but does not create one. The experiment is named after
    the model package group, as serverless names it; the run is tagged ``run_type`` and ``base_model``.
    """
    import time

    import mlflow
    from mlflow.tracking import MlflowClient

    mlflow.set_tracking_uri(app_arn)
    client = MlflowClient()
    experiment = client.get_experiment_by_name(experiment_name)
    experiment_id = experiment.experiment_id if experiment else client.create_experiment(experiment_name)
    run_name = f"{experiment_name}-{time.strftime('%Y%m%d%H%M%S', time.gmtime())}"
    tags = {"run_type": technique.lower(), "base_model": base_model}
    if project_id:
        tags["sagemaker:project-id"] = project_id
    run = client.create_run(experiment_id, run_name=run_name, tags=tags)
    kwargs = dict(
        mlflow_resource_arn=app_arn,
        mlflow_experiment_name=experiment_name,
        mlflow_experiment_id=experiment_id,
        mlflow_run_name=run_name,
        mlflow_run_id=run.info.run_id,
    )
    print(f"MLflow run for this job: {run.info.run_id} in experiment {experiment_name}")
    return kwargs, run.info.run_id


def end_mlflow_run(app_arn, run_id, status="FAILED"):
    """End a pre-created run (FAILED, or KILLED for a stopped job), so it does not stay RUNNING."""
    if not (app_arn and run_id):
        return
    import mlflow
    from mlflow.tracking import MlflowClient

    mlflow.set_tracking_uri(app_arn)
    MlflowClient().set_terminated(run_id, status)


def end_unused_mlflow_run(app_arn, run_id):
    """End a pre-created run as FAILED when no job was created."""
    end_mlflow_run(app_arn, run_id, "FAILED")


COMPUTE_CHOICE = serverful_choice(COMPUTE_CHOICE)
if COMPUTE_CHOICE is None:
    raise ValueError("COMPUTE_CHOICE does not pick serverful; this template is the serverful path only.")
RECIPE_NAME = COMPUTE_CHOICE["serverful"]["recipe"]
# compute, enforce_sequence_length and recipe_name. The job's tags come from the pipeline (PROJECT_TAGS).
serverful_kwargs, _ = serverful_trainer_kwargs(COMPUTE_CHOICE, TECHNIQUE, BASE_MODEL_ID, volume_size_in_gb=VOLUME_SIZE_GB)

# The group the register step files into, created when it is missing (../../pipelines/references/wiring.md
# § Upsert), then its ModelGroup context for the link step.
import boto3
from botocore.exceptions import ClientError
from sagemaker.core.resources import ModelPackageGroup

group_kwargs = {"model_package_group_name": MODEL_PACKAGE_GROUP, "model_package_group_description": ""}
project_tags = [{"key": t["Key"], "value": t["Value"]} for t in PROJECT_TAGS if t.get("Key") == "sagemaker:project-id"]
if project_tags:
    group_kwargs["tags"] = project_tags
try:
    model_package_group = ModelPackageGroup.create(**group_kwargs)
    print(f"Created model package group {MODEL_PACKAGE_GROUP}")
except ClientError as e:
    # CreateModelPackageGroup reports an existing group as ValidationException. Any other
    # ValidationException (for example a bad name) is a real error, so the group is read back to tell
    # them apart: the original error is raised when it does not exist.
    if e.response["Error"]["Code"] not in ("ResourceInUse", "ValidationException"):
        raise
    try:
        model_package_group = ModelPackageGroup.get(model_package_group_name=MODEL_PACKAGE_GROUP)
    except Exception:
        raise e from None
    print(f"Using the existing model package group {MODEL_PACKAGE_GROUP}")
if not GROUP_CONTEXT_ARN:
    group_arn = model_package_group.model_package_group_arn
    sm = boto3.client("sagemaker", region_name=REGION)
    for _ in range(10):  # a new group gets its context a few seconds after it is created
        # SourceUri only: ListContexts rejects SourceUri combined with ContextType, so filter the type here.
        contexts = [c for c in sm.list_contexts(SourceUri=group_arn)["ContextSummaries"]
                    if c.get("ContextType") == "ModelGroup"]
        if contexts:
            GROUP_CONTEXT_ARN = contexts[0]["ContextArn"]
            break
        time.sleep(3)
    else:
        raise RuntimeError(f"No ModelGroup context for {MODEL_PACKAGE_GROUP} yet; run the script again in a minute.")

# Cell 2: MLflow run (the SDK links the job to a run but does not create one)

mlflow_kwargs, mlflow_run_id = {}, None
if MLFLOW_APP_ARN:
    # The run carries the project tag, as a single-job run does.
    project_id = next((t["Value"] for t in PROJECT_TAGS if t.get("Key") == "sagemaker:project-id"), None)
    mlflow_kwargs, mlflow_run_id = create_serverful_mlflow_run(
        MLFLOW_APP_ARN, MODEL_PACKAGE_GROUP, TECHNIQUE, BASE_MODEL_ID, project_id=project_id)

# Cell 3: Steps

# Every step is built inside one guard: if any of them raises, nothing started, so the
# pre-created MLflow run is ended instead of left RUNNING.
try:
    pipeline_session = PipelineSession()

    trainer = [TRAINER_CLASS](
        model=BASE_MODEL_ID,
        training_type=TRAINING_TYPE,
        **serverful_kwargs,
        s3_output_path=OUTPUT_S3_URI,  # compression is turned off only when the output path is set
        disable_output_compression=True,  # the register step points the package at the weights folder
        accept_eula=ACCEPT_EULA,  # a gated base model's trainer refuses to build without it
        role=ROLE_ARN,
        sagemaker_session=pipeline_session,
        **TRAINER_EXTRA_KWARGS,
        **mlflow_kwargs,
    )
    for name, value in HYPERPARAMETERS.items():
        setattr(trainer.hyperparameters, name, value)

    train_step = TrainingStep(
        name="train",
        step_args=trainer.train(training_dataset=TRAIN_S3_URI, validation_dataset=VALIDATION_S3_URI),
    )

    base_model = BaseModel(hub_content_name=BASE_MODEL_ID, hub_content_version=HUB_CONTENT_VERSION,
                           recipe_name=RECIPE_NAME)
    builder = ModelBuilder(s3_model_data_url=train_step.properties.ModelArtifacts.S3ModelArtifacts,
                           role_arn=ROLE_ARN, sagemaker_session=pipeline_session)
    register_step = ModelStep(
        name="register",
        step_args=builder.register(
            model_package_group_name=MODEL_PACKAGE_GROUP,
            base_model=base_model,
            # The package records how it was trained (no ServerlessJobConfig on a serverful job).
            customer_metadata_properties={"customization_technique": TECHNIQUE, "peft": PEFT},
        ),
    )

    trial_component_arn = Join(on="", values=[TRIAL_COMPONENT_ARN_PREFIX, train_step.properties.TrainingJobName,
                                              "-aws-training-job"])
    link_step = LineageStep(
        name="link",
        depends_on=[register_step],
        associations=[LineageAssociation(source=LineageEntityReference(arn=GROUP_CONTEXT_ARN),
                                         destination=LineageEntityReference(arn=trial_component_arn),
                                         association_type="ContributedTo")],
    )

    STEPS = [train_step, register_step, link_step]
    if EVALUATE:
        from sagemaker.train.evaluate import GenAIEvaluator

        evaluator = GenAIEvaluator(
            inference_provider="SAGEMAKER", model=BASE_MODEL_ID,
            input_model_package_arn=register_step.properties.ModelPackageArn,
            evaluation_criteria=CRITERIA_ARN, dataset=EVAL_DATASET_S3_URI, s3_output_path=EVAL_OUTPUT_S3_URI,
            accept_eula=ACCEPT_EULA, tags=PROJECT_TAGS, sagemaker_session=pipeline_session,
        )
        STEPS.append(JobStep(name="evaluate", step_args=evaluator.evaluate(), depends_on=[register_step, link_step]))
except Exception:
    end_unused_mlflow_run(MLFLOW_APP_ARN, mlflow_run_id)
    raise

print("Pipeline DAG (approved before this script was written):")
for step in STEPS:
    print(f"  {step.name} ({type(step).__name__})")

# Cell 4: Upsert and start

sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import record_job

pipeline = Pipeline(name=PIPELINE_NAME, steps=STEPS, sagemaker_session=pipeline_session)
execution = None
try:
    # The train step must write uncompressed weights: a model.tar.gz cannot be registered. Checked on the
    # step's request before anything starts, so no billed training runs only for register to fail.
    train_request = next(s for s in json.loads(pipeline.definition())["Steps"] if s["Name"] == "train")["Arguments"]
    output_config = train_request.get("OutputDataConfig") or {}
    if output_config.get("CompressionType") != "NONE" or str(output_config.get("S3OutputPath", "")).endswith(".tar.gz"):
        raise RuntimeError("The training step would write a compressed model.tar.gz, which cannot be registered. "
                           "Set OUTPUT_S3_URI to an S3 folder and run the script again.")
    pipeline.upsert(role_arn=ROLE_ARN, tags=PROJECT_TAGS)
    execution = pipeline.start()
except Exception:
    # Nothing started, so there is no execution ARN for a run-log entry. Say what was left behind.
    print(f"{PIPELINE_NAME} did not start. If upsert succeeded, the pipeline exists with no execution; "
          "it can be deleted from the Pipelines page in Studio.")
    raise
finally:
    if execution is None:
        # Nothing started: end the pre-created run, or it stays RUNNING.
        end_unused_mlflow_run(MLFLOW_APP_ARN, mlflow_run_id)
record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
           status="launched", arn=execution.arn, **RUN_LOG_FIELDS)
print(f"Started {PIPELINE_NAME}: {execution.arn}")
print("When it ends, run scripts/finish_serverful_run.py (../references/serverful-pipeline.md § Close out).")
