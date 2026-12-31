# Cell 0 [markdown]: Custom Training Job

# Cell 1: Install dependencies
%pip install --upgrade 'sagemaker>=3.22.0,<4.0' boto3 -q  # NOTEBOOK_ONLY
# With MLFLOW_APP_ARN set, the environment also needs `mlflow` and `sagemaker-mlflow`.

# Cell 2: Configure the training job
import re
import shlex
import sys
import time
import uuid

import boto3
from botocore.exceptions import WaiterError
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.helper.session_helper import Session, get_execution_role
from sagemaker.core.training.configs import (
    CheckpointConfig,
    Compute,
    InputData,
    Networking,
    OutputDataConfig,
    SourceCode,
    StoppingCondition,
)
from sagemaker.train import ModelTrainer

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

REGION = ""
ROLE_ARN = "[ROLE_ARN]"
TRAINING_IMAGE = "[TRAINING_IMAGE_URI]"
ALGORITHM_NAME = ""
SOURCE_DIR = "[SOURCE_DIR]"
ENTRY_SCRIPT = "[ENTRY_SCRIPT]"
REQUIREMENTS = "[REQUIREMENTS]"
TRAINING_S3_URI = "[TRAINING_S3_URI]"
OUTPUT_S3_URI = "[OUTPUT_S3_URI]"
OUTPUT_KMS_KEY_ID = ""
# The job's storage volume in GB, shown in the approval summary (references/configuration.md). An instance
# type with local NVMe storage ignores it.
# TODO: derive this from the base model's unpacked size and the job's inputs, or settle the lookup, instead
# of a fixed default.
VOLUME_SIZE_GB = 100
# Agent: the job's only compute input. Paste the final prepared config compute selection produced
# (../../finetuning/references/compute-selection.md), as given (a dict, or its JSON text). A different
# instance type, count or training plan the customer asks for goes back through compute selection,
# never into this script. serverful_choice and instance_preferences below read its instance list
# (plan first).
# Paste the output of choose_compute.py (compute-selection.md step 3). Run it also when the customer
# names every instance, plan and quota. Never write this config by hand.
COMPUTE_CHOICE = "[COMPUTE_CHOICE]"
MAX_RUNTIME_SECONDS = 86400
USE_SPOT = False
MAX_WAIT_SECONDS = 172800
CHECKPOINT_S3_URI = ""
SUBNETS = []
SECURITY_GROUP_IDS = []
ENABLE_NETWORK_ISOLATION = False
ENABLE_INTER_CONTAINER_TRAFFIC_ENCRYPTION = False
HYPERPARAMETERS = {}
BASE_JOB_NAME = "[BASE_JOB_NAME]"
# Agent: set PROJECT_ID to the active SageMaker Project's ProjectId, else None, to
# associate the training job. See ../../projects/references/resource-association.md.
PROJECT_ID = None
# Agent: the project's domain and user-profile tags, as [{"key": ..., "value": ...}], so Resources and
# Notifications show the job. See ../overview.md "Tags on every job". [] when the project has none.
EXTRA_TAGS = []
# MLflow (../overview.md "BYOC jobs and MLflow"). None = the job logs to no MLflow run. Set to the
# project's MLflow app to create a run before the job starts and link the job to it through the
# SageMaker.Mlflow* hyperparameters. The job then launches with TrainingJob.create (Cell 5), because
# ModelTrainer with SourceCode fails on dotted hyperparameter names; the script comes from S3
# (SOURCE_S3_URI and ENTRY_SCRIPT) instead of SOURCE_DIR.
MLFLOW_APP_ARN = None
MLFLOW_EXPERIMENT_NAME = "[MLFLOW_EXPERIMENT_NAME]"
# Run tags the Experiments tab reads. RUN_TYPE: the technique in lowercase (for example "sft"), or
# "custom" for a job that is not a fine-tune. BASE_MODEL: the Hugging Face model ID the job starts
# from, or "custom" when it starts from none.
RUN_TYPE = "custom"
BASE_MODEL = "custom"
SOURCE_S3_URI = ""  # MLflow path only: the S3 prefix that holds ENTRY_SCRIPT (and REQUIREMENTS)
CONTAINER_ENTRYPOINT = []  # MLflow path only: an image's own entrypoint, when there is no script
CONTAINER_ARGUMENTS = []
# Run log (../../directory-management/overview.md, Run Log): one `job` entry at launch and one at the end.
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
WAIT_FOR_COMPLETION = False
WAIT_POLL_SECONDS = 60
WAIT_STARTUP_SLACK_SECONDS = 600


def unique_job_prefix(base_job_name):
    """Return a collision-resistant prefix with room for the SDK timestamp suffix."""
    normalized = re.sub(r"[^A-Za-z0-9-]", "-", base_job_name).strip("-") or "training"
    return f"{normalized[:20].rstrip('-')}-{uuid.uuid4().hex[:10]}"


def resolve_submitted_job(sm_client, job_prefix, timeout_seconds=60):
    """Resolve this submission through public SageMaker APIs only."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        summaries = sm_client.list_training_jobs(
            NameContains=job_prefix,
            SortBy="CreationTime",
            SortOrder="Descending",
            MaxResults=10,
        )["TrainingJobSummaries"]
        matches = [
            summary for summary in summaries if summary["TrainingJobName"].startswith(job_prefix)
        ]
        if len(matches) == 1:
            return sm_client.describe_training_job(
                TrainingJobName=matches[0]["TrainingJobName"]
            )
        if len(matches) > 1:
            raise RuntimeError(f"Multiple training jobs matched unique prefix {job_prefix!r}.")
        time.sleep(2)
    raise TimeoutError(f"Training job with prefix {job_prefix!r} was not visible within 60s.")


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


compute_choice = serverful_choice(COMPUTE_CHOICE)
if compute_choice is None:
    raise ValueError("This job runs on serverful instances: paste a prepared config whose path is serverful.")
preference_list = instance_preferences(compute_choice)
# Managed Spot takes one instance type, not a preference list: it runs on the config's single entry.
spot_entry = None
if USE_SPOT:
    entries = compute_choice["serverful"]["instance_preferences"]
    if len(entries) != 1 or entries[0].get("training_plan_arn"):
        raise ValueError("Managed Spot needs a compute choice with exactly one instance type and no training plan.")
    spot_entry = entries[0]


boto_session = boto3.Session(region_name=REGION or None)
if not boto_session.region_name:
    raise ValueError("Set REGION, or configure a default region for the session.")
sm_client = boto_session.client("sagemaker")
sm_session = Session(boto_session=boto_session, sagemaker_client=sm_client)
role = ROLE_ARN or get_execution_role()
job_prefix = unique_job_prefix(BASE_JOB_NAME)

# Checked before anything is created, so a configuration error leaves no RUNNING MLflow run behind.
if bool(TRAINING_IMAGE) == bool(ALGORITHM_NAME):
    raise ValueError("Provide exactly one of TRAINING_IMAGE or ALGORITHM_NAME.")
if USE_SPOT and not CHECKPOINT_S3_URI:
    raise ValueError("CHECKPOINT_S3_URI is required when USE_SPOT=True.")
if bool(SUBNETS) != bool(SECURITY_GROUP_IDS):
    raise ValueError("Provide SUBNETS and SECURITY_GROUP_IDS together, or leave both empty.")
if MLFLOW_APP_ARN:
    if ALGORITHM_NAME or SOURCE_DIR:
        raise ValueError("With MLFLOW_APP_ARN, use TRAINING_IMAGE and SOURCE_S3_URI (or the image's entrypoint).")
    if USE_SPOT or CHECKPOINT_S3_URI or SUBNETS or ENABLE_NETWORK_ISOLATION or ENABLE_INTER_CONTAINER_TRAFFIC_ENCRYPTION:
        # The MLflow path launches with TrainingJob.create and sets none of these; a job that needs them
        # runs without MLflow (MLFLOW_APP_ARN = None). Network isolation also keeps the job from the app.
        raise ValueError("This template has no validated workflow for Spot, checkpoints or VPC settings together with "
                         "MLFLOW_APP_ARN; run such a job without MLflow (MLFLOW_APP_ARN set to None).")
    if bool(SOURCE_S3_URI) != bool(ENTRY_SCRIPT):
        raise ValueError("Provide SOURCE_S3_URI and ENTRY_SCRIPT together, or leave both empty.")
    if SOURCE_S3_URI and (CONTAINER_ENTRYPOINT or CONTAINER_ARGUMENTS):
        # SOURCE_S3_URI runs the script through bash -c, which would read the arguments as its own.
        raise ValueError("CONTAINER_ENTRYPOINT and CONTAINER_ARGUMENTS cannot be used with SOURCE_S3_URI.")
    if not RUN_TYPE or not BASE_MODEL:
        raise ValueError("Set RUN_TYPE and BASE_MODEL; use \"custom\" when there is no technique or base model.")
else:
    if SOURCE_S3_URI or CONTAINER_ENTRYPOINT or CONTAINER_ARGUMENTS:
        # Only the MLflow path (Cell 5) reads them; Cell 4 would launch the image without the code.
        raise ValueError("SOURCE_S3_URI, CONTAINER_ENTRYPOINT and CONTAINER_ARGUMENTS need MLFLOW_APP_ARN; "
                         "without it, use SOURCE_DIR and ENTRY_SCRIPT.")
    if bool(SOURCE_DIR) != bool(ENTRY_SCRIPT):
        raise ValueError("Provide SOURCE_DIR and ENTRY_SCRIPT together, or leave both empty.")

job_tags = list(EXTRA_TAGS)
if PROJECT_ID is not None:
    job_tags.insert(0, {"key": "sagemaker:project-id", "value": PROJECT_ID})

# Cell 3: Create the MLflow run before the job starts (MLflow path only)
# The run-log writer, imported before anything is created, so a wrong RUN_LOG_WRITER_DIR fails first.
sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import record_job

run = experiment = None
if MLFLOW_APP_ARN:
    import mlflow

    mlflow.set_tracking_uri(MLFLOW_APP_ARN)
    experiment = mlflow.set_experiment(MLFLOW_EXPERIMENT_NAME)
    run_tags = {"run_type": RUN_TYPE, "base_model": BASE_MODEL}
    if PROJECT_ID is not None:
        run_tags["sagemaker:project-id"] = PROJECT_ID
    mlflow_client = mlflow.MlflowClient()
    run = mlflow_client.create_run(experiment.experiment_id, run_name=job_prefix, tags=run_tags)

# Cell 4: Launch with ModelTrainer (no MLflow)
if not MLFLOW_APP_ARN:
    if spot_entry:
        compute = Compute(
            instance_type=spot_entry["instance_type"],
            instance_count=spot_entry["instance_count"],
            volume_size_in_gb=VOLUME_SIZE_GB,
            enable_managed_spot_training=True,
        )
    else:
        compute = Compute(instance_preferences=preference_list, volume_size_in_gb=VOLUME_SIZE_GB)
    trainer_kwargs = {
        "compute": compute,
        "output_data_config": OutputDataConfig(
            s3_output_path=OUTPUT_S3_URI,
            kms_key_id=OUTPUT_KMS_KEY_ID or None,
        ),
        "stopping_condition": StoppingCondition(
            max_runtime_in_seconds=MAX_RUNTIME_SECONDS,
            max_wait_time_in_seconds=MAX_WAIT_SECONDS if USE_SPOT else None,
        ),
        "hyperparameters": HYPERPARAMETERS,
        "sagemaker_session": sm_session,
        "role": role,
        "base_job_name": job_prefix,
    }
    if job_tags:
        trainer_kwargs["tags"] = job_tags
    if TRAINING_IMAGE:
        trainer_kwargs["training_image"] = TRAINING_IMAGE
    else:
        trainer_kwargs["algorithm_name"] = ALGORITHM_NAME
    if SOURCE_DIR:
        trainer_kwargs["source_code"] = SourceCode(
            source_dir=SOURCE_DIR,
            entry_script=ENTRY_SCRIPT,
            requirements=REQUIREMENTS or None,
        )
    if CHECKPOINT_S3_URI:
        trainer_kwargs["checkpoint_config"] = CheckpointConfig(s3_uri=CHECKPOINT_S3_URI)
    if SUBNETS or ENABLE_NETWORK_ISOLATION or ENABLE_INTER_CONTAINER_TRAFFIC_ENCRYPTION:
        trainer_kwargs["networking"] = Networking(
            subnets=SUBNETS or None,
            security_group_ids=SECURITY_GROUP_IDS or None,
            enable_network_isolation=ENABLE_NETWORK_ISOLATION,
            enable_inter_container_traffic_encryption=ENABLE_INTER_CONTAINER_TRAFFIC_ENCRYPTION,
        )

    trainer = ModelTrainer(**trainer_kwargs)
    trainer.train(
        input_data_config=[InputData(channel_name="training", data_source=TRAINING_S3_URI)] if TRAINING_S3_URI else None,
        wait=False,
        logs=False,
    )
    try:
        details = resolve_submitted_job(sm_client, job_prefix)
    except (TimeoutError, RuntimeError):
        # The job was submitted, but its ARN is not known, and a launch entry needs one: say how to find
        # it (../overview.md, Run log), then raise the real error.
        print(f"The job was submitted but not found yet; find it with "
              f"aws sagemaker list-training-jobs --name-contains {job_prefix}")
        raise
    job_name = details["TrainingJobName"]
    job_arn = details["TrainingJobArn"]

# Cell 5: Launch with TrainingJob.create, linked to the MLflow run (MLflow path only)
if MLFLOW_APP_ARN:
    # Everything from here to the launch can raise, so it all runs under the guard that ends the run.
    try:
        from sagemaker.core.resources import TrainingJob
        from sagemaker.core.shapes import (
            AlgorithmSpecification,
            Channel,
            DataSource,
            ResourceConfig,
            S3DataSource,
        )
        from sagemaker.core.shapes import OutputDataConfig as JobOutputDataConfig
        from sagemaker.core.shapes import StoppingCondition as JobStoppingCondition

        job_name = job_prefix
        hyperparameters = {str(k): str(v) for k, v in HYPERPARAMETERS.items()}
        hyperparameters.update(
            {
                "SageMaker.MlflowResourceArn": MLFLOW_APP_ARN,
                "SageMaker.MlflowExperimentId": experiment.experiment_id,
                "SageMaker.MlflowExperimentName": MLFLOW_EXPERIMENT_NAME,
                "SageMaker.MlflowRunId": run.info.run_id,
                "SageMaker.MlflowRunName": job_name,
            }
        )
        # Spot is rejected with MLFLOW_APP_ARN above, so this path always sends the preference list.
        resource_config = ResourceConfig(instance_preferences=preference_list, volume_size_in_gb=VOLUME_SIZE_GB)

        def s3_channel(name, uri):
            return Channel(
                channel_name=name,
                data_source=DataSource(
                    s3_data_source=S3DataSource(
                        s3_data_type="S3Prefix", s3_uri=uri, s3_data_distribution_type="FullyReplicated"
                    )
                ),
            )

        input_channels = []
        entrypoint = list(CONTAINER_ENTRYPOINT)
        if SOURCE_S3_URI:
            input_channels.append(s3_channel("code", SOURCE_S3_URI))
            code_dir = "/opt/ml/input/data/code"
            run_script = f"python3 {shlex.quote(code_dir + '/' + ENTRY_SCRIPT)}"
            if REQUIREMENTS:
                run_script = f"pip install -q -r {shlex.quote(code_dir + '/' + REQUIREMENTS)} && {run_script}"
            entrypoint = ["/bin/bash", "-c", run_script]
        if TRAINING_S3_URI:
            input_channels.append(s3_channel("training", TRAINING_S3_URI))

        algorithm_kwargs = {"training_image": TRAINING_IMAGE, "training_input_mode": "File"}
        if entrypoint:
            algorithm_kwargs["container_entrypoint"] = entrypoint
        if CONTAINER_ARGUMENTS:
            algorithm_kwargs["container_arguments"] = CONTAINER_ARGUMENTS

        training_job = TrainingJob.create(
            training_job_name=job_name,
            role_arn=role,
            algorithm_specification=AlgorithmSpecification(**algorithm_kwargs),
            hyper_parameters=hyperparameters,
            environment={
                "MLFLOW_TRACKING_URI": MLFLOW_APP_ARN,
                "MLFLOW_EXPERIMENT_ID": experiment.experiment_id,
                "MLFLOW_RUN_ID": run.info.run_id,
            },
            output_data_config=JobOutputDataConfig(
                s3_output_path=OUTPUT_S3_URI, kms_key_id=OUTPUT_KMS_KEY_ID or None, compression_type="NONE"
            ),
            resource_config=resource_config,
            stopping_condition=JobStoppingCondition(max_runtime_in_seconds=MAX_RUNTIME_SECONDS),
            tags=job_tags or None,
            input_data_config=input_channels or None,
            session=boto_session,
            region=boto_session.region_name,
        )
    except Exception:
        # The job never started: end the pre-created run so no empty RUNNING run is left behind.
        mlflow_client.set_terminated(run.info.run_id, "FAILED")
        raise
    job_arn = training_job.training_job_arn
    print(f"MLflow run: {run.info.run_id} in {MLFLOW_APP_ARN}")

print(f"Training Job Name: {job_name}")
print(f"Training Job ARN:  {job_arn}")

# Cell 6: Record the launch and optionally wait
# Required: every job writes a launch entry and a result entry through the run-log writer.
record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="launched", arn=job_arn)

if WAIT_FOR_COMPLETION:
    configured_wait_seconds = MAX_WAIT_SECONDS if USE_SPOT else MAX_RUNTIME_SECONDS
    wait_budget_seconds = configured_wait_seconds + WAIT_STARTUP_SLACK_SECONDS
    max_attempts = max(
        1,
        (wait_budget_seconds + WAIT_POLL_SECONDS - 1) // WAIT_POLL_SECONDS + 1,
    )
    try:
        sm_client.get_waiter("training_job_completed_or_stopped").wait(
            TrainingJobName=job_name,
            WaiterConfig={"Delay": WAIT_POLL_SECONDS, "MaxAttempts": max_attempts},
        )
    except WaiterError:
        pass  # Resolve the real status and FailureReason below.
    details = sm_client.describe_training_job(TrainingJobName=job_name)
    status = details["TrainingJobStatus"]
    if run is not None:
        if status in ("Failed", "Stopped"):
            mlflow_client.set_terminated(run.info.run_id, "FAILED" if status == "Failed" else "KILLED")
        elif status == "Completed" and mlflow_client.get_run(run.info.run_id).info.status == "RUNNING":
            mlflow_client.set_terminated(run.info.run_id, "FINISHED")
    if status not in ("Completed", "Failed", "Stopped"):
        # The wait window ended first: the job and its MLflow run are still running. The launch entry
        # has no result entry yet, so the next status check records the result (../overview.md).
        raise RuntimeError(f"Training job {job_name} did not finish within the wait window (status {status}); "
                           "it is still running.")
    record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status=status.lower(), arn=job_arn)
    if status != "Completed":
        raise RuntimeError(
            f"Training job ended in {status}: {details.get('FailureReason', 'no failure reason returned')}"
        )
    print(f"Model artifacts: {details.get('ModelArtifacts', {}).get('S3ModelArtifacts', '')}")
