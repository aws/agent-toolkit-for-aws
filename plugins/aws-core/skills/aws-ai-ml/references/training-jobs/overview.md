# Training Jobs

Launch, monitor, and diagnose SageMaker training jobs with SageMaker Python SDK v3. This capability covers serverful recipes, zero-config JumpStart traditional ML, BYO source/container/algorithm jobs, and training-job debugging.

## When to use

**A job or weights the agent did not launch, in any status, comes first.** When the customer names a training
job they already ran (completed, failed, stopped or still running) or model weights in S3 and wants to
register, evaluate, deploy or otherwise use it, read `references/onboard-external-training-job.md`
before anything else and run its readiness check, even when the job failed. Only a request for why a
job failed is § Diagnose an existing job.

Use this capability when the customer asks to:

- fine-tune with a pre-built/custom recipe, reserved capacity/training plan, or distributed compute
- train XGBoost, LightGBM, CatBoost, sklearn, or another JumpStart traditional ML model
- run `train.py`, a custom ECR image, or a Marketplace algorithm on managed training compute
- diagnose a failed, stopped, or stuck SageMaker training job
- check whether the account's quota covers a training job (`references/training-quota.md`)

For ordinary managed serverless SFT/DPO/RLVR/RLAIF requests without those signals, use `finetuning`.

## Training surface decision

| Intended outcome | Use |
|---|---|
| Managed serverless SFT/DPO/RLVR/RLAIF with SageMaker's customization experience | `finetuning` and its `SFTTrainer`/technique-specific flow |
| A Hub serverful recipe (a Hub model and a technique) on the customer's instances | `finetuning`, serverful path (Decision flow step 3) |
| A HyperPod catalog recipe or local YAML that controls launcher/distribution/runtime on explicit training instances | This reference with `ModelTrainer.from_recipe` |
| Traditional ML from JumpStart, or BYO script/image/algorithm | This reference (BYO is serverful only: no serverless option) |

Both `SFTTrainer` and recipe training can accept a `Compute` object. The deciding factor is the requested workflow and artifact contract, not the presence of `Compute`: use `SFTTrainer` for the managed customization workflow and `ModelTrainer.from_recipe` when the customer explicitly needs a published/custom serverful recipe or its distributed runtime.

## Operating assumptions

| Area | Assumption |
|---|---|
| Runtime | Python supported by `sagemaker>=3.22.0,<4.0`; dependencies are installed by the generated template |
| Credentials | Ambient AWS credentials plus a SageMaker execution role; caller needs `sagemaker:CreateTrainingJob`, `sagemaker:DescribeTrainingJob`, `sagemaker:ListTrainingJobs`, S3/ECR access as applicable, and `iam:PassRole` |
| Storage | Small source/config files may be local under the project directory; datasets, checkpoints, recipes, and model artifacts use S3 |
| Region | Resolve from the current AWS session; verify model/recipe, compute, quota, image, and S3 resources in that region |
| Network | PyPI access is needed for installation; the job needs the AWS endpoints and any image/package endpoints its code uses |

## Decision flow

1. Check conversation and project files before asking for values.
2. **Choose compute first** for every BYO script, image or algorithm job (not recipe or JumpStart traditional ML jobs), even when the customer already named an instance or a training plan: follow `../finetuning/references/compute-selection.md` and read its prepared config (`compute_choice`). Paste the output of `../finetuning/scripts/choose_compute.py` (`../finetuning/references/compute-selection.md` step 3). Run it also when the customer names every instance, plan and quota. Never write this config by hand. It returns the serverless and serverful options with reasons, the `instance_preferences` list (training plan first), any `quota_notice`, and which is recommended. Do not re-run its checks here. When `explicit_compute.met` is true (the customer named the instance or said "my own instances" and it passed the checks), show no options screen and ask no compute pick: go straight to the job with that config and its approval summary. When it is false, say `explicit_compute.reason` before the options. A BYO script, image, or algorithm has no serverless option: compute selection returns serverful only, built from the instance the customer asks for plus their plans and quota.
3. Choose exactly one launch branch:
   - **Hub serverful recipe** (a recipe for a SageMaker Hub model and a technique, as `<Trainer>.list_serverful_recipes` lists it), including on an instance the customer names → `../finetuning/overview.md`, serverful path. Run compute selection first (`../finetuning/references/compute-selection.md`): it takes the named instance as `explicit_compute`. Do not use `recipe_training.py` for it: `ModelTrainer.from_recipe` resolves only HyperPod catalog recipes and local YAML.
   - **HyperPod catalog recipe or a local recipe YAML** → `code_templates/recipe_training.py`
   - **JumpStart traditional ML** → `code_templates/jumpstart_training.py`
   - **BYO source, image, or algorithm** → `code_templates/custom_training.py`, with `MLFLOW_APP_ARN` set when the job should log to the project's MLflow app (see *BYOC jobs and MLflow* below)
   - **Existing job failure/status** → `references/troubleshooting.md`
4. For JumpStart, hand off model discovery to `model-selection`; use the exact Hub model ID/version it returns. If direct CLI verification is needed, use `aws sagemaker list-hub-contents` and `aws sagemaker describe-hub-content`. Never invent IDs or silently select a different version.
5. For recipes, search the [SageMaker HyperPod recipes catalog](https://github.com/aws/sagemaker-hyperpod-recipes/) or use a customer-provided YAML. Inspect the selected schema and call `get_resolved_recipe()` before approval; never invent recipe names or override keys.
6. For custom jobs, require exactly one of a versioned/digest-pinned training image URI or an algorithm name/ARN.
7. A custom job with no MLflow is launched like any other; see *BYOC jobs without MLflow* for what to tell the customer.

## The customer's data

This skill never checks, reads or asks about the customer's data, for a training job and for the import of a job the agent did not launch. Ask no question about the longest row, sequence length in the data or row count; do not sample, `aws s3 cp`, `get-object` or download a dataset, a test set or a job's output; and do not list a job's output objects or their sizes. The one S3 call allowed before a launch checks that an input or the output prefix exists and is in the region (`aws s3api head-object`, or `aws s3api list-objects-v2 --max-keys 1`), with no listing of contents or sizes. The onboarding readiness script is the only reader of a job's output. Only compute selection's decision for a fine-tune where the customer has not named compute uses data facts, and it gets them from the customer or a `dataset-quality` job. The customer's own script (for example `train.py`) is code, not data, and may be read.

A customer may change a recipe's sequence length and pick instances that support it, so do not tell them the recipe's default is a fixed limit. Apply the change as a recipe override, check the overridden recipe with `get_resolved_recipe()`, and name any risk (memory on the chosen instance) instead of refusing. A job whose rows the service rejects at launch stops there and reports the rejection.

## Recipe configuration precedence

`ModelTrainer.from_recipe` loads the base recipe, applies `recipe_overrides`, and derives source code, image, distributed settings, compute details, and hyperparameters. The explicit `Compute` argument is required, but only `INSTANCE_TYPE` must be supplied by this template. Leave `INSTANCE_COUNT` and `VOLUME_SIZE_GB` as `None` to preserve the selected recipe/SDK defaults; set them only from confirmed customer inputs when an explicit override is required. `TRAINING_PLAN_ARN`, when set, is also an explicit compute override. Direct constructor inputs such as networking, stopping condition, output, checkpoint, role, and base job name are then applied to the trainer. Review `get_resolved_recipe()` output before launch so the customer can see the final merged configuration.

General published recipes may resolve their image. Nova and LLM fine-tuning recipe families require an explicit, verified `training_image`; use a supported, versioned URI from the selected recipe/provider documentation rather than `latest`. Verify the selected recipe's requirements because recipe contracts may change.

## Gather inputs

Use cascading fallback: conversation → project files → ask one unresolved question at a time.

| Input | Recipe | JumpStart | Custom |
|---|---:|---:|---:|
| Recipe name/YAML | Required | — | — |
| JumpStart model ID/version | — | Required | — |
| Training image or algorithm | Recipe-dependent | Resolved by config | Required |
| Source directory/entry script | Optional | Optional override | Optional |
| Training S3 URI | If recipe needs it | Required | Required if algorithm needs it |
| Instance type/count | Required | Optional override | From `COMPUTE_CHOICE` |
| Training plan ARN | Optional | Optional | From `COMPUTE_CHOICE` |
| Role and output S3 URI | Required | Required | Required |
| Hyperparameters/recipe overrides | Optional | Optional | Optional |
| Checkpoint, VPC, encryption | Optional, only when requested/required | Optional | Optional |
| Max runtime | Required spend bound | Required spend bound | Required spend bound |

A code-level `accept_eula` switch exists only on `JumpStartConfig`. Set it to `True` only after the customer explicitly accepts the gated model license. Recipe licenses and prerequisites are recipe/provider-specific; surface and confirm them before launch rather than claiming that an EULA flag is propagated by `from_recipe`.

## Preflight and confirmation

Before generating code or submitting a job:

1. Verify region, role trust, S3 region, and image/algorithm/recipe existence. Check that the S3 inputs and the output prefix exist and are in the region, as § The customer's data allows.
2. Quota for the requested compute comes from compute selection (`quota_notice` and the `instance_preferences` list). Show its notice as written, including the Service Quotas steps it gives, and stop before submitting when it says no listed type has quota. For a recipe or JumpStart traditional ML job, which compute selection does not cover, read `references/training-quota.md`, then do its steps. Its check reads the headroom of the requested instance type (the quota minus what the running jobs hold) and the account's training plans. Never submit a quota increase request, silently switch compute, or downsize without approval.
3. Validate optional checkpoint, VPC/security groups, output KMS key permissions, network isolation implications, and inter-container encryption only when selected.
4. Summarize model/recipe/image, input/output, the instance list (or type/count), training plan, the storage volume size (`VOLUME_SIZE_GB` for a custom job; the recipe's or SDK's default otherwise), max runtime, optional advanced settings, and wait behavior.
   The summary also gives the quota result of step 2.
5. Say the billing sentence in `../finetuning/references/compute-prepared-config.md` § Presenting serverful; that section says what else may be said about cost (no rate, total or estimate, and no cost line or row). The summary lists instance types and counts only.
6. Ask for explicit approval, saying what will run (the job and its instance list), that the job stops by itself at the maximum runtime and can be stopped earlier, and that the approval covers this configuration only. Stop until approved.
7. After approval, launch exactly what was approved. If a value changes (image, instance, output path, role, runtime), stop and ask again, or say the true reason before launching. For a BYO job, a different instance type, count or training plan goes through compute selection again (`../finetuning/references/compute-prepared-config.md`, rule 5 of Rules for the launching reference), and the new config replaces `COMPUTE_CHOICE`. Never launch a different image and attribute it to a rejection you did not see; a launch failure is read from the error the call returned.

## Generate and launch

1. Read `references/configuration.md` and the selected template. Fill the template instead of writing a launcher from scratch: it carries the tags, the run-log entries and the job lookup.
2. Write the customized output under the project directory in notebook or script mode. For a custom job, keep the template's two `record_job` calls from the run-log writer (one at launch, one when the job ends) in every script you write, including one written from scratch, and say in the reply that the job's launch and result are recorded in the project's run log.
3. Keep `WAIT_FOR_COMPLETION=False` unless the customer asks to block.
4. Templates create a collision-resistant job prefix, launch asynchronously, and resolve only that submission through public `ListTrainingJobs`/`DescribeTrainingJob` APIs. They do not use the SDK's private `_latest_training_job` state.
5. Every reply that launches the job or hands over its script ends with this sentence, word for word, also when it says how to run the script: "Follow it here (and in the Activity panel, in Studio); Studio notifies you when the job's state changes, and its MLflow run shows in the project's Experiments only if your code logs to it." For a job with no MLflow run, end the sentence after "changes". Leave out the Studio clause only when the job carries no domain and user-profile tags: the sentence is then "Follow it here; its MLflow run shows in the project's Experiments only if your code logs to it.", or "Follow it here." for a job with no MLflow run either. The *BYOC jobs and MLflow* notice, when it applies, comes before this sentence. Report the output location and the final metrics only after the job reaches `Completed`, then stop: registering, evaluating or deploying the output is a separate request. When the job has ended, say the billing sentence once and give `BillableTimeInSeconds` from `describe-training-job` with `ResourceConfig.SelectedInstanceCount`, as seconds and instances, with no rate, total or estimate; when the field is absent, say only the sentence. When a job has ended and the template did not wait for it (`WAIT_FOR_COMPLETION=False`), write its result entry to the run log with the run-log writer's command line (`kind=job`, the job's ARN, status `completed`, `failed` or `stopped`) before reporting.
6. To say where a launched job runs, follow `../finetuning/references/compute-prepared-config.md` § At launch.
7. When you hand over or launch a custom job with no MLflow, say in the same reply what *BYOC jobs without MLflow* lists.

## Tags on every job

Tag every serverful job with the project, domain and user-profile tags so Resources and Notifications show it:

1. `sagemaker:project-id` = the active ProjectId (`../projects/references/resource-association.md`).
2. `sagemaker:domain-arn` and `sagemaker:user-profile-arn`: read them from the project's own tags: `aws sagemaker describe-project --project-name <name> --region <region>` gives the project ARN, and `aws sagemaker list-tags --resource-arn <project-arn> --region <region>` lists its tags. Pass them with the project tag. Leave a tag out only when the project carries none.

Fill `EXTRA_TAGS` in the template with the domain and user-profile tags. Use the lowercase `key`/`value` shape on SDK typed objects and `Key`/`Value` on raw boto3, as the association reference describes. After launch, check the created job with `aws sagemaker describe-training-job --training-job-name <name> --region <region>` and `aws sagemaker list-tags --resource-arn <training-job-arn> --region <region>`.

## Capacity and quota at launch

Launch with the `instance_preferences` list exactly as compute selection prepared it. When the launch is rejected for quota, or the job ends with `InsufficientCapacityError`, follow `../finetuning/references/compute-prepared-config.md` § At launch. Request no quota or IAM change.

## BYOC jobs and MLflow

Which path a custom job takes when the project has an MLflow app:

- The customer says the image or code has no MLflow, or the job runs with network isolation (`ENABLE_NETWORK_ISOLATION`), so it cannot reach the app: follow *BYOC jobs without MLflow*.
- Otherwise, including when you cannot tell, follow this section: create the run and launch with the `SageMaker.Mlflow*` hyperparameters. Do not inspect the image to decide. Its labels, environment and build history do not show packages the code installs at run time, and a probe job costs a launch and still does not show whether the code logs to the run. Ask the customer only when they offer to say.
- The customer's script, when it is in S3, may be read to say what it logs. Reading it does not switch to the no-MLflow path: a script that never logs still gets its run. Say in the notice that the run will have no params or metrics unless the code logs to it. This allows reading a script, not inspecting an image.
- Unless the customer said they do not want MLflow, do not offer to launch without it: no "if you would rather not have a run" line, no offer to leave `MLFLOW_APP_ARN` unset or use a launcher without the link, and no option for it. Do not say whether the job or its run will or will not appear in Experiments, either way: the run exists and is linked, and whether the row shows is for the customer to check in Studio.

When you cannot tell, add one short notice to the launch confirmation: the run shows in Experiments only if the image has `mlflow` and `sagemaker-mlflow` (or the code installs them), the code logs to the run the skill created (`MLFLOW_RUN_ID`), and the job can reach the MLflow app. Do not say the run will appear in Experiments.

For the customer's own script on an AWS image, or their own image, the service rejects `MlflowConfig` on serverful jobs unless the image is Nova. It accepts the `SageMaker.Mlflow*` hyperparameters, which are how the job links to the run. The link to MLflow comes from the skill:

1. Get or create the experiment in the project's MLflow app, then create a run before the job starts. Tag the run `run_type` (the technique in lowercase, or `custom` for a job that is not a fine-tune), `base_model` (the Hugging Face model ID the job starts from, or `custom` when it starts from none) and `sagemaker:project-id`. The template sets these through `RUN_TYPE` and `BASE_MODEL` and refuses to run with either empty.
2. Pass `SageMaker.MlflowResourceArn`, `SageMaker.MlflowExperimentId`, `SageMaker.MlflowExperimentName`, `SageMaker.MlflowRunId` and `SageMaker.MlflowRunName` in the job's hyperparameters. SageMaker copies them onto the training trial component, which links the job to the run in Experiments.
3. Set the environment variables `MLFLOW_TRACKING_URI` (the app ARN), `MLFLOW_EXPERIMENT_ID` and `MLFLOW_RUN_ID` on the container.
4. Tell the customer what their code must do: install `mlflow` and `sagemaker-mlflow`, read `MLFLOW_RUN_ID` (or `SageMaker.MlflowRunId` from `/opt/ml/input/config/hyperparameters.json`), set the tracking URI to the app ARN, and log params and metrics to that run without starting a new one. It must ignore the extra `SageMaker.Mlflow*` hyperparameter keys (for example with a tolerant `argparse`) and write the model to `/opt/ml/model`. Logging the 1P metric names (`train/loss`, `val/loss`) gives the standard charts; other names appear in the fallback metrics view.

For the customer's script on an AWS image, set `MLFLOW_APP_ARN`, `SOURCE_S3_URI`, `ENTRY_SCRIPT` and optionally `REQUIREMENTS`: SageMaker copies the prefix into the container and the template runs the script from there. Do not write code that downloads the script inside the container.

The pre-created run must not stay RUNNING after a failed attempt. The template wraps the launch call in a `try`/`except` that ends the run as `FAILED` when the call fails; a launcher written in its place must keep that wrapper, because the customer cannot clean up a run the script left behind. The template also ends it, when it waits, as `FAILED` or `KILLED` when the job ends `Failed` or `Stopped`. Nothing wakes the agent when a job it launched without waiting ends, so say in the launch confirmation that the result is recorded when the customer asks for it or next writes about the project. At the start of any later turn in the project, and whenever the customer asks about a job, reconcile: for each `launched` job entry in the project's run log with no result entry, run `aws sagemaker describe-training-job`. When it has ended, write the result entry with the run-log writer and end its MLflow run: the run id and app are in the job's `SageMaker.MlflowRunId` and `SageMaker.MlflowResourceArn` hyperparameters, and the call is `MlflowClient().set_terminated(<run id>, "FINISHED")` for `Completed`, `"FAILED"` for `Failed`, `"KILLED"` for `Stopped`. Do this before reporting the job's result.

Building or changing the customer's image, and adding MLflow logging to their code, are the customer's work: state what the image and code need, and do not offer to build an image or set up logging for this or a later job.

Tell the customer the job links to a pre-created run and their code logs to it. Do not describe the job as needing "MLflow config".

A job launched with `ModelTrainer` and `SourceCode` fails on dotted hyperparameter names, because its drivers export each hyperparameter as a shell variable and `export` rejects the dots. Do not generate that combination. With `MLFLOW_APP_ARN` set, `code_templates/custom_training.py` launches with the lower-level `TrainingJob.create` (its Cell 5) for that reason; tell the customer why.

## BYOC jobs without MLflow

A job with no MLflow is launched with `code_templates/custom_training.py`, `MLFLOW_APP_ARN = None`, and the project tags, and it can be described like any other job (`aws sagemaker describe-training-job`: status, failure reason, output location, tags, and its CloudWatch logs). It has no MLflow run, and none can be created or linked for it afterwards. In the launch confirmation, tell the customer plainly that the job has no MLflow link, so it does not appear as a row in Experiments (the page shows an info alert) and has no metrics there. If they ask how a job gets Experiments and metrics, say only what the job's own image and code need: `mlflow` and `sagemaker-mlflow` in the image, code that logs to the run the skill creates at launch, and access to the project's MLflow app (*BYOC jobs and MLflow*).

## Run log

Write a `job` entry to the project run log when the job launches (`launched`) and again when it ends (`completed`, `failed` or `stopped`), with the same writer the fine-tuning templates use (`../directory-management/overview.md` § *Run Log*). The custom template does this from the `PROJECT_DIR`, `RUN_LOG_WRITER_DIR`, `RUN_LOG_STEP` and `RUN_LOG_ITERATION` placeholders. Set `RUN_LOG_WRITER_DIR` to the absolute path of `../directory-management/scripts/`. The entries are required, so the script does not skip them when a value is missing. Use the step name the plan gives this job when a plan exists. For a direct job with no plan the step is `train-model`, the same kebab-case verb-and-noun pattern the fine-tuning templates use (`fine-tune-model`), and the iteration is `1`. When the custom template stops with "The job was submitted but not found yet", find the job with the `aws sagemaker list-training-jobs --name-contains <prefix>` command it prints and write its `launched` entry with the run-log writer's command line before anything else.

## Jobs this skill did not launch

A job or weights from outside this conversation, to register, evaluate or deploy, whatever the job's status: read `references/onboard-external-training-job.md` and follow it before any evaluation or deployment. It checks what the job needs, registers the output, tags it and links its lineage and MLflow run, then hands the package to model-evaluation and model-deployment. Do not read the job's output yourself outside its check, and do not give the customer commands that stream, list or unpack the archive either. A failed, stopped or stuck job the customer wants diagnosed is § Diagnose an existing job.

## Diagnose an existing job

Read `references/troubleshooting.md`. Start with `DescribeTrainingJob`, then inspect only the job's CloudWatch stream and relevant metrics. Return the failure signature, root cause category, evidence, and concrete fix; state what was not checked.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the customer's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- HyperPod job submission and cluster lifecycle
- Autopilot/AutoML job creation
- distributed configuration that requires custom launcher code beyond a published recipe
- every optional `CreateTrainingJob` field; templates intentionally expose only verified checkpoint, VPC, output-KMS, network-isolation, and traffic-encryption settings

## References

- `code_templates/recipe_training.py` — serverful pre-built/custom recipe
- `code_templates/jumpstart_training.py` — JumpStart zero-config traditional ML
- `code_templates/custom_training.py` — BYO source/image/algorithm
- `references/onboard-external-training-job.md` — onboard a job or weights the agent did not launch: readiness check, register, tags, lineage, MLflow link (`scripts/onboard_external_training_job_check_readiness.py`, `scripts/onboard_external_training_job_register_output.py`, `scripts/onboard_external_training_job_link_run.py`)
- `references/configuration.md` — placeholder and branch configuration
- `references/troubleshooting.md` — status and failure classification
- `references/training-quota.md` — quota headroom before a job, and after a quota or capacity failure (`scripts/check_training_quota.py`)
- [SageMaker HyperPod recipes](https://github.com/aws/sagemaker-hyperpod-recipes/)
- [SageMaker Python SDK image URI utility](https://sagemaker.readthedocs.io/en/stable/api/utility/image_uris.html)
