# Step Catalog

For the operation the user asked for: is there a pipeline step, what wraps it, and what it hands downstream. Which method to call and what has to be true first belongs to each capability's own reference. This catalog mirrors the producer call, and the capability reference is authoritative.

Service reference for step types and step properties: https://docs.aws.amazon.com/sagemaker/latest/dg/build-and-manage-steps.html. Rows resolve against the installed SDK the probe reads (`../overview.md` workflow step 4). Where a row and the installed SDK disagree, the SDK is right. Probe it and treat the row as stale. `wiring.md` § Import paths lists the module each workflow class comes from.

## The capture-and-wrap sequence

Every Table 1 row is authored by the sequence in `wiring.md` § Capture and wrap. If the method cannot be called under a `PipelineSession`, the step has no producer and the stage is a missing capability.

## Table 1: capability steps

No readiness is recorded here. A row composes when its probe passes (`../overview.md` workflow step 4). A passing probe does not lift a row marked "No validated workflow here", which follows `../overview.md` § Out of Scope. A failed probe takes the decline contract in `deferred-steps.md`.

| Operation                                     | Producer call                                                                                                                                                                                                               | Step class                          | Properties shape                                                                                   | Retry                                  | Cache           |
| --------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------- | -------------------------------------------------------------------------------------------------- | -------------------------------------- | --------------- |
| Base / custom training                        | `ModelTrainer.train()` on the user's own image, with `compute=Compute(...)`                                                                                                                                                 | `TrainingStep`                      | `DescribeTrainingJobResponse`                                                                      | **yes**                                | yes             |
| Finetune (SFT / DPO / RLVR / RLAIF)           | `SFTTrainer`, `DPOTrainer`, `RLVRTrainer` and `RLAIFTrainer` `.train()`: serverless with `compute` unset, or serverful with `compute=` from a prepared compute choice (`../../finetuning/references/serverful-pipeline.md`) | `TrainingStep`                      | `DescribeTrainingJobResponse`                                                                      | **yes**                                | yes             |
| Batch transform                               | `Transformer.transform()`                                                                                                                                                                                                   | `TransformStep`                     | `DescribeTransformJobResponse`                                                                     | **yes**                                | yes             |
| Hyperparameter tuning                         | `HyperparameterTuner.tune()` from `sagemaker.train.tuner`. No validated workflow here                                                                                                                                       | `TuningStep`                        | `DescribeHyperParameterTuningJobResponse` and `ListTrainingJobsForHyperParameterTuningJobResponse` | **yes**                                | yes             |
| Generic processing                            | `Processor.run()`                                                                                                                                                                                                           | `ProcessingStep`                    | `DescribeProcessingJobResponse`                                                                    | **yes**                                | yes             |
| Register model                                | `ModelBuilder.register()`                                                                                                                                                                                                   | `ModelStep` (type `REGISTER_MODEL`) | `DescribeModelPackageOutput`                                                                       | **yes**, with `StepRetryPolicy`        | no              |
| Create model                                  | `ModelBuilder.build()`                                                                                                                                                                                                      | `ModelStep` (type `CREATE_MODEL`)   | `DescribeModelOutput`                                                                              | same as above                          | no              |
| Endpoint config, **boundary**                 | `PipelineSession.create_endpoint_config()`                                                                                                                                                                                  | `EndpointConfigStep`                | `DescribeEndpointConfigOutput`                                                                     | **yes**                                | yes             |
| Endpoint (create **or** update), **boundary** | `PipelineSession.create_endpoint()`                                                                                                                                                                                         | `EndpointStep`                      | `DescribeEndpointOutput`                                                                           | **no**                                 | yes             |
| Inference component, **boundary**             | `PipelineSession.create_inference_component()`                                                                                                                                                                              | `InferenceComponentStep`            | `DescribeInferenceComponentOutput`                                                                 | **no**                                 | **no**          |
| Lineage entity / association                  | `Action.create()`, `Artifact.create()`, `Context.create()` from `sagemaker.core.lineage`                                                                                                                                    | `LineageStep` (type `LINEAGE`)      | `ActionArns['<name>']`, `ArtifactArns['<name>']`, `ContextArns['<name>']`, `Associations`          | **no**                                 | **no**          |
| Data preparation                              | `DataPreparer(...)` methods with a `DatasetJobConfig`. No validated workflow here                                                                                                                                           | `JobStep`                           | `DescribeJobResponse`                                                                              | **yes**, `SageMakerJobStepRetryPolicy` | yes             |
| Evaluate                                      | `GenAIEvaluator(...).evaluate()`                                                                                                                                                                                            | `JobStep`                           | `DescribeJobResponse`                                                                              | **yes**, `SageMakerJobStepRetryPolicy` | yes, via `tags` |
| AgentRFT                                      | `MultiTurnRLTrainer.train()` from `sagemaker.train.multi_turn_rl_trainer`. No validated workflow here                                                                                                                       | `JobStep`                           | `DescribeJobResponse`                                                                              | **yes**, `SageMakerJobStepRetryPolicy` | yes             |

### Table 1 row notes

**Boundary rows.** Deployment is past the pipeline's last automated act (`../overview.md` § Out of Scope). Compose up to registration and hand the rest to `../../model-deployment/overview.md`. Never compose these rows.

**Retry column.** `EndpointConfigStep` extends `ConfigurableRetryStep`. `EndpointStep`, `InferenceComponentStep` and `LineageStep` extend plain `Step` and have no per-step retry. On both `ModelStep` rows, `SageMakerJobStepRetryPolicy` raises.

**Finetune.** The four trainers are `SFTTrainer`, `DPOTrainer`, `RLVRTrainer` and `RLAIFTrainer`, in `sagemaker.train.sft_trainer`, `.dpo_trainer`, `.rlvr_trainer` and `.rlaif_trainer`. All four subclass `BaseTrainer` and expose `train()`, so one row covers them. Probe the class the request names, because readiness is per producer.

- Construct the trainer with `model_package_group=`. With `compute` unset, `__init__` raises _"model_package_group is required for serverless training (when compute is not set)"_ unless `model` is itself a `ModelPackage`, and the training job files the version into that group.
- `SFTTrainer`, `DPOTrainer`, `RLVRTrainer` and `RLAIFTrainer` also accept `compute=` (a `TrainingJobCompute`, from `sagemaker.train` as `Compute`), which makes the group optional. That is the serverful case of the Finetune row above. The trainer runs `ModelTrainer.from_recipe` on a classic training job, which registers no model package and accepts no `ModelPackageConfig` (`../../finetuning/overview.md` § 0). So a serverful fine-tune is always followed by a register step (§ Registering a model that a non-serverless-fine-tune step produced). Under a `PipelineSession` its `train()` returns step arguments. `HyperPodCompute` has no validated workflow here. None of the four takes `instance_type` or `instance_count`: the instance goes in `Compute`.
- The base model reaches them as `model=`, which takes a model name string, a model package ARN or a `ModelPackage`. A catalog or hub model name is that string. It does not select another fine-tuning class, and there is none to fall back on. A fine-tune these four trainers cannot run is a missing capability.
- The call the `TrainingStep` wraps is `train()`. These trainers have no `fit()`.

**Register and create model.** `ModelStep` takes `step_args` only from `ModelBuilder.build()` or `ModelBuilder.register()`. `ModelStep` can append a model-repack training step (`../overview.md` invariant 4).

**Lineage.** Each entity is created with a `PipelineSession` and passed to the step's `actions`, `artifacts` or `contexts`. A `PipelineSession` captures entity creation into the step instead of running it, without `@runnable_by_pipeline`, so for this row run `../scripts/probe_producer.py` with `LineageStep` as its only argument to probe the step class. `LineageStep` is in `sagemaker.mlops.workflow.lineage_step`. Declare associations as `LineageAssociation` objects. A name and type reference resolves only against entities the same step creates. The property maps are keyed by entity name. This row does not link a pipeline execution to its project. That is `lineage-association.md`.

**`JobStep` rows** (Data preparation, Evaluate, AgentRFT). `DataPreparer`, `GenAIEvaluator` and `MultiTurnRLTrainer` capture a `CreateJob` request, which is why a `JobStep` wraps them. These are the only rows whose probe checks a `StepTypeEnum` member as well as the producer. `JobStep` and the `JOB` member are in `sagemaker.mlops.workflow`, and you probe for both rather than assuming either. The whole job configuration is one JSON string. Reach a value as `step.properties.JobConfigDocument.<Field>`, not through a `PropertyFile`, because `JobStep` has no `property_files` parameter.

**Data preparation.**

- Capture is lazy. Under a `PipelineSession`, each `DataPreparer` method returns deferred step arguments, and the body runs when the definition is rendered. That is when the config is validated and when the service calls below happen.
- `DatasetJobConfig` declares only `job_category`, `schema_version` and `sagemaker_session`. Every other keyword, such as `OutputDataConfig`, is validated when the producer runs, against a model built from the published schema. The accepted field set is discovered at runtime with `DatasetJobConfig.print_schema(...)`.
- The config holds literals only. A `ParameterString` or an upstream step property on a string-typed field raises `ValidationError` at definition render.
- Rendering the definition calls `ListJobSchemaVersions` once, which raises when the category has no published schema in that region. Setting `RoleArn` and `OutputDataConfig` explicitly avoids a further `iam:GetRole` and two S3 calls.
- This row is not the per-run transform of a recurring pipeline, because the batch cannot be a parameter. See § The per-run transform of a recurring pipeline.

**Evaluate.**

- One `CreateJob` with `JobCategory="GenAIEvaluation"` serves every evaluation type: LLM-as-Judge, Custom Scorer and Benchmark. Take the type and its criteria from `../../model-evaluation/overview.md`. Use only `GenAIEvaluator`. Do not use the other evaluator classes in `sagemaker.train.evaluate`.
- The candidate is `inference_provider` plus one identity form. A fine-tune step's output is `inference_provider="SAGEMAKER"` with `input_model_package_arn=train_step.properties.OutputModelPackageArn` and `model` naming the base model it was fine-tuned from. Set the provider explicitly. It defaults to `BEDROCK`, which raises if either ARN is passed.
- A version a register step filed is `input_model_package_arn=register_step.properties.ModelPackageArn`. `model` is still required, and names the base model the training started from.
- `input_model_package_arn` takes the step property directly, or a literal ARN.
- Also pass `depends_on=` with the step whose property it reads (`train_step` or `register_step`). This is the one step where `depends_on` sits beside a property reference.
- `evaluation_criteria` (a hub-content JsonDoc ARN), `dataset`, `s3_output_path` and `accept_eula` are required. `accept_eula` follows `wiring.md` § Capture and wrap.
- Give every evaluation step its own `s3_output_path`, named for what it scores. See `wiring.md` § Gating on the capability's evaluation.
- `tags` is forwarded as `Tags` on the captured request, which is how the project tag reaches the job.
- The scores are a file, not a step property. Read them per `wiring.md` § Gating on the capability's evaluation.
- The evaluation criteria's bar may not be readable. See `wiring.md` § Gated branch for the fallback.

### The capturable-producer set

Capture requires `@runnable_by_pipeline` on the producer method. A module can be listed here without carrying the decorator in the installed SDK, so the probe decides, not this table.

| Producer                                               | Module                                     | Capturable method                                                                                                                                          |
| ------------------------------------------------------ | ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `SFTTrainer`                                           | `sagemaker.train.sft_trainer`              | `train()`                                                                                                                                                  |
| `DPOTrainer`                                           | `sagemaker.train.dpo_trainer`              | `train()`                                                                                                                                                  |
| `RLVRTrainer`                                          | `sagemaker.train.rlvr_trainer`             | `train()`                                                                                                                                                  |
| `RLAIFTrainer`                                         | `sagemaker.train.rlaif_trainer`            | `train()`                                                                                                                                                  |
| `ModelTrainer`                                         | `sagemaker.train.model_trainer`            | `train()`                                                                                                                                                  |
| `HyperparameterTuner`                                  | `sagemaker.train.tuner`                    | `tune()`                                                                                                                                                   |
| `MultiTurnRLTrainer`                                   | `sagemaker.train.multi_turn_rl_trainer`    | `train()`                                                                                                                                                  |
| `ModelBuilder`                                         | `sagemaker.serve.model_builder`            | `build()`, `register()`                                                                                                                                    |
| `Transformer`                                          | `sagemaker.core.transformer`               | `transform()`                                                                                                                                              |
| `Processor` / `ScriptProcessor` / `FrameworkProcessor` | `sagemaker.core.processing`                | `run()`                                                                                                                                                    |
| `DataPreparer`                                         | `sagemaker.ai_registry`                    | `generate()`, `evaluate()`, `transform()`, `analyze()`. They delegate capture to an internal method, so probe this row with `JobStep` as the only argument |
| `GenAIEvaluator`                                       | `sagemaker.train.evaluate.genai_evaluator` | `evaluate()`                                                                                                                                               |
| `PySparkProcessor` / `SparkJarProcessor`               | `sagemaker.core.spark.processing`          | `run()`                                                                                                                                                    |

### Registering a model that a non-serverless-fine-tune step produced

A serverless fine-tune trainer registers on its own through `model_package_group=`, so a pipeline whose training stage is a serverless fine-tune trainer needs **no** register step and must not grow one. `../code_templates/compose_pipeline.py` and `../code_templates/promotion_gate.py` are on that path.

A training stage that is not a serverless fine-tune trainer files nothing, so registration is a step you author with the Register model row. That covers the Base / custom training row, one of Table 2's own-work steps, and the serverful fine-tune row. For the serverful fine-tune the register call also takes `base_model=` (a `sagemaker.core.shapes.shapes.BaseModel`), which files the weights folder as a `Logged` package with no serving image, and it names the group. The call and its lineage link are in `../../finetuning/code_templates/serverful_pipeline.py` (`../../finetuning/references/serverful-pipeline.md`).

For a stage that serves an image, import `ModelStep` from `sagemaker.mlops.workflow.model_step` and `ModelBuilder` from `sagemaker.serve.model_builder`, and build `ModelBuilder` with `sagemaker_session=pipeline_session`. `s3_model_data_url` is the upstream step's property, which makes the train to register edge. Do not pass the property as `model_path`, because `register()` then drops it and the version is registered with no model data. `register()` also needs `content_types` and `response_types`. These lines extend whichever template the script started from. `PROJECT_TAGS` is the template's own line, which adds the project tag only when the user named a project:

```python
PROJECT_TAGS = ([{"Key": "sagemaker:project-id", "Value": PROJECT_ID}] if PROJECT_ID and not PROJECT_ID.startswith("[") else []) + [{"Key": "created-by", "Value": "sagemaker-agent-skill"}]
builder = ModelBuilder(s3_model_data_url=train_step.properties.ModelArtifacts.S3ModelArtifacts, image_uri=INFERENCE_IMAGE_URI, role_arn=ROLE_ARN, sagemaker_session=pipeline_session)
register_step = ModelStep(name="register", step_args=builder.register(model_package_group_name=MODEL_PACKAGE_GROUP, content_types=CONTENT_TYPES, response_types=RESPONSE_TYPES))
pipeline = Pipeline(name=PIPELINE_NAME, steps=[train_step, register_step], sagemaker_session=pipeline_session)
pipeline.upsert(role_arn=ROLE_ARN, tags=PROJECT_TAGS)
```

A registration whose arguments are assembled by hand, or a hand-built `create_pipeline` definition with a registration dict in its `Steps`, breaches invariant 1.

**A registered version carries no tags. The group does.** SageMaker rejects tag operations on a model package version. Only a group the run creates gets the pipeline's tags. An existing group, including one a fine-tune trainer files into, keeps its own tags. Keep the `upsert` tag, and do not call the registered model project-attributed until the group carries the tag. See [View and Manage Model Group and Model Version Tags](https://docs.aws.amazon.com/sagemaker/latest/dg/model-registry-tags.html), § _To assign or tag model groups to a project_.

**Read the group's tags before writing one.** `add-tags` overwrites the key, and the group holds every version in it. If the project tag is absent, give the `add-tags` command below in the reply, and say the group is shared by every version in it, so the user runs it only once they agree. If it is this project's id, do nothing. If it is another project's id, do not overwrite it. Tell the user and ask which project should own the group.

```bash
aws sagemaker list-tags --resource-arn arn:aws:sagemaker:<region>:<account>:model-package-group/<group-name>
aws sagemaker add-tags --resource-arn arn:aws:sagemaker:<region>:<account>:model-package-group/<group-name> --tags Key=sagemaker:project-id,Value=<project-id>
```

When the user has asked for the script, that reply carries the whole script through the `upsert` line, followed by the group-tagging command when the group lacks the tag.

## Table 2: control-flow and generic steps

Every step class in `sagemaker.mlops.workflow` that a script constructs has a row in Table 1 or here.

| Construct                  | Import                                                                                         | Kind                                                              |
| -------------------------- | ---------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| Gate                       | `sagemaker.mlops.workflow.condition_step.ConditionStep`                                        | Control flow                                                      |
| Property read              | `JsonGet` / `Properties`                                                                       | Not a step                                                        |
| Terminate                  | `sagemaker.mlops.workflow.fail_step.FailStep`                                                  | Control flow, `StepTypeEnum.FAIL`                                 |
| Run condition              | `StepDependency` and `TriggerCondition` from `sagemaker.mlops.workflow.step_dependency`        | Control flow, not a step                                          |
| Selective re-run           | `SelectiveExecutionConfig` from `sagemaker.mlops.workflow.selective_execution_config`          | Not a step                                                        |
| Parallel fan-out           | N sibling steps plus one join                                                                  | Shape, `wiring.md` § Parallel fan-out                             |
| Dynamic fan-out            | `sagemaker.mlops.workflow.for_each_step.ForEachStep`                                           | Control flow, `StepTypeEnum.FOR_EACH`. No validated workflow here |
| Cleanup                    | `sagemaker.mlops.workflow.cleanup_step.CleanupStep` with `S3CleanupSource`                     | Generic step, `StepTypeEnum.CLEANUP`. No validated workflow here  |
| Generic work               | `ProcessingStep`, a `TrainingStep` with a custom image, `LambdaStep`, `CallbackStep`           | The user's own work                                               |
| Function step              | the `@step` decorator from `sagemaker.mlops.workflow.function_step`                            | Own work. No validated workflow here                              |
| Notebook                   | `sagemaker.mlops.workflow.notebook_job_step.NotebookJobStep`                                   | Own work. No validated workflow here                              |
| EMR                        | `sagemaker.mlops.workflow.emr_step.EMRStep` with `EMRStepConfig`                               | Own work. No validated workflow here                              |
| EMR Serverless             | `sagemaker.mlops.workflow.emr_serverless_step.EMRServerlessStep` with `EMRServerlessJobConfig` | Own work. No validated workflow here                              |
| Quality and clarify checks | `QualityCheckStep`, `ClarifyCheckStep`, `MonitorBatchTransformStep`                            | Capability. No validated workflow here                            |
| AutoML                     | `sagemaker.mlops.workflow.automl_step.AutoMLStep`                                              | Capability with no producer                                       |
| Athena query input         | `AthenaDatasetDefinition` in a `DatasetDefinition`, from `sagemaker.core.shapes`               | Not a step                                                        |

### Table 2 row notes

**Gate.** Branches on a value from an earlier step. Any step property is a metric source, so a gate does not need the eval producer. Takes `name`, `conditions` (the `Condition*` classes in `sagemaker.core.workflow.conditions`), `if_steps` and `else_steps`. Hands downstream only `properties.Outcome`.

**Property read.** The path is per step, from Table 1's Properties shape.

**Terminate.** Ends the run on the miss (`else_steps`) branch only, and the execution reports Failed. Takes `name` and `error_message`. It has no properties, and reading them raises.

**Run condition.** Runs a step on an upstream outcome other than success. Wrap a `depends_on` entry as `StepDependency(<step>, TriggerCondition.FAILED)`. The triggers are `COMPLETED` (the default, the same as a plain entry), `FAILED`, `STOPPED` and `ANY`. A non-`COMPLETED` trigger is written into `DependsOn` as `{"Step": <name>, "Trigger": <value>}`. The usual uses are a `LambdaStep` that notifies on `FAILED` and a Cleanup step on `ANY`. A run where a step failed but the run went on ends `CompletedWithFailures`. To learn which step failed, read each step's `StepStatus` from `list_steps()`. Run conditions do not work in local mode. Branching on a value is the Gate row.

**Selective re-run.** Re-runs a subset of an earlier execution's steps. Pass it to `pipeline.start(selective_execution_config=...)`. Takes `selected_steps`, a list of step names, plus `source_pipeline_execution_arn` or the default `reference_latest_execution=True`.

**Dynamic fan-out.** Runs body steps once per item of a list resolved at run time.

- Takes `name`, `iterable_items` (a pipeline variable that resolves to a JSON list string, or a list of 1 to 100 scalars or variables), `max_concurrency` (1 to 50) and `for_each_body` (one or more steps, none a `ConditionStep`, `FailStep` or `ForEachStep`). Body steps read the item through `CurrentItem()`.
- Hands downstream `properties.IterationOutputs[i].<bodyStepName>.<member>`, `properties.Selected.<member>` when a `ForEachSelector` (`MAX_BY` or `MIN_BY` over one field) is set, and `Status`, `InputItemCount`, `TotalStepCount`, `SucceededStepCount`, `FailedStepCount` and `StoppedStepCount`.

**Cleanup.** Deletes the S3 outputs of upstream steps. Takes `name` and `s3_sources`, a non-empty list of `S3CleanupSource(step, s3_uris=None)`. Omit `s3_uris` for a training step, and list exact object URIs under the step's output location for a processing or transform step. Each source step joins `depends_on` with the `COMPLETED` trigger unless it is already listed, so list it as a `StepDependency` with `TriggerCondition.ANY` to clean up after a failure too. A source step that sets a `VpcConfig` cannot be cleaned up. It has no properties. The execution role needs `s3:DeleteObject` scoped to the pipeline's output prefix, `arn:aws:s3:::<bucket>/<pipeline-output-prefix>/*`, never the whole bucket. Deleted objects cannot be recovered unless the bucket keeps versions, so before you add a Cleanup step, tell the user which prefixes it deletes and that the deletion is irreversible. ⏸ Add it only after the user confirms.

**Generic work.** Dual-purpose, see § Generic steps below. `LambdaStep` takes `name` and `lambda_func`, a `Lambda` from `sagemaker.core.lambda_helper`. `CallbackStep` takes `name`, `sqs_queue_url`, `inputs` and `outputs`. Both hand downstream `properties.Outputs['<output_name>']` for each declared `LambdaOutput` or `CallbackOutput`.

**Notebook.** The user's own notebook as a step. Takes `input_notebook`, `image_uri` and `kernel_name`. It runs as a training job (`StepTypeEnum.TRAINING`) and hands downstream `properties.ComputingJobName`, `ComputingJobStatus`, `NotebookJobInputLocation`, `NotebookJobOutputLocationPrefix`, `InputNotebookName` and `OutputNotebookName`.

**EMR.** Takes `name`, `display_name`, `description`, `step_config` (`EMRStepConfig(jar=...)`) and exactly one of `cluster_id` and `cluster_config`. The properties shape is EMR's `Step`. No retry policies.

**EMR Serverless.** Takes `name`, `display_name`, `description`, `job_config` (`EMRServerlessJobConfig(job_driver=..., execution_role_arn=...)`) and exactly one of `application_id` and `application_config`. The properties shape is EMR Serverless `GetJobRunResponse`. Retry policies apply.

**Quality and clarify checks.** Data quality, model quality and bias baselines. `QualityCheckStep` is in `sagemaker.mlops.workflow.quality_check_step`, `ClarifyCheckStep` in `sagemaker.mlops.workflow.clarify_check_step`, each with a `CheckJobConfig` from `sagemaker.mlops.workflow.check_job_config`. Each takes `name`, its check config (`quality_check_config` or `clarify_check_config`) and `check_job_config`. Both hand downstream `CalculatedBaselineConstraints` and `BaselineUsedForDriftCheckConstraints`, and `QualityCheckStep` also `CalculatedBaselineStatistics` and `BaselineUsedForDriftCheckStatistics`. `MonitorBatchTransformStep` (`sagemaker.mlops.workflow.monitor_batch_transform_step`) is a step collection that pairs a `TransformStep` with one of these checks. It takes `name`, `transform_step_args`, `monitor_configuration` and `check_job_configuration`.

**AutoML.** Takes `name` and `step_args`, and its guard pins `Session.auto_ml.__name__`. If construction raises `AttributeError` on `auto_ml`, the installed SDK has no AutoML producer and the stage is a missing capability.

**Athena query input.** Feeds an Athena query result into a `ProcessingStep` as `ProcessingInput(dataset_definition=...)`. `AthenaDatasetDefinition` takes `catalog`, `database`, `query_string`, `output_s3_uri` and `output_format`, and each may be a pipeline variable. A dedicated Athena query step is a missing capability unless the probe finds an Athena step class. `AthenaQuery` in `sagemaker.mlops.feature_store.athena_query` is a client-side Feature Store helper, not a step and not capturable.

### The per-run transform of a recurring pipeline

A transform that feeds a recurring pipeline, where the user retrains on each new batch:

- Make the transform the pipeline's first step: a `ProcessingStep` with a `ScriptProcessor` on an image from `sagemaker.core.image_uris.retrieve()`. No Docker build.
- Read the raw batch from a `ParameterString` S3 prefix, and declare it in `Pipeline(parameters=[...])`. `CreatePipeline` rejects an undeclared one with `Unknown property reference [Parameters.<name>]`.
- Write to a fixed prefix, which the fine-tune reads with `depends_on`.
- In the script, read every `*.jsonl` under the input path recursively, and exit non-zero if none match.
- Each new batch: `pipeline.start(parameters={...: <new prefix>})`.
- Do not use `DataPreparer(...).transform()`, and do not transform locally.

### Generic steps: running the user's own work

Use these classes only for the user's own work (`substitution-contract.md` § Whose work is it).

| Option                             | Fits                                                                                                 | Gets you                                                            | Costs                                                                                                               |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `TrainingStep` with a custom image | Compute-heavy custom work, needs S3 in and out. Not for a scoring image, which is a `ProcessingStep` | Full training-job behaviour, lineage, instance choice, retry, cache | You supply and maintain a container                                                                                 |
| `ProcessingStep`                   | A script on a container, the classic "run my code" step                                              | S3 in/out, retry, cache, property files for downstream reads        | Same container burden                                                                                               |
| `LambdaStep`                       | Short glue: a notification, a small transform, an external API call                                  | Fast, no container                                                  | The Lambda function must already exist. Hard runtime ceiling                                                        |
| `CallbackStep`                     | Waiting on an external system to do something                                                        | Pipeline pauses on an SQS round trip                                | Something outside the pipeline must answer, and a dedicated workflow service is usually the better place for a wait |

Pick from this table, say which and why, and **name the option you rejected by its class name**. A named capability with no producer is a missing capability, and the answer is not in this table.

Own work usually consumes nothing from the step it follows, so its edge is ordering: pass `depends_on=[<upstream_step>]` to the step's own constructor rather than adding it after construction.
