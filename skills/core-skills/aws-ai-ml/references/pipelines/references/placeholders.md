# Templates and placeholders

What each template in `../code_templates/` builds, what they share, and every `[TOKEN]` they use.

## Templates

- **`../code_templates/compose_pipeline.py`**: the user's own preparation container as a `ProcessingStep`, then a serverless fine-tune on the fixed prefix it wrote, ordered by `depends_on`. The fine-tune takes literals only, so it declares no parameters.
- **`../code_templates/condition_gate.py`** shows the gate: the user's own container writes a metric file, `JsonGet` reads one value, and a `ConditionStep` continues or stops at a `FailStep`. `wiring.md` § Gated branch and § Gating on the capability's evaluation cover the mechanics.
- **`../code_templates/promotion_gate.py`** fine-tunes on the user's dataset, scores with the user's own container, and gates promotion on that score. `wiring.md` § Fine-tune, score and gate is the walkthrough.

No template builds the sweep (`wiring.md` § Sweep, then evaluate, then select).

## Re-running a pipeline

A later run reuses the definition. Re-run, never re-author.

- **A later run on new inputs** is `Pipeline(name=PIPELINE_NAME, sagemaker_session=pipeline_session).start()`, with `parameters=...` when the pipeline declares parameters, on the same `PIPELINE_NAME` token or value the script used, never a new name. Do not send the definition again or re-confirm the role or account.
- **When the user says the pipeline exists,** give that line even if a lookup does not find the pipeline, because your session may point at another account. Do not ask for the name the earlier script set, and do not search the account for a different pipeline to start.
- **A fine-tune step reads no pipeline parameter.** New data reaches it through an upstream step that writes a fixed prefix (`step-catalog.md` § The per-run transform of a recurring pipeline). A new base model or new hyperparameters means calling `upsert` again with the same name, which updates that pipeline.

## What every template shares

Every template:

- `REGION` is set before the `sagemaker` imports, because `sagemaker.mlops` builds a boto3 client while being imported and raises `NoRegionError` without a region.
- Every workflow import comes from `wiring.md` § Import paths, and every producer module from `step-catalog.md` § The capturable-producer set.
- `PROJECT_TAGS` goes on `upsert` only, per `wiring.md` § Capture and wrap, rule 4.
- The DAG cell prints the steps and edges before `upsert`.
- The last cells link the execution to the project, per `lineage-association.md`. Then they wait with `delay=60, max_attempts=480`, because the default wait caps at 30 minutes and a training step would raise on a healthy run.
- In the gate templates `PIPELINE_PARAMETERS` lists every `Parameter` a step reads, such as the raw-batch prefix of a recurring retrain. The SDK does not collect them, and `CreatePipeline` rejects an undeclared one with `Unknown property reference [Parameters.<name>]`. It is empty when no step reads a parameter.
- In the gate templates a taken `FailStep` surfaces as Failed, so `wait()` raises on a gate miss. The cell catches `WaiterError` and reads the failed step names to tell a gate miss from a real failure. A gate miss raises `GateMissed`, a `RuntimeError` subclass, so the script exits non-zero and a caller can tell it from an upstream failure.
- The writer records the execution's launch after `start()` and its result in the watch cell: `completed`, `failed` with the failed step names, or `stopped`. An execution still running when the wait ends has no result entry yet.

## Placeholder rules

Fill every token the user gave a value for. A value the user did not give stays a named placeholder, such as `[ROLE_ARN]`, so a reply that carries the script carries all of it. The role, the images and the model package group come with the candidates the account has, per the offer rule below. Never fill one with a guessed default, and do not stop to ask for one. This covers an unstated image URI, an unstated scorer detail, and a file the user named that is not in the folder: a `compare.py` you cannot find becomes `[COMPARE_SCRIPT_S3_URI]`. The list below names the only tokens that take a value the user did not give, and `../overview.md` workflow step 6 names the replies that carry no script. A token keeps one meaning across templates and across turns. A later turn that acts on a resource an earlier script created, such as a re-run of the pipeline it upserted, names it exactly as that script did. Keep the token if the script left a token, and the value if it used one. The name is carried forward, never chosen again.

**Only these tokens take a value the user did not give.** Every other token comes from the user and otherwise stays a named placeholder. The script reply states each value filled this way, so the user can change it.

- **Names you choose, because they only label the script's own parts:** `[PIPELINE_NAME]` (a short kebab-case name for the task, such as `finetune-eval-gate`, or the earlier script's name on a later turn), `[PROCESSING_INPUT_NAME]`, `[PROCESSING_OUTPUT_NAME]` and `[METRIC_PROPERTY_FILE]` (handles inside the script, not paths the container reads or writes), and `[RUN_LOG_STEP]` (the plan step's name).
- **Fixed defaults:** `[RUN_LOG_ITERATION]` is `0` unless the plan names the iteration, and `[RUN_LOG_FIELDS]` is `{}` unless the user asks for extra fields.
- **Values you look up, never guess:** `[REGION]` (the environment set up per `sdk-getting-started`), `[ROLE_ARN]` (the project's config), `[PROJECT_ID]`, `[PROJECT_ARN]` and `[MLFLOW_APP_ARN]` (the active project, with the `""` cases in the rules below), `[PROJECT_DIR]` (the local project directory), `[RUN_LOG_WRITER_DIR]` (rule below) and the producer imports (rule below). A lookup that finds nothing leaves the token a named placeholder, except where a rule below says `""`.

**Offer candidates before the role, an image or the model package group stays a placeholder.** When the user gave no value and no lookup above finds one, list what the account has and let the user pick:

- `[ROLE_ARN]`: the role `../../sdk-getting-started/references/execution-role-setup.md` § Resolve detects. If it detects none, `aws iam list-roles --query "Roles[].[RoleName,Arn]"`, keeping the roles whose trust policy names `sagemaker.amazonaws.com`.
- An image URI token: list the repository's images per `../../processing-jobs/references/configuration.md` § Common values, which shows each digest (image rule below). With no repository named, `aws ecr describe-repositories --query "repositories[].repositoryName"` lists them first.
- `[MODEL_PACKAGE_GROUP]`: `aws sagemaker list-model-package-groups --query "ModelPackageGroupSummaryList[].ModelPackageGroupName"`.

Put the candidates beside the token in the reply that carries the script, and keep the placeholder in that script. Fill only the candidate the user picks, never one you chose. A token with no candidates, or whose listing fails, stays a named placeholder with no list. The offer holds no reply back: the script still goes out complete, per `../overview.md` workflow step 6.

The wait window (`delay=60, max_attempts=480`) and the `sagemaker:project-id` tag key are fixed in the templates and take no value.

**Check every value before it goes into the script, because it becomes Python source.** `[METRIC_THRESHOLD]` must parse as a `float`, `[RUN_LOG_ITERATION]` as an `int`, and `[ACCEPT_EULA]` is only the literal `True` or `False`. Write `[RUN_LOG_FIELDS]`, `[CONTENT_TYPES]` and `[RESPONSE_TYPES]` as the `repr()` of a dict or list you parsed from the user's answer, never as pasted text. A quoted token takes a value with no quote, backslash or newline in it. A value that fails its check goes back to the user as a question. Do not edit it into shape.

**The producer imports are import statements, not values.** `[PRODUCER_1_IMPORT]`, `[PRODUCER_2_IMPORT]`, `[PRODUCER_IMPORT]`, `[FINETUNE_TRAINER_IMPORT]` and `[SCORER_IMPORT]` each mark an example `from ... import ...` line in the template. Replace that whole line with the import statement for the producer the stage uses. Take the module from `step-catalog.md` § _The capturable-producer set_, not from the package layout, because a wrong class passes the SDK guard silently.

**The four metric identifiers are four different things.** `[METRIC_PROPERTY_FILE]` is the workflow handle. `[PROCESSING_OUTPUT_NAME]` is the output channel it attaches to. `[METRIC_FILE_PATH]` is the file inside that channel. `[METRIC_JSON_PATH]` is the JSONPath into that file's contents. Collapsing any two fails at author time or resolves to nothing at run time. `JsonGet`'s `property_file=` names the handle, which resolves only because the producing step declares the file in `property_files=`. `PropertyFile.output_name` must name a channel the step declares, so it reuses `[PROCESSING_OUTPUT_NAME]`. If the value is already on an upstream step's own properties, none of this applies (`wiring.md` § Gated branch).

**`[PROJECT_ID]` has no fallback value.** It is the `ProjectId` of the active project, as `../../projects/references/resource-association.md` defines it. `../overview.md` workflow step 8 says where it comes from and when it holds the script. The tag key has no placeholder: it is the literal `sagemaker:project-id`. With no active project, fill `[PROJECT_ID]` and `[PROJECT_ARN]` as `""`, never leave the tokens in place. A known id with an unknown ARN fills only the ARN as `""`: the pipeline is tagged and the lineage cell is skipped.

**`[MLFLOW_APP_ARN]` is the active project's MLflow app**, its `MlflowAppArn` (`../../projects/overview.md` § Cross-skill MLflow contract), which the fine-tune logs to. Use `""` only when there is none. With `""`, the SDK picks or creates an app at `upsert`. A created app is billed while it exists and outlives the pipeline, so `delete-pipeline` does not remove it. Tell the user this in the reply that carries the script.

**`[RUN_LOG_WRITER_DIR]` is this skill's own `directory-management/scripts` directory.** Confirm `run_log.py` is in it before you fill the token. The template appends it to `sys.path`, so it cannot shadow an installed module.

**Image URIs name an immutable image.** Use a digest (`@sha256:...`) or a tag the repository never moves, and tell the user they can turn on tag immutability for the repository (`aws ecr put-image-tag-mutability --repository-name <repo> --image-tag-mutability IMMUTABLE`); that change is theirs to make. A mutable tag such as `latest` lets a later push change what the pipeline runs.

## Encryption and network isolation

Every S3 output the steps write inherits the bucket's default encryption, which is SSE-S3 unless the bucket sets a KMS key. Set these only when the user's compliance rules require them: `volume_kms_key=` and `output_kms_key=` on `Processor`, `kms_key_id=` on the fine-tune trainers, and `network_config=NetworkConfig(enable_network_isolation=True)` on `Processor`, with `NetworkConfig` from `sagemaker.core.network`.

## Placeholder table

The Templates column names which templates use each token: `compose`, `condition` and `promotion` are the templates above, and `wiring.md snippet` or `step-catalog.md snippet` marks a token only a snippet in that file uses.

| Placeholder | Templates | Expected format and example |
|---|---|---|
| `[REGION]` | compose, condition, promotion | AWS region name, sets `AWS_DEFAULT_REGION`. The region the environment was set up for per [SDK setup](../../sdk-getting-started/references/sagemaker-python-sdk-setup.md). e.g. `us-west-2` |
| `[PIPELINE_NAME]` | compose, condition, promotion | Pipeline name. Reusing a name makes `upsert` update that pipeline instead of creating a new one. e.g. `churn-eval-and-gate` |
| `[ROLE_ARN]` | compose, condition, promotion | The user's SageMaker execution role ARN, passed explicitly to `upsert`. Use the value the project's config names. e.g. `arn:aws:iam::123456789012:role/service-role/AmazonSageMaker-ExecutionRole-20260101T000001` |
| `[PROJECT_ID]` | compose, condition, promotion | The active project's `ProjectId` and the pipeline's `upsert` tag value. See the rule above. e.g. `proj-abc123def456` |
| `[PROJECT_ARN]` | compose, condition, promotion | The active project's ARN, beside its `ProjectId` in the conversation (`../../projects/references/project-lifecycle.md`). The lineage cell needs it because the project's `Context` is keyed by ARN, not by id. e.g. `arn:aws:sagemaker:us-west-2:123456789012:project/churn-forecast` |
| `[BASE_MODEL]` | compose, promotion | The base model to fine-tune, as the trainer's `model=` takes it. e.g. `meta-textgeneration-llama-3-2-1b-instruct` |
| `[MODEL_PACKAGE_GROUP]` | compose, promotion | The model package group the training job files the new version under. Required on the serverless path. `wiring.md` § Upsert checks that it exists. e.g. `support-tone-models` |
| `[MLFLOW_APP_ARN]` | compose, promotion | The active project's `MlflowAppArn`, or `""`. See the rule above. e.g. `arn:aws:sagemaker:us-west-2:123456789012:mlflow-app/app-ABC123DEF456` |
| `[FINETUNE_OUTPUT_S3_URI]` | compose, promotion | S3 prefix the fine-tune job writes its model artifacts to. e.g. `s3://amzn-s3-demo-bucket/finetune-output/` |
| `[TRAINING_DATASET]` | compose, promotion | S3 URI of the training file `train(training_dataset=...)` reads. A literal. In `compose`, a file under `[PREPARED_DATA_S3_URI]`. e.g. `s3://amzn-s3-demo-bucket/prepared/train.jsonl` |
| `[INSTANCE_TYPE]` | compose, condition, promotion | An ML instance type for the preparation, measuring or scoring job. e.g. `ml.m5.xlarge` |
| `[PREPARE_IMAGE_URI]` | compose | ECR image URI for the user's preparation container. See the image rule above. e.g. `123456789012.dkr.ecr.us-west-2.amazonaws.com/my-prep@sha256:<digest>` |
| `[RAW_DATA_S3_URI]` | compose | S3 prefix the preparation step reads. e.g. `s3://amzn-s3-demo-bucket/raw/` |
| `[PREPARED_DATA_S3_URI]` | compose | Fixed S3 prefix the preparation step writes and the fine-tune reads. e.g. `s3://amzn-s3-demo-bucket/prepared/` |
| `[EVALUATE_IMAGE_URI]` | condition | ECR image URI for the container that measures the metric. See the image rule above. e.g. `123456789012.dkr.ecr.us-west-2.amazonaws.com/my-evaluator@sha256:<digest>` |
| `[INPUT_S3_URI]` | condition | S3 prefix the measuring step reads (`s3_data_type="S3Prefix"`). e.g. `s3://amzn-s3-demo-bucket/model-and-holdout/` |
| `[OUTPUT_S3_URI]` | condition | S3 prefix the measuring step writes. e.g. `s3://amzn-s3-demo-bucket/evaluation/` |
| `[SCORE_IMAGE_URI]` | promotion | ECR image URI for the user's scoring container. See the image rule above. e.g. `123456789012.dkr.ecr.us-west-2.amazonaws.com/my-scorer@sha256:<digest>` |
| `[SCORE_OUTPUT_S3_URI]` | promotion | S3 prefix the scoring job writes. e.g. `s3://amzn-s3-demo-bucket/scores/` |
| `[PROCESSING_INPUT_NAME]` | compose, condition, promotion | A channel **name**, not a path: the channel the preparation, measuring or scoring job reads. e.g. `model` |
| `[PROCESSING_OUTPUT_NAME]` | compose, condition, promotion | A channel **name**. `PropertyFile.output_name` looks this up, so every use must agree. e.g. `scores` |
| `[METRIC_PROPERTY_FILE]` | condition, promotion | `PropertyFile.name`, the workflow handle `JsonGet` references. e.g. `ScoreReport` |
| `[METRIC_FILE_PATH]` | condition, promotion | The file's path inside that output channel. e.g. `scores.json` |
| `[METRIC_JSON_PATH]` | condition, promotion | JSONPath **into** that file's contents, not the file itself. e.g. `metrics.win_rate.value` |
| `[METRIC_THRESHOLD]` | condition, promotion | The comparison value in the metric's own units, as a bare numeric literal, not a quoted string, so it compares against the number `JsonGet` resolves. e.g. `0.85` |
| `[PROJECT_DIR]` | compose, condition, promotion | The local project directory whose `run-log.jsonl` the writer appends to, per `../../directory-management/overview.md` § Run Log. e.g. `/work/projects/claims` |
| `[RUN_LOG_WRITER_DIR]` | compose, condition, promotion | This skill's own directory that holds `run_log.py`. See the rule above. e.g. `/opt/skills/aws-ai-ml/references/directory-management/scripts` |
| `[RUN_LOG_STEP]` | compose, condition, promotion | The plan step's name in kebab-case, per `../../directory-management/overview.md` § Run Log. e.g. `finetune-and-gate` |
| `[RUN_LOG_ITERATION]` | compose, condition, promotion | A bare integer, per `../../directory-management/overview.md` § Run Log. e.g. `0` |
| `[RUN_LOG_FIELDS]` | compose, condition, promotion | A bare dict literal of extra fields for the launch entry, `{}` for none. e.g. `{"pipeline": "churn-eval-and-gate"}` |
| `[PRODUCER_1_IMPORT]` | compose | An import statement for the preparation producer, module from `step-catalog.md`. e.g. `from sagemaker.core.processing import Processor` |
| `[PRODUCER_2_IMPORT]` | compose | An import statement for the fine-tune trainer, module from `step-catalog.md`. e.g. `from sagemaker.train.sft_trainer import SFTTrainer` |
| `[PRODUCER_IMPORT]` | condition | An import statement for the producer that runs the measuring job, module from `step-catalog.md`. e.g. `from sagemaker.core.processing import Processor` |
| `[FINETUNE_TRAINER_IMPORT]` | promotion | An import statement for one of the fine-tune trainers, module from `step-catalog.md`. e.g. `from sagemaker.train.sft_trainer import SFTTrainer` |
| `[SCORER_IMPORT]` | promotion | An import statement for the producer that runs the scoring job, module from `step-catalog.md`. e.g. `from sagemaker.core.processing import Processor` |
| `[INFERENCE_IMAGE_URI]` | step-catalog.md snippet | ECR image URI the registered model serves from. See the image rule above. e.g. `123456789012.dkr.ecr.us-west-2.amazonaws.com/my-inference@sha256:<digest>` |
| `[CONTENT_TYPES]` | step-catalog.md snippet | A bare list literal of the request MIME types the model accepts. e.g. `["application/json"]` |
| `[RESPONSE_TYPES]` | step-catalog.md snippet | A bare list literal of the response MIME types the model returns. e.g. `["application/json"]` |
| `[CRITERIA_ARN]` | wiring.md snippet | The evaluation criteria's hub-content JsonDoc ARN, from `../../model-evaluation/overview.md`. e.g. `arn:aws:sagemaker:us-west-2:123456789012:hub-content/my-hub/JsonDoc/support-criteria/1.0.0` |
| `[EVAL_DATASET_S3_URI]` | wiring.md snippet | S3 URI of the evaluation dataset, the same one the base-model evaluation uses. e.g. `s3://amzn-s3-demo-bucket/eval/holdout.jsonl` |
| `[EVAL_OUTPUT_S3_URI]` | wiring.md snippet | S3 prefix for this evaluation step only, with no trailing slash (`wiring.md` § Gating on the capability's evaluation). e.g. `s3://amzn-s3-demo-bucket/evaluation/candidate` |
| `[ACCEPT_EULA]` | wiring.md snippet | The bare literal `True` or `False`: the user's answer to the candidate model's license question (`wiring.md` § Capture and wrap). Never `True` before the user answers. e.g. `True` |
