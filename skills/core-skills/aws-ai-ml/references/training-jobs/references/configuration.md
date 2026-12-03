# Training Template Configuration

All templates support notebook and script mode. Notebook-only dependency lines are marked `# NOTEBOOK_ONLY`. Fill every bracketed placeholder before running.

## Common values

| Placeholder | Expected value | Example |
|---|---|---|
| `[PROJECT_DIR]` | Confirmed project root; also holds `run-log.jsonl` | `./fraud-training` |
| `[ROLE_ARN]` | SageMaker execution role ARN; leave empty only when `get_execution_role()` works | `arn:aws:iam::123456789012:role/SageMakerExecutionRole` |
| `[TRAINING_S3_URI]` | Same-region S3 prefix/object for the training channel | `s3://my-sagemaker-bucket/train/` |
| `[OUTPUT_S3_URI]` | S3 prefix for model artifacts | `s3://my-sagemaker-bucket/output/` |
| `[INSTANCE_TYPE]` | Recipe template: training instance type verified against quota | `ml.m5.4xlarge` |
| `[COMPUTE_CHOICE]` | Custom template: the job's only compute input, the final prepared config from compute selection (`../../finetuning/references/compute-selection.md`), pasted as given (a dict literal), including any instance change the customer asked for | `{"path": "serverful", "serverful": {...}}` |
| `[BASE_JOB_NAME]` | Human-readable job prefix; the template adds a UUID fragment | `fraud-xgboost` |
| `[RUN_LOG_WRITER_DIR]` | Absolute path of the run-log writer's directory (`directory-management/scripts`) | `/opt/skills/aws-ai-ml/references/directory-management/scripts` |
| `[RUN_LOG_STEP]` | Run-log step name; the plan's name for this job when a plan exists | `train-model` |
| `[RUN_LOG_ITERATION]` | Iteration number as a bare integer | `1` |

Optional verified settings shared by the templates:

- `EXTRA_TAGS`: the project's domain and user-profile tags, read from the project's tags (`../overview.md`, *Tags on every job*). Together with `PROJECT_ID` they tag every custom job.
- `OUTPUT_KMS_KEY_ID`: KMS key ID/ARN for output artifacts; execution role and caller need the corresponding permissions.
- `CHECKPOINT_S3_URI`: managed checkpoint destination. Required for the custom Spot example; optional for recipe/JumpStart when the selected algorithm supports checkpoints.
- `SUBNETS` and `SECURITY_GROUP_IDS`: provide both to place training containers in a VPC.
- `ENABLE_NETWORK_ISOLATION`: disables container network access; verify required downloads/endpoints remain available.
- `ENABLE_INTER_CONTAINER_TRAFFIC_ENCRYPTION`: enables encryption between distributed training containers and can affect throughput.

These are a bounded, SDK-verified subset rather than an attempt to expose every `CreateTrainingJob` field.

## Recipe template

| Placeholder | Expected value |
|---|---|
| `[RECIPE_NAME_OR_YAML]` | Published SageMaker recipe name or confirmed local YAML path |

Find published names and schemas in the [SageMaker HyperPod recipes catalog](https://github.com/aws/sagemaker-hyperpod-recipes/). `Compute.instance_type` is required. The base recipe plus `RECIPE_OVERRIDES` derives source/image/distributed/compute/hyperparameter settings; explicit networking/output/checkpoint/stopping inputs are applied by `ModelTrainer`. Review `trainer.get_resolved_recipe()` before approval.

`TRAINING_PLAN_ARN` is optional. Populate it only after verifying that the plan matches the requested compute and schedule. `INSTANCE_TYPE` is the required user-confirmed compute input. Leave `INSTANCE_COUNT` and `VOLUME_SIZE_GB` as `None` to preserve recipe/SDK defaults; populate them only when the user explicitly requests an override. Set `TRAINING_IMAGE_URI` only when the selected recipe/provider documentation requires it, using an exact supported tag or digest; recipe requirements may change. Recipe handling has no `accept_eula` parameter; confirm any recipe/provider license prerequisites conversationally.

## JumpStart template

| Placeholder | Expected value |
|---|---|
| `[JUMPSTART_MODEL_ID]` | Exact Hub model ID returned by `model-selection`/Hub discovery |

Pin `MODEL_VERSION` when reproducibility matters. Leave both compute override fields unset to use JumpStart defaults. Set either or both deliberately to override only those values; `OVERRIDE_INSTANCE_COUNT=None` avoids silently forcing a count of one. Set `ACCEPT_EULA=True` only after the user explicitly accepts the gated model license.

## Custom template

| Placeholder | Expected value |
|---|---|
| `[TRAINING_IMAGE_URI]` | Versioned or digest-pinned ECR training image URI; clear when using `ALGORITHM_NAME` |
| `[ALGORITHM_NAME]` | Marketplace algorithm name/ARN; set only when `TRAINING_IMAGE` is empty |
| `[SOURCE_DIR]` | Local/S3 source directory; may be empty for a self-contained image/algorithm |
| `[ENTRY_SCRIPT]` | Script path relative to source directory; required when source directory is set |
| `[REQUIREMENTS]` | Requirements path relative to source directory; optional |

`COMPUTE_CHOICE` is the only compute input. The template reads the instance preference list from the config, as given (plan first, each entry with its count). An instance type, count or training plan the customer asks for goes through compute selection again (`../../finetuning/references/compute-prepared-config.md`, Rules for the launching reference), never into the script. `USE_SPOT` runs on the config's single entry, so it needs a config with exactly one instance type and no training plan (compute selection with that one type requested); the template stops otherwise. Exactly one of `TRAINING_IMAGE` and `ALGORITHM_NAME` must be non-empty. `SOURCE_DIR` and `ENTRY_SCRIPT` must be provided together. Never silently substitute an unverified `latest` image tag.

`VOLUME_SIZE_GB` defaults to 100 GB. An instance type with local NVMe storage ignores it and uses the instance storage. On an instance type without local storage, the volume holds the input channels (File mode), a base model the script downloads, checkpoints and the model the job writes: raise it when they need more. For a Hub base model, its unpacked size is the total under its `HostingArtifactUri` (`aws s3 ls --recursive --summarize <uri>`); otherwise use the size the customer gives. Do not list or read the customer's data to size the volume.

### With MLflow

With `MLFLOW_APP_ARN` set, `code_templates/custom_training.py` creates the MLflow run first and launches the image with `TrainingJob.create` (Cell 5); `SOURCE_DIR` and `ALGORITHM_NAME` stay empty, and a script comes from `SOURCE_S3_URI`.

| Placeholder | Expected value |
|---|---|
| `[TRAINING_IMAGE_URI]` | Versioned or digest-pinned training image URI |
| `[MLFLOW_APP_ARN]` | ARN of the project's MLflow app; the tracking URI the customer's code sets |
| `[MLFLOW_EXPERIMENT_NAME]` | Experiment to create or reuse in that app |

Each entry's count is set per preference, so the job-level count is not sent. `RUN_TYPE` and `BASE_MODEL` are always set: the technique in lowercase and the Hugging Face model ID the job starts from, or `custom` for either when there is none (the default). The Experiments tab reads them from the run tags. For the customer's script on an AWS image, set `SOURCE_S3_URI` (the S3 prefix that holds it), `ENTRY_SCRIPT` (its file name there) and optionally `REQUIREMENTS` (a requirements file there); the template mounts the prefix as the `code` channel and runs the script from it. `TRAINING_S3_URI` optionally mounts training data as the `training` channel. `SOURCE_S3_URI` and `CONTAINER_ENTRYPOINT` are mutually exclusive. The script sets `MLFLOW_TRACKING_URI`, `MLFLOW_EXPERIMENT_ID` and `MLFLOW_RUN_ID` on the container and passes the five `SageMaker.Mlflow*` hyperparameters. Do not add `MlflowConfig`: the service rejects it unless the image is Nova.
