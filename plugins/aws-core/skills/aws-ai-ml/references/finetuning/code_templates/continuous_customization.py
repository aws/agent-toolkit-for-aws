# Continuous Customization Template — a further fine-tuning round on a fine-tuned model package

# Cell 0 [markdown]: Continued Fine-Tuning

# Cell 1: Install Dependencies  # NOTEBOOK_ONLY_SECTION

# The SDK comes from sdk-getting-started: `train(on_submit=...)` needs the SageMaker Python SDK
# version its setup page installs. Run the script with the Python of that environment, or run
# the notebook on a kernel of it, and do not install or upgrade the SDK here (sdk-getting-started
# says why).

# Cell 2: Setup & Credentials

import boto3
import json
from pathlib import Path
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.helper.session_helper import Session, get_execution_role

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# Setup
sm_client = boto3.Session().client("sagemaker")
sagemaker_session = Session(sagemaker_client=sm_client)
bucket = sagemaker_session.default_bucket()
S3_OUTPUT_PATH = f"s3://{bucket}/finetuning-output/"
ROLE_ARN = get_execution_role()  # You can change this to a specific role.

# Configuration - USER please fill in these fields with your information:

NEW_TRAINING_DATA_S3 = ""  # S3 path to the dataset for this round
PREVIOUS_MODEL_PACKAGE_GROUP_NAME = ""  # Model package group name from the previous round
PREVIOUS_TRAINING_JOB_NAME = "[PREVIOUS_TRAINING_JOB_NAME]"  # Training job name from the previous round
DATASET_NAME = "[DATASET_NAME]"  # e.g., "customer-support-chatbot-dpo-round2"

# Run log (placeholders documented in directory-management/overview.md, Run Log;
# RUN_LOG_FIELDS in finetuning/overview.md, Section 1.4)
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
RUN_LOG_FIELDS = [RUN_LOG_FIELDS]  # extra fields for the launch entry; {} for none

# Agent: set PROJECT_ID to the active SageMaker Project's ProjectId, else None.
# See ../../projects/references/resource-association.md.
PROJECT_ID = None

# Agent: set per finetuning/overview.md, Section 1.4; with None the SDK picks or creates the app.
MLFLOW_APP_ARN = None

# Agent: the time budget of finetuning/overview.md, Section 1.6, in seconds, for a serverless job. The
# service stops the job at this runtime, so a stated limit is enforced, not only projected; None keeps
# the service default.
MAX_RUNTIME_SECONDS = None

# The previous job's applied LoRA rank and alpha, which this round keeps because it loads
# that job's adapter (finetuning/references/continuous_customization.md, Section E).
# Cell 3 reads them from the previous job; set them here when Cell 3 is left out.
PREVIOUS_LORA_RANK = None  # e.g., 32
PREVIOUS_LORA_ALPHA = None  # e.g., 64

# Cell 3: Retrieve Previous Model Package ARN

from sagemaker.core.resources import TrainingJob

job = TrainingJob.get(training_job_name=PREVIOUS_TRAINING_JOB_NAME)
previous_model_package_arn = job.output_model_package_arn
print(f"Previous Model Package ARN: {previous_model_package_arn}")
previous_hyperparameters = job.hyper_parameters if isinstance(job.hyper_parameters, dict) else {}
PREVIOUS_LORA_RANK = previous_hyperparameters.get("lora_rank", PREVIOUS_LORA_RANK)
PREVIOUS_LORA_ALPHA = previous_hyperparameters.get("lora_alpha", PREVIOUS_LORA_ALPHA)

# Cell 4: Register New Dataset

from sagemaker.ai_registry.dataset import DataSet

dataset = DataSet.create(
    name=DATASET_NAME,
    source=NEW_TRAINING_DATA_S3,
    role=ROLE_ARN,
    wait=True,
)
new_dataset_arn = dataset.arn
print(f"New Training Dataset ARN: {new_dataset_arn}")

# Cell 5: Add Evaluator (RLVR reward function or RLAIF custom prompt only)

from sagemaker.ai_registry.evaluator import Evaluator
from sagemaker.ai_registry.air_constants import REWARD_FUNCTION, REWARD_PROMPT

evaluator = Evaluator.create(
    name="[GENERATE A NAME FOR THE EVALUATOR HERE]",
    type=REWARD_FUNCTION,  # Use REWARD_FUNCTION for RLVR, REWARD_PROMPT for RLAIF
    source="",  # Path to reward function or prompt file
    role=ROLE_ARN,
    sagemaker_session=sagemaker_session,
    wait=True,
)
print(f"Evaluator ARN: {evaluator.arn}")

# Cell 6: Configure Trainer

# SFT shown; swap the trainer class and add the technique's inputs for DPO, RLVR, or RLAIF.
from sagemaker.train.sft_trainer import SFTTrainer
from sagemaker.train.common import TrainingType
from sagemaker.core.training.configs import StoppingCondition

step2_trainer = SFTTrainer(
    model=previous_model_package_arn,
    training_type=TrainingType.LORA,
    model_package_group=PREVIOUS_MODEL_PACKAGE_GROUP_NAME,
    training_dataset=new_dataset_arn,
    s3_output_path=S3_OUTPUT_PATH,
    sagemaker_session=sagemaker_session,
    role=ROLE_ARN,
    mlflow_resource_arn=MLFLOW_APP_ARN,
    tags=([{"key": "sagemaker:project-id", "value": PROJECT_ID}]
          if PROJECT_ID is not None else None),
    stopping_condition=(StoppingCondition(max_runtime_in_seconds=MAX_RUNTIME_SECONDS)
                        if MAX_RUNTIME_SECONDS is not None else None),
)

# Cell 7: Hyperparameter Overrides

# Warmup is 10% of total steps. warmup_steps overrides the ratio, so it is set to 0.
# To use a different share, change 0.1 here.
if hasattr(step2_trainer.hyperparameters, "warmup_steps"):
    step2_trainer.hyperparameters.warmup_steps = 0
if hasattr(step2_trainer.hyperparameters, "lr_warmup_steps_ratio"):
    step2_trainer.hyperparameters.lr_warmup_steps_ratio = 0.1

# Keep the previous round's adapter shape.
if PREVIOUS_LORA_RANK is not None:
    step2_trainer.hyperparameters.lora_rank = int(PREVIOUS_LORA_RANK)
if PREVIOUS_LORA_ALPHA is not None:
    step2_trainer.hyperparameters.lora_alpha = int(PREVIOUS_LORA_ALPHA)

# To change a hyperparameter, uncomment its line and set the value you want.
# step2_trainer.hyperparameters.learning_rate = 0.0001
# step2_trainer.hyperparameters.max_epochs = 2

# Cell 8: Start Training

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
    step2_job = step2_trainer.train(wait=WAIT, poll=5, on_submit=record_launch)
except FailedStatusError:
    if "job" in submitted:
        record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="failed",
                   arn=submitted["job"].training_job_arn)
    raise
job_ended = step2_job.training_job_status in ("Completed", "Failed", "Stopped")

print(f"Training Job Name for current round: {step2_job.training_job_name}")
print(f"Training Status: {step2_job.training_job_status}")

# Save manifest
manifest_dir = Path("[PROJECT_DIR]") / "manifests"
manifest_dir.mkdir(parents=True, exist_ok=True)
manifest_path = manifest_dir / f"training-{step2_job.training_job_name}.json"
manifest_path.write_text(json.dumps({
    "training_job_name": step2_job.training_job_name,
    "model_package_group_name": PREVIOUS_MODEL_PACKAGE_GROUP_NAME,
}, indent=2))
print(f"Manifest saved: {manifest_path}")

# Record the result once the job has ended (Completed, Failed or Stopped)
if job_ended:
    mlflow_config = getattr(step2_job, "mlflow_config", None)
    record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
               status=step2_job.training_job_status.lower(), arn=step2_job.training_job_arn,
               manifest=str(manifest_path),
               model_package=getattr(step2_job, "output_model_package_arn", None),
               mlflow_app_arn=getattr(mlflow_config, "mlflow_resource_arn", None))
