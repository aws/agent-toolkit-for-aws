# RLVR (Reinforcement Learning from Verifiable Rewards) Template

# Cell 0 [markdown]: Fine-Tuning

# Cell 1: Install Dependencies

# A serverful job with an MLflow app also needs `mlflow` and `sagemaker-mlflow` (an ARN tracking
# URI): the template creates the MLflow run the job logs to.

# The SDK comes from sdk-getting-started: `train(on_submit=...)` and `get_metric_history` need
# the SageMaker Python SDK version its setup page installs. Run the script with the Python of
# that environment, or run the notebook on a kernel of it, and do not install or upgrade the
# SDK here (sdk-getting-started says why).

# Cell 2: Setup & Credentials

import boto3
import json
from pathlib import Path
from botocore.exceptions import ClientError
from sagemaker.ai_registry.dataset import DataSet
from sagemaker.core.resources import ModelPackageGroup
from sagemaker.core.helper.session_helper import Session, get_execution_role
from sagemaker.core import Attribution, set_attribution

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# Setup
sm_client = boto3.Session().client("sagemaker")
sagemaker_session = Session(sagemaker_client=sm_client)
bucket = sagemaker_session.default_bucket()

# Configuration - USER please fill in these fields with your information:

BASE_MODEL = ""  # e.g., "meta-textgeneration-llama-3-8b"
TRAINING_DATA_S3 = ""  # S3 path
S3_OUTPUT_PATH = f"s3://{bucket}/finetuning-output/"
ROLE_ARN = get_execution_role() # You can change this to a specific role.
ACCEPT_EULA = False  # Set to True to accept the base model's End-User License Agreement
MODEL_PACKAGE_GROUP_NAME = ""  # Auto-generated based on use case

# Run log (placeholders documented in directory-management/overview.md, Run Log)
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
RUN_LOG_FIELDS = [RUN_LOG_FIELDS]  # extra fields for the launch entry (finetuning/overview.md, Section 1.4); {} for none

# Serverful compute (finetuning/overview.md, Section 0). Agent: when compute_choice.path is
# "serverful", replace None with the prepared config compute selection produced, pasted as given (a
# dict, or its JSON text). The serverful helpers at the end of this cell read the instance list,
# recipe and length ceiling from it.
# Serverless keeps None.
COMPUTE_CHOICE = None  # e.g., {"path": "serverful", "serverful": {"recipe": "...", "instance_preferences": [...]}}

# Agent: serverful only. The project's domain and user-profile tags (finetuning/overview.md,
# Section 1.3, step 5). The service adds them on a serverless job and not on a serverful one.
SERVERFUL_SCOPE_TAGS = []  # e.g., [{"key": "sagemaker:domain-arn", "value": "arn:aws:sagemaker:..."}]

# Serverful only: the job's storage volume in GB, shown in the approval summary
# (finetuning/references/serverful-launch.md). An instance type with local NVMe storage ignores it.
# TODO: derive this from the base model's unpacked size and the job's inputs, or settle the lookup,
# instead of a fixed default.
VOLUME_SIZE_GB = 100

# Custom recipe (uncomment to override default training recipe)
# RECIPE = "my_recipe.yaml"  # local path or S3 URI
RECIPE = None

# Parameter overrides (uncomment to override specific params without a full recipe file)
# In serverless, only a limited set of params is overridable; unsupported ones are dropped.
# OVERRIDES = {"learning_rate": 1e-5, "max_epochs": 3}
OVERRIDES = None

# Agent: set per finetuning/overview.md, Section 1.4; with None the SDK picks or creates the app.
MLFLOW_APP_ARN = None

# Agent: the time budget of finetuning/overview.md, Section 1.6, in seconds, for a serverless job. The
# service stops the job at this runtime, so a stated limit is enforced, not only projected; None keeps
# the service default. A serverful job (COMPUTE_CHOICE set) keeps the recipe runner's own limit.
MAX_RUNTIME_SECONDS = None

# Agent: every hyperparameter this job sets beyond the template's own warmup lines, by name, and only
# the values shown in the configuration summary (finetuning/overview.md, Section 1.3). The
# Hyperparameter Overrides cell applies exactly these; nothing else in the script changes them.
HYPERPARAMETERS = {}  # e.g., {"max_epochs": 3, "learning_rate": 0.0001}

# Validation decoding = the evaluation contract's decoding (finetuning/overview.md, Section 1.4).
# None keeps the recipe's validation default, which decodes greedily. A recipe may decode
# validation greedily whatever this temperature; the job log shows it (Section 1.5).
EVAL_TEMPERATURE = None  # e.g., 0.6 for a thinking model the evaluation samples

# Steps between validations and checkpoints, a divisor of the planned steps; sent as both
# save_freq and test_freq (finetuning/overview.md, Section 1.4). None keeps the recipe's values.
# A serverless job may drop them: read the applied values back from the job log
# (trainer_config of finetuning/scripts/rl_curves.py) before relying on them.
CHECKPOINT_FREQ = None  # e.g., 5

# Serverful helpers. Serverless never calls them: serverful_choice(None) is None, and the SDK
# and mlflow imports run only inside a serverful call.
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

# Cell 3: Register Reward Function

# The trainer reads only JSONL; DataSet.create also accepts formats the trainer cannot read. Checked
# before the evaluator below is created.
if not TRAINING_DATA_S3.lower().endswith(".jsonl"):
    raise ValueError(f"TRAINING_DATA_S3 must be a .jsonl file, got {TRAINING_DATA_S3!r}. Convert the dataset to JSONL first.")

from sagemaker.ai_registry.evaluator import Evaluator

# The ARN of the Lambda created for the reward, or the local lambda_function.py path, which
# Evaluator.create uploads and deploys with the defaults Step 9 of
# finetuning/references/rlvr_reward_function.md states.
reward_function_source = ""

evaluator = Evaluator.create(
    name="[GENERATE A NAME FOR THE EVALUATOR HERE]",
    type="RewardFunction",
    source=reward_function_source,
    role=ROLE_ARN,
)
CUSTOM_REWARD_FUNCTION = evaluator.arn
print(f"Reward Function ARN: {CUSTOM_REWARD_FUNCTION}")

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
    if e.response['Error']['Code'] in ('ResourceInUse', 'ValidationException'):
        model_package_group = ModelPackageGroup.get(model_package_group_name=MODEL_PACKAGE_GROUP_NAME)
        print(f"There is already a model package group with the name {MODEL_PACKAGE_GROUP_NAME}.\nIf you want to save your finetuned model under a different name, change the value of MODEL_PACKAGE_GROUP_NAME in the previous cell.")
    else:
        raise

# Create Dataset
# Register dataset in SageMaker AI Registry. This creates a versioned dataset that can be referenced by ARN
dataset = DataSet.create(
    name=MODEL_PACKAGE_GROUP_NAME,
    source=TRAINING_DATA_S3,
    role=ROLE_ARN,  # the approved execution role; without it the SDK uses the session's own role
    wait=True
)
TRAINING_DATASET_ARN = dataset.arn

print(f"Here is your model package group ARN: {model_package_group.model_package_group_arn}\n")
print(f"Here is your training dataset ARN: {dataset.arn}")

# Cell 5: Configure Trainer

from sagemaker.train.rlvr_trainer import RLVRTrainer
from sagemaker.train.common import TrainingType


trainer_kwargs = dict(
    model=BASE_MODEL,
    model_package_group=model_package_group,
    # The DataSet object, not its ARN: the trainer's pre-submit reward check reads the
    # training data as a .jsonl file, which the DataSet resolves to its S3 source.
    training_dataset=dataset,
    s3_output_path=S3_OUTPUT_PATH,
    sagemaker_session=sagemaker_session,
    # accept_eula=ACCEPT_EULA, # Uncomment for a gated model (model_access "gated")
    role=ROLE_ARN,
    custom_reward_function=CUSTOM_REWARD_FUNCTION,
)

if RECIPE is not None:
    trainer_kwargs["recipe"] = RECIPE

if CHECKPOINT_FREQ is not None:
    # Trainer settings outside the hyperparameter spec travel in overrides=, which a
    # serverless job may drop; the job log's trainer_config shows the applied values.
    OVERRIDES = {**(OVERRIDES or {}), "save_freq": CHECKPOINT_FREQ, "test_freq": CHECKPOINT_FREQ}

if OVERRIDES is not None:
    trainer_kwargs["overrides"] = OVERRIDES

if PROJECT_ID is not None:
    trainer_kwargs.setdefault("tags", []).append({"key": "sagemaker:project-id", "value": PROJECT_ID})

mlflow_run_id = None
if COMPUTE_CHOICE is not None:
    # Compute, recipe, length ceiling and the tags the service adds only on a serverless job.
    serverful_kwargs, serverful_tags = serverful_trainer_kwargs(
        COMPUTE_CHOICE, "RLVR", BASE_MODEL, SERVERFUL_SCOPE_TAGS, VOLUME_SIZE_GB)
    trainer_kwargs.update(serverful_kwargs)
    trainer_kwargs.setdefault("tags", []).extend(serverful_tags)
    if MLFLOW_APP_ARN is not None:
        # The SDK links a serverful job to an MLflow run but does not create one.
        mlflow_kwargs, mlflow_run_id = create_serverful_mlflow_run(
            MLFLOW_APP_ARN, MODEL_PACKAGE_GROUP_NAME, "RLVR", BASE_MODEL, PROJECT_ID)
        trainer_kwargs.update(mlflow_kwargs)

if MLFLOW_APP_ARN is not None:
    trainer_kwargs["mlflow_resource_arn"] = MLFLOW_APP_ARN

if MAX_RUNTIME_SECONDS is not None and COMPUTE_CHOICE is None:
    from sagemaker.core.training.configs import StoppingCondition
    trainer_kwargs["stopping_condition"] = StoppingCondition(max_runtime_in_seconds=MAX_RUNTIME_SECONDS)

try:
    trainer = RLVRTrainer(**trainer_kwargs)
except Exception:
    # No job exists yet: end the pre-created MLflow run, or it stays RUNNING.
    if mlflow_run_id is not None:
        end_unused_mlflow_run(MLFLOW_APP_ARN, mlflow_run_id)
    raise
print("Here are the recommended hyperparameters for the current training job:")
print(f"Batch size: {trainer.hyperparameters.global_batch_size}")
print(f"Learning rate: {trainer.hyperparameters.learning_rate}")
# Delete the following print statement for Nova models (Nova models don't use max_epochs)
print(f"Number of epochs: {trainer.hyperparameters.max_epochs}") 

# To see all available hyperparameters and their valid ranges: trainer.hyperparameters.get_info()

# Cell 6: Hyperparameter Overrides

# Set hyperparameters in HYPERPARAMETERS (Setup & Credentials cell), not here.
# Each assignment is checked against the recipe the trainer runs (on dedicated instances, the
# prepared recipe); a rejected value raises with the allowed values.

# Warmup is 10% of total steps. warmup_steps overrides the ratio, so it is set to 0.
# To use a different share, change 0.1 here.
if hasattr(trainer.hyperparameters, "warmup_steps"):
    trainer.hyperparameters.warmup_steps = 0
if hasattr(trainer.hyperparameters, "lr_warmup_steps_ratio"):
    trainer.hyperparameters.lr_warmup_steps_ratio = 0.1

try:
    # Validation decodes like the evaluation (finetuning/overview.md, Section 1.5)
    if EVAL_TEMPERATURE is not None:
        trainer.hyperparameters.temperature = EVAL_TEMPERATURE
    for hp_name, hp_value in HYPERPARAMETERS.items():
        setattr(trainer.hyperparameters, hp_name, hp_value)
except Exception:
    # A value the recipe rejects: no job exists yet, so end the pre-created MLflow run.
    if globals().get("mlflow_run_id") is not None:
        end_unused_mlflow_run(MLFLOW_APP_ARN, mlflow_run_id)
    raise

# The values this job sets, as the trainer holds them.
APPLIED_HYPERPARAMETERS = trainer.hyperparameters.to_user_dict()
print("Hyperparameters this job sets:", json.dumps(APPLIED_HYPERPARAMETERS, sort_keys=True))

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


# Serverful: a quota rejection raises here, and a capacity failure ends the job as Failed
# (compute-prepared-config.md § At launch).
try:
    training_job = trainer.train(wait=WAIT, poll=5, on_submit=record_launch)
except FailedStatusError:
    if "job" in submitted:
        record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="failed",
                   arn=submitted["job"].training_job_arn)
    if mlflow_run_id is not None:
        # The job failed; its container may never have ended the pre-created run.
        end_mlflow_run(MLFLOW_APP_ARN, mlflow_run_id, "FAILED")
    raise
except Exception:
    # No job was created (for example a quota rejection): end the pre-created MLflow run, or it stays RUNNING.
    if "job" not in submitted and mlflow_run_id is not None:
        end_unused_mlflow_run(MLFLOW_APP_ARN, mlflow_run_id)
    raise
job_ended = training_job.training_job_status in ("Completed", "Failed", "Stopped")
if mlflow_run_id is not None and training_job.training_job_status in ("Failed", "Stopped"):
    end_mlflow_run(MLFLOW_APP_ARN, mlflow_run_id,
                   "FAILED" if training_job.training_job_status == "Failed" else "KILLED")

print(f"Training Job Name: {training_job.training_job_name}")
print(f"Training Status: {training_job.training_job_status}")
# Serverful: the placed instance (compute-prepared-config.md § At launch); absent on serverless.
selected_instance = getattr(getattr(training_job, "resource_config", None), "selected_instance_type", None)
if selected_instance:
    print(f"Selected instance type: {selected_instance}")

# Save manifest
manifest_dir = Path("[PROJECT_DIR]") / "manifests"
manifest_dir.mkdir(parents=True, exist_ok=True)
manifest_path = manifest_dir / f"training-{training_job.training_job_name}.json"
manifest_path.write_text(json.dumps({
    "training_job_name": training_job.training_job_name,
    "model_package_group_name": MODEL_PACKAGE_GROUP_NAME,
}, indent=2))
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

# Core RL metrics - adjust val-core metric names based on your data source and reward function
metrics = [
    "critic/rewards/mean",
    "response_length/mean",
    "actor/entropy_loss",
    "actor/grad_norm",
    "critic/advantages/mean",
]
# Note: Validation reward metrics follow the pattern: val-core/{data_source}/reward(/acc)/mean@{k}
# Add your specific val-core metrics to the list above, e.g.:
#   "val-core/my_dataset/reward/mean@1"
# ResponseQuality: Verl allows printing to a file. Check training job output for details.

fig, axes = plt.subplots(1, len(metrics), figsize=(4 * len(metrics), 3))
for idx, metric in enumerate(metrics):
    points = history.get(metric, [])
    if points:
        axes[idx].plot([p.step for p in points], [p.value for p in points], linewidth=2, marker='o', markersize=4)
        axes[idx].set_xlabel('Step')
        axes[idx].set_ylabel(metric.split('/')[-1])
        axes[idx].set_title(metric, fontweight='bold')
        axes[idx].grid(True, alpha=0.3)

plt.suptitle(f'Training Metrics: {training_job.training_job_name}', fontweight='bold')
plt.tight_layout()
plt.show()
