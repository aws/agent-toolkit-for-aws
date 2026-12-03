# Serverful fine-tune, register and evaluate

The pipeline for a fine-tune the customer chose to run on serverful compute (`compute_choice.path` is `serverful`), with or without the evaluation after it. `../pipelines/references/wiring.md` § Deciding to compose sends it here. Compose it without asking: a serverful job registers nothing on its own, so train, register and link are three dependent stages even without an evaluation.

Chain: `train` (`TrainingStep`), `register` (`ModelStep`), `link` (`LineageStep`), then `evaluate` (`JobStep`) when an evaluation was asked for. `code_templates/serverful_pipeline.py` builds it.

## Prerequisites

- A prepared compute choice with `path: serverful`, saved as `references/compute-selection.md` says. Its recipe, `instance_preferences` (up to 5, plan-backed entry first) and `quota_notice` are the inputs. Run none of the eligibility checks here, and do not pick or reorder instances. Show instance types and counts in the DAG reply, and a plan-backed entry's training plan by name. Cost wording follows `references/compute-prepared-config.md` § Presenting serverful.
- The model package group exists before the first `upsert` (`../pipelines/references/wiring.md` § Upsert): the template creates it when it is missing, and looks up its `ModelGroup` context when `[GROUP_CONTEXT_ARN]` is `""`. Never tell the customer to create the group first.
- This pipeline covers SFT, DPO, RLVR and RLAIF with a builtin reward prompt. This reference has no validated workflow for a custom RLAIF judge prompt on serverful compute, or for `HyperPodCompute`: say so, and offer the serverless path.
- The job's execution role needs `bedrock:InvokeModel` on an RLAIF job's judge model.
- The template is a script and runs in script mode only: this reference has no validated workflow for notebook mode.

## Stages

- **Train.** The Finetune row with `compute=` set. Every hyperparameter is a literal, because a serverful trainer writes them into the recipe while the pipeline is built, and a pipeline variable raises `ValueError`. Output stays uncompressed (`disable_output_compression=True`, with `s3_output_path` set from `[OUTPUT_S3_URI]`; the SDK turns compression off only when the output path is set), because the register step points the package at the weights folder. Before upsert the script checks the train step's request and stops with a plain message when it would write a `model.tar.gz`.
- **Register.** The Register model row with `base_model=`: a `sagemaker.core.shapes.shapes.BaseModel` naming the Hub model, its version and the recipe. `ModelBuilder` takes the training step's `ModelArtifacts.S3ModelArtifacts` and needs no image. `register()` files the version as `Logged` and links the package to the training job. The technique and PEFT go in `customer_metadata_properties`, so the package records how it was trained.
- **Link.** The Lineage row: the group's `ModelGroup` context `ContributedTo` the training job's trial component (the job name plus `-aws-training-job`). Read the context ARN once, before `upsert`, and retry briefly, because a new group gets its context a few seconds after it is created:

  ```
  aws sagemaker list-contexts --source-uri <group-arn> --region <region> --query "ContextSummaries[?ContextType=='ModelGroup'].ContextArn"
  ```

  The client-side cell in `../pipelines/references/lineage-association.md` still runs after `start()`.
- **Evaluate** (when asked for). The Evaluate row on the registered version, after `register` and `link`. `model` names the base model.
- **Tags and the MLflow run.** Tag the pipeline at `upsert` with `sagemaker:project-id`, `sagemaker:domain-arn` and `sagemaker:user-profile-arn`, the tags every serverful launcher carries (`overview.md` Section 0). The pipeline's tags reach the training job, so the trainer takes no `tags=`. With no active project, leave all three out (`../pipelines/overview.md` workflow step 8). The template creates the MLflow run before it builds the pipeline (tagged `run_type` and `base_model`) and passes its id, because the SDK links a run but does not create one. The run id is a literal in the definition, so build a new definition for a run of its own.

## Close out

Run `scripts/finish_serverful_run.py` for every status check and at the end of the execution. Do not write your own version.

```
python3 scripts/finish_serverful_run.py --execution-arn <arn> \
    --mlflow-app-arn <app arn> --run-id <run id> --project-dir <project dir> --step <plan step> --iteration <n>
```

- **Status.** It prints the execution status, each step's status, the training job and its secondary status, and the instance. It writes nothing while the execution runs, and exits 3.
- **The instance.** Report the `Instance:` line (`references/compute-prepared-config.md` § At launch says how it is read). While none is assigned, say so.
- **Billing.** When the execution has ended, say the billing sentence once and give the `Billable time:` line the script prints, as read. Say nothing else about cost: no rate, total or estimate. When the script prints no `Billable time:` line, say only the sentence.
- **The result entry.** When the execution has ended, the same call appends one `job` entry to the run log (`completed`, `failed` or `stopped`), keyed by the execution ARN, the same ARN as the launch entry, with the fields `overview.md` § Run log, when the job ends names. A second call writes no second entry.
- **The package ARN tag.** A classic training job cannot carry `ModelPackageConfig`, so its `OutputModelPackageArn` stays empty, and the Experiments Result column reads the run's `model_package_arn` tag. On a `Succeeded` execution the script reads the package ARN from the `register` step and sets that tag. Tell the customer why. Skip `--mlflow-app-arn` and `--run-id` when no app was given. The script needs `mlflow`, `sagemaker-mlflow` and the `sagemaker-mlflow:*` permissions.
- Put the call in the reply that hands over the script, as the command to run once the execution has finished, with `--run-id` and `--mlflow-app-arn` filled in, and run it yourself when the customer asks you to check or finish. Never tell the customer to tag the run by hand (`MlflowClient().set_tag(...)` or `mlflow.set_tag`): the script sets `model_package_arn` and ends a run the job left RUNNING.
- **A failed or stopped execution.** With `--mlflow-app-arn` and `--run-id`, the script ends the run (FAILED, or KILLED for a stop) when the job never did, so it does not stay RUNNING.

## Failures

- **A failed `train` step ends the chain.** `register`, `link` and `evaluate` do not run. Say what failed. For a capacity or quota failure, follow `references/compute-prepared-config.md` § At launch: the one offer is a retry of the same prepared setup as a new execution. Do not suggest, list or ask about another instance type, a fallback type added to the list, a training plan, serverless or another Region, because the customer already chose this compute and the checks already ran. Only when the customer asks for an alternative, give it.
- **A failure after `train` succeeded** keeps the trained weights: register or score them directly (`../pipelines/references/wiring.md` § Capture and wrap, *Scoring a package that already exists*) instead of re-running the fine-tune.

## Tell the customer where results appear

When you report the execution ARN, add this line to the reply text, replacing `<group>` with the model package group name: "You can follow progress in the chat and the Activity panel, and you'll get a notification when the training job finishes; the run will appear in the Experiments tab and the registered model in the model package group `<group>`." Omit the notification clause when the pipeline carries neither the domain nor the user-profile tag, and say the notification needs them. The notification covers the training job only.

Cost wording for this pipeline, including when the execution stops or fails, is only the billing sentence in `references/compute-prepared-config.md` § Presenting serverful.

The pipeline ends after the evaluation, or after `link` when none was asked for. The customer approves the registered version after the run.

## Placeholders

`code_templates/serverful_pipeline.py`:

| Placeholder | Value | Example |
|---|---|---|
| `[REGION]` | REGION | `us-west-2` |
| `[TRAINER_MODULE]`, `[TRAINER_CLASS]` | `sft_trainer` / `SFTTrainer`, `dpo_trainer` / `DPOTrainer`, `rlvr_trainer` / `RLVRTrainer`, `rlaif_trainer` / `RLAIFTrainer` | `sft_trainer`, `SFTTrainer` |
| `[TRAINER_EXTRA_KWARGS]` | the technique's own trainer arguments as a dict literal: `{}` for SFT and DPO; `{"custom_reward_function": <evaluator ARN>}` for RLVR; `{"reward_model_id": <judge model ID>, "reward_prompt": <builtin prompt name>}` for RLAIF | `{}` |
| `[PIPELINE_NAME]` | a new pipeline name | `ds15b-sft-serverful` |
| `[ROLE_ARN]` | the execution role | `arn:aws:iam::111122223333:role/SageMakerRole` |
| `[BASE_MODEL_ID]`, `[HUB_CONTENT_VERSION]` | the Hub model name and its version | `deepseek-llm-r1-distill-qwen-1-5b`, `3.10.0` |
| `[TECHNIQUE]`, `[PEFT]`, `[TRAINING_TYPE]` | `SFT`/`DPO`/`RLVR`/`RLAIF`; `LORA`/`FULLRANK` (the package metadata value, as the onboarding register script writes it); the `TrainingType` member (`LORA` or `FULL`) | `SFT`, `LORA`, `LORA` |
| `[MODEL_PACKAGE_GROUP]` | the group the package is filed in | `ds15b-sft-p-1a2b3c4d5e6f` |
| `[TRAIN_S3_URI]`, `[VALIDATION_S3_URI]` | the training data as a quoted URI; the validation data as a quoted URI, or `None` unquoted when absent (the template writes `[VALIDATION_S3_URI]` without quotes) | `s3://bucket/data/train.jsonl` |
| `[OUTPUT_S3_URI]` | the S3 folder the job writes the trained weights to, uncompressed; default `s3://<project bucket>/<project>/training-output/` | `s3://bucket/support-bot/training-output/` |
| `[COMPUTE_CHOICE]` | the prepared config compute selection produced (`references/compute-selection.md`), pasted as given as a dict literal; the template's serverful helpers read the instance list, recipe and length ceiling from it. Never leave it a placeholder. When the customer gives the instance list themselves, still run `scripts/choose_compute.py` with their figures (`references/compute-selection.md` step 3) and paste its config. Do not write `TRAINING_PLAN_ARN`, `INSTANCE_TYPE`, `INSTANCE_PREFERENCES` or a `Compute(...)` of your own, and reference no variable inside the literal | `{"path": "serverful", "serverful": {"recipe": "verl-sft-...", "instance_preferences": [...]}}` |
| `[HYPERPARAMETERS]` | the values in the approved summary as a dict literal; `{}` for the recipe's own | `{"max_epochs": 3}` |
| `[GROUP_CONTEXT_ARN]` | the group's `ModelGroup` context (§ Stages, Link); `""` for the script to look it up after it creates the group | `arn:aws:sagemaker:us-west-2:111122223333:context/ds15b-sft-...` |
| `[ACCOUNT_ID]` | the account | `111122223333` |
| `[EVALUATE]` | `True` when an evaluation was asked for, else `False` | `True` |
| `[CRITERIA_ARN]`, `[EVAL_DATASET_S3_URI]`, `[EVAL_OUTPUT_S3_URI]` | from model-evaluation; `""` when `EVALUATE` is `False` | |
| `[ACCEPT_EULA]` | `True` only after the customer accepts the model's license | `False` |
| `[MLFLOW_APP_ARN]` | the project's MLflow app as a quoted ARN, or `None` unquoted when none (the template writes it without quotes) | `arn:aws:sagemaker:us-west-2:111122223333:mlflow-app/app-...` |
| `[PROJECT_TAGS]` | the three tags above as `[{"Key": ..., "Value": ...}]`; `[]` with no project | |
| `[PROJECT_DIR]`, `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]`, `[RUN_LOG_FIELDS]` | the run-log placeholders (`../directory-management/overview.md`, Run Log) | |
