# RLAIF (Reinforcement Learning from AI Feedback) Template — Custom Reward Prompt

# Cell 0 [markdown]: Fine-Tuning

# Cell 1: Install Dependencies

# The SDK comes from sdk-getting-started: `train(on_submit=...)` and `get_metric_history` need
# the SageMaker Python SDK version its setup page installs. Run the script with the Python of
# that environment, or run the notebook on a kernel of it, and do not install or upgrade the
# SDK here (sdk-getting-started says why).

# Serverless only: there is no validated workflow for a custom judge prompt on serverful compute, so
# this template takes no compute.
# Serverful RLAIF uses rlaif_builtin.py with a builtin reward prompt (finetuning/overview.md, Section 0).

# Cell 2: Setup & Credentials

import json
from pathlib import Path

import boto3
from botocore.exceptions import ClientError
from sagemaker.ai_registry.air_constants import REWARD_PROMPT
from sagemaker.ai_registry.dataset import DataSet
from sagemaker.ai_registry.evaluator import Evaluator
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.helper.session_helper import Session, get_execution_role
from sagemaker.core.resources import ModelPackageGroup
from sagemaker.train.common import TrainingType
from sagemaker.train.rlaif_trainer import RLAIFTrainer

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# Setup
sm_client = boto3.Session().client("sagemaker")
sagemaker_session = Session(sagemaker_client=sm_client)
bucket = sagemaker_session.default_bucket()

# Configuration - USER please fill in these fields with your information:

BASE_MODEL = ""  # Sagemaker Hub model id
TRAINING_DATA_S3 = ""  # S3 path
S3_OUTPUT_PATH = f"s3://{bucket}/finetuning-output/"
ROLE_ARN = get_execution_role()  # You can change this to a specific role
ACCEPT_EULA = (
    False  # Set to True to accept the base model's End-User License Agreement (OSS models only)
)
MODEL_PACKAGE_GROUP_NAME = ""  # Auto-generated based on use case

# Run log (placeholders documented in directory-management/overview.md, Run Log)
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
RUN_LOG_FIELDS = [RUN_LOG_FIELDS]  # extra fields for the launch entry (finetuning/overview.md, Section 1.4); {} for none

# Agent: set per finetuning/overview.md, Section 1.4; with None the SDK picks or creates the app.
MLFLOW_APP_ARN = None

# Agent: the time budget of finetuning/overview.md, Section 1.6, in seconds, for a serverless job. The
# service stops the job at this runtime, so a stated limit is enforced, not only projected; None keeps
# the service default.
MAX_RUNTIME_SECONDS = None

# Reward model — the Bedrock LLM used as judge
# Available models and regions: see references/rlaif_guide.md
REWARD_MODEL_ID = ""

# Cell 3: Register Custom Reward Prompt

# Insert path to the custom Jinja prompt file (usually ../scripts/custom_reward_prompt.jinja)
CUSTOM_PROMPT_PATH = ""

reward_prompt_evaluator = Evaluator.create(
    name="[GENERATE A NAME FOR THE EVALUATOR HERE]",  # lowercase alphanumeric + hyphens, max 63 chars, with the project id (Step 9 of rlvr_reward_function.md)
    type=REWARD_PROMPT,
    source=CUSTOM_PROMPT_PATH,
    judge_models=[{"InferenceProvider": "Bedrock", "ModelId": REWARD_MODEL_ID}],
    output_metrics=[{"Name": "score", "Type": "number"}],
    sagemaker_session=sagemaker_session,
    wait=True,
)
REWARD_PROMPT_ARN = reward_prompt_evaluator.arn
print(f"Reward Prompt Evaluator ARN: {REWARD_PROMPT_ARN}")

# Cell 4: Create Dataset and Model Package Group

# Agent: set PROJECT_ID to the active SageMaker Project's ProjectId, else None. It
# associates the training job and the model package group via Lineage.
# See ../../projects/references/resource-association.md.
PROJECT_ID = None

# Create Model Package Group
group_kwargs = {
    "model_package_group_name": MODEL_PACKAGE_GROUP_NAME,
    "model_package_group_description": "",
}
if PROJECT_ID is not None:
    group_kwargs.setdefault("tags", []).append({"key": "sagemaker:project-id", "value": PROJECT_ID})

try:
    model_package_group = ModelPackageGroup.create(**group_kwargs)
    print(f"Created new model package group named {MODEL_PACKAGE_GROUP_NAME}")
except ClientError as e:
    if e.response["Error"]["Code"] in ("ResourceInUse", "ValidationException"):
        model_package_group = ModelPackageGroup.get(
            model_package_group_name=MODEL_PACKAGE_GROUP_NAME
        )
        print(
            f"There is already a model package group with the name {MODEL_PACKAGE_GROUP_NAME}.\nIf you want to save your finetuned model under a different name, change the value of MODEL_PACKAGE_GROUP_NAME in the previous cell."
        )
    else:
        raise

# Create Dataset
# role: the approved execution role; without it the SDK uses the session's own role.
dataset = DataSet.create(name=MODEL_PACKAGE_GROUP_NAME, source=TRAINING_DATA_S3, role=ROLE_ARN, wait=True)
TRAINING_DATASET_ARN = dataset.arn

print(f"Here is your model package group ARN: {model_package_group.model_package_group_arn}\n")
print(f"Here is your training dataset ARN: {dataset.arn}")

# Cell 5: Configure Trainer

trainer_kwargs = dict(
    model=BASE_MODEL,
    model_package_group=model_package_group,
    reward_model_id=REWARD_MODEL_ID,
    reward_prompt=REWARD_PROMPT_ARN,  # ARN of the registered custom prompt evaluator
    training_dataset=TRAINING_DATASET_ARN,
    s3_output_path=S3_OUTPUT_PATH,
    sagemaker_session=sagemaker_session,
    # accept_eula=ACCEPT_EULA,  # Uncomment for a gated model (model_access "gated")
    role=ROLE_ARN,
)

if PROJECT_ID is not None:
    trainer_kwargs.setdefault("tags", []).append({"key": "sagemaker:project-id", "value": PROJECT_ID})

if MLFLOW_APP_ARN is not None:
    trainer_kwargs["mlflow_resource_arn"] = MLFLOW_APP_ARN

if MAX_RUNTIME_SECONDS is not None:
    from sagemaker.core.training.configs import StoppingCondition
    trainer_kwargs["stopping_condition"] = StoppingCondition(max_runtime_in_seconds=MAX_RUNTIME_SECONDS)

trainer = RLAIFTrainer(**trainer_kwargs)

print("Here are the recommended hyperparameters for the current training job:")
print(f"Batch size:    {trainer.hyperparameters.global_batch_size}")
print(f"Learning rate: {trainer.hyperparameters.learning_rate}")
print(f"Epochs:        {trainer.hyperparameters.max_epochs}")

# To see all available hyperparameters and their valid ranges: trainer.hyperparameters.get_info()

# Cell 6: Hyperparameter Overrides

# To change a hyperparameter, uncomment its corresponding line, and set the value you want.

# Note: If the value you choose is not supported for your model, you will get an error indicating the allowed range.

# Warmup is 10% of total steps. warmup_steps overrides the ratio, so it is set to 0.
# To use a different share, change 0.1 here.
if hasattr(trainer.hyperparameters, "warmup_steps"):
    trainer.hyperparameters.warmup_steps = 0
if hasattr(trainer.hyperparameters, "lr_warmup_steps_ratio"):
    trainer.hyperparameters.lr_warmup_steps_ratio = 0.1

# Uncomment the following line to change the learning rate
# trainer.hyperparameters.learning_rate = 0.0002

# Uncomment the following line to change the batch size
# trainer.hyperparameters.global_batch_size = 16

# Uncomment the following line to change the number of epochs
# trainer.hyperparameters.max_epochs = 5

# Cell 7: Start Training

import sys
sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import record_job
from sagemaker.core.utils.exceptions import FailedStatusError

# Start training: on_submit records the launch as soon as the service accepts the job
WAIT = True  # False = start the job and return without waiting
submitted = {}


def record_launch(job):
    submitted["job"] = job
    record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="launched",
               arn=job.training_job_arn, **RUN_LOG_FIELDS)


try:
    training_job = trainer.train(wait=WAIT, poll=5, on_submit=record_launch)
except FailedStatusError:
    if "job" in submitted:
        record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="failed",
                   arn=submitted["job"].training_job_arn)
    raise
job_ended = training_job.training_job_status in ("Completed", "Failed", "Stopped")

print(f"Training Job Name: {training_job.training_job_name}")
print(f"Training Status: {training_job.training_job_status}")

# Save manifest
manifest_dir = Path("[PROJECT_DIR]") / "manifests"
manifest_dir.mkdir(parents=True, exist_ok=True)
manifest_path = manifest_dir / f"training-{training_job.training_job_name}.json"
manifest_path.write_text(
    json.dumps(
        {
            "training_job_name": training_job.training_job_name,
            "model_package_group_name": MODEL_PACKAGE_GROUP_NAME,
        },
        indent=2,
    )
)
print(f"Manifest saved: {manifest_path}")

# Record the result once the job has ended (Completed, Failed or Stopped)
if job_ended:
    mlflow_config = getattr(training_job, "mlflow_config", None)
    record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
               status=training_job.training_job_status.lower(), arn=training_job.training_job_arn,
               manifest=str(manifest_path),
               model_package=getattr(training_job, "output_model_package_arn", None),
               mlflow_app_arn=getattr(mlflow_config, "mlflow_resource_arn", None))

# Cell 8: Plot and Display Metrics  # NOTEBOOK_ONLY_SECTION

import matplotlib.pyplot as plt
from sagemaker.train import get_metric_history

history = get_metric_history(training_job)

metrics = [
    "critic/rewards/mean",
    "response_length/mean",
    "actor/entropy_loss",
    "actor/grad_norm",
    "critic/advantages/mean",
]

fig, axes = plt.subplots(1, len(metrics), figsize=(4 * len(metrics), 3))
for idx, metric in enumerate(metrics):
    points = history.get(metric, [])
    if points:
        axes[idx].plot(
            [p.step for p in points],
            [p.value for p in points],
            linewidth=2,
            marker="o",
            markersize=4,
        )
        axes[idx].set_xlabel("Step")
        axes[idx].set_ylabel(metric.split("/")[-1])
        axes[idx].set_title(metric, fontweight="bold")
        axes[idx].grid(True, alpha=0.3)

plt.suptitle(f"Training Metrics: {training_job.training_job_name}", fontweight="bold")
plt.tight_layout()
plt.show()
