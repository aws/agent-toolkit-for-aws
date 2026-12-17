# Wiring

How a **SageMaker Pipelines** step is authored from an ordinary SDK call, and how steps connect. The invariants in `../overview.md` hold in every shape here. A stage with no producer is a missing capability: author up to it, do not substitute (`deferred-steps.md`).

## Deciding to compose

How the three criteria (a) to (c) in `../overview.md` workflow step 1 apply to common requests.

- **A single operation** is one job, such as one evaluation or one fine-tune. Answer with that one job alone, from that capability's reference. A pipeline usually adds nothing to one job, even one the user runs every week, so the answer normally leaves pipelines out: no offer, and no note on why one is not needed. Bring one up only when it would change what the user does next, such as when they ask about automating or scheduling the job. Then offer it as an option, and keep the answer about the job. A later step that runs only when this job's result clears a bar is a gate, criterion (b), and composes.
- A fan-out, a sweep, or several dependent jobs is not a single operation.
- **A chain** where each job reads what the job before it wrote meets (a), such as the user's own preprocessing followed by a fine-tune on the output. Compose it even when the user never says "pipeline".
- **A fine-tune and its evaluation** meet (a). A fine-tune whose model is evaluated next, because the plan's next step evaluates it or the user asks how it compares, runs with that evaluation as one pipeline. This is the default for serverless and serverful alike. The user does not have to ask for a pipeline, and do not ask whether they want one. Do not run a standalone fine-tune and then a standalone evaluation. The evaluation uses the same dataset and criteria as the base-model evaluation. In a plan that loops, each iteration's fine-tune and evaluation are one pipeline, and the decisions between iterations stay outside it.
  - **Read the compute choice before you draw the fine-tune stage.** A compute choice exists when compute selection produced a `compute_choice` with `path` set (`../../finetuning/references/compute-selection.md`), or when the customer already recorded one, in this conversation or in the run log's approval entry with `gate` `compute choice`. Follow it: `path: serverful` is the serverful chain below, and `path: serverless` is the serverless chain. When no compute choice exists, draw the serverless chain and say so in the DAG reply in one line, for example "No compute choice was made, so this runs on serverless training." Do not ask the customer to choose here, and never draw the serverful chain unless it was chosen. The serverless script carries no `compute=` line, not even a commented-out one copied from a finetuning template, and the reply does not tell the customer to uncomment one or to switch to their own instances. Running on their own instances goes through compute selection.
  - **Serverless** (no `compute=`): the fine-tune `TrainingStep`, then the Evaluate row's `JobStep` (§ Capture and wrap). The trainer registers the version itself, so there is no register step.
  - **Serverful** (`compute=`, from a prepared compute choice with `path: serverful`): the fine-tune `TrainingStep`, a register step, a lineage link, then the `JobStep` (§ Serverful fine-tune, register and evaluate). A serverful job registers nothing, so the register step is required.
  - A fine-tune with no evaluation asked for is the same chain without the `JobStep`. For serverful that is train, register and link: three dependent stages with no human decision between them, so it meets (a) and composes even though it is one fine-tune. It is not the single operation of the first bullet, because a standalone serverful job leaves no registered model. For serverless it is the `TrainingStep` alone, and that stays a single operation.
  - A `ModelTrainer` training job on the user's own image, registered and then evaluated, also meets (a) and composes per § Train, register and evaluate.
- **Running N jobs and then a script over all their outputs** is a fan-out with a join. It meets (a), so compose it as N sibling steps plus the join step (§ Parallel fan-out). Do not write N standalone jobs.
- **Own work.** A container or program the user names for a stage of this run is own work, and it is a stage. Examples are a preprocessing container and "my script posts to Slack when the fine-tune finishes". A job the user runs outside this run is not a stage.
- **A sweep** meets (a) when the user fixes the trials and wants each trial scored and the best picked. The user fixes the trials by listing the values, or by naming the setting and how many values to try. A sweep the user asks for as one pipeline or one script also composes. Compose it per § Sweep, then evaluate, then select.
- A sweep that meets none of (a) to (c), such as trials the user will compare by hand, runs interactively: `../../finetuning/hyperparameter-optimization/overview.md` Step 0 offers its own sweep or `finetuning` with the user's values.

## Import paths

Step classes and `Pipeline` live in `sagemaker.mlops.workflow.<module>`. The primitives those step classes consume live in `sagemaker.core.workflow.<module>`. `sagemaker/mlops/workflow/` has no `conditions` and no `functions` module, so `from sagemaker.mlops.workflow.conditions import ...` fails at import. Import no other workflow path.

| What                                                                              | Module                                                                           |
| --------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| Step classes (`TrainingStep`, `ProcessingStep`, `ConditionStep`, `FailStep`, ...) | `sagemaker.mlops.workflow.<module>`                                              |
| `Pipeline`                                                                        | `sagemaker.mlops.workflow.pipeline`, re-exported from `sagemaker.mlops.workflow` |
| `ParallelismConfiguration`                                                        | `sagemaker.mlops.workflow.parallelism_config`                                    |
| `PipelineSession`                                                                 | `sagemaker.core.workflow.pipeline_context`                                       |
| `Properties`, `PropertyFile`                                                      | `sagemaker.core.workflow.properties`                                             |
| `JsonGet`                                                                         | `sagemaker.core.workflow.functions`                                              |
| `Join`                                                                            | `sagemaker.core.workflow.functions`                                              |
| `ExecutionVariables`                                                              | `sagemaker.core.workflow.execution_variables`                                    |
| `ParameterString`                                                                 | `sagemaker.core.workflow.parameters`                                             |
| `ConditionGreaterThanOrEqualTo` and the other `Condition*` classes                | `sagemaker.core.workflow.conditions`                                             |

Probe each construct per `../overview.md` workflow step 4 before you use it.

## Capture and wrap

**1. Build the SDK object with a `PipelineSession()` where a `Session()` would go.**

```python
trainer = SFTTrainer(..., sagemaker_session=PipelineSession())
```

**2. Call the operation's ordinary method.** Under a `PipelineSession` it returns step arguments instead of running. A fine-tune's `train()` defers MLflow app resolution to `upsert`. If the method cannot be called under a `PipelineSession`, the stage is a missing capability. Do not substitute a generic step.

**3. Pass the captured args to the matching step class as `step_args`.**

```python
step = TrainingStep(name="train", step_args=trainer.train(...))
```

The Evaluate row wraps a `JobStep`, because an evaluation is a `CreateJob` rather than a training job. The tuned model goes in as `input_model_package_arn`, and `model` names the base model (`step-catalog.md`, Evaluate note):

```python
evaluator = GenAIEvaluator(inference_provider="SAGEMAKER", model=BASE_MODEL,
    input_model_package_arn=sft_step.properties.OutputModelPackageArn,
    evaluation_criteria=CRITERIA_ARN, dataset=EVAL_DATASET_S3_URI, s3_output_path=EVAL_OUTPUT_S3_URI,
    accept_eula=ACCEPT_EULA, tags=PROJECT_TAGS, sagemaker_session=PipelineSession())
eval_step = JobStep(name="evaluate", step_args=evaluator.evaluate(), depends_on=[sft_step])
```

**`ACCEPT_EULA` is never written as a bare `True`.** `accept_eula` is required with no default and takes only a bool literal. Ask the user to confirm the candidate model's license, exactly as a standalone evaluation does. Until they answer, the value is the named placeholder `[ACCEPT_EULA]`. Only their answer makes it `True`, and the ask for a pipeline is never that answer.

**Scoring a package that already exists is the same call with a literal ARN** and the user's `role=`. When a later step fails after the fine-tune succeeded, report the failure and the failed step. Then offer to score the registered version as a standalone evaluation job, say that the job is billed ([SageMaker AI pricing](https://aws.amazon.com/sagemaker/ai/pricing/)) and cannot be undone once it has run, and offer to fix the definition for the next run. ⏸ Start that job only after the user confirms. Do not start a new execution to retry, because that re-runs the fine-tune.

**4. Tag the pipeline, not each step.** Pass the template's `PROJECT_TAGS` to `upsert`. SageMaker propagates pipeline tags to every step, so the steps' jobs are attributed to the project with no per-step tag. The Evaluate `JobStep` is the one exception: it keeps `tags=PROJECT_TAGS` on `GenAIEvaluator`, so the evaluation job is attributed to the project even if propagation skips a `JobStep`'s job. The value follows `../overview.md` invariant 2. Do not tag the jobs afterwards instead. A finished job emits no update event, so a late tag never associates it.

```python
PROJECT_TAGS = ([{"Key": "sagemaker:project-id", "Value": PROJECT_ID}] if PROJECT_ID and not PROJECT_ID.startswith("[") else []) + [{"Key": "created-by", "Value": "sagemaker-agent-skill"}]
pipeline.upsert(role_arn=ROLE_ARN, tags=PROJECT_TAGS)
```

A step may carry extra tags of its own on its producer's constructor. The captured call (`run()`, `train()`) takes no `tags=` and raises if given one.

**The tag does not reach the execution.** After `start()`, add the lineage cell from `lineage-association.md`.

## Upsert

**Before the first upsert, check that the model package group exists**, because neither the fine-tune trainer nor the register step creates it. Run `aws sagemaker describe-model-package-group --model-package-group-name <group>`. If it exists, use it. If the call fails with `ResourceNotFound`, list the group in the DAG reply as one you will create, and say that a group has no charge of its own, that `delete-pipeline` does not remove it, and that `aws sagemaker delete-model-package-group --model-package-group-name <group>` removes it once it holds no versions. ⏸ After the user approves that reply, run `aws sagemaker create-model-package-group --model-package-group-name <group>`. Any other error is reported to the user, not worked around. `pipeline.upsert()` creates or updates. If an upsert fails after the pipeline was created, fix the cause and upsert again before `start()`, because starting the existing pipeline runs whatever definition the failed attempt left behind.

**If `CreatePipeline` rejects a `CustomerDetails` field** inside a `JobStep`'s arguments, the producer added a field the pipeline service does not accept. Do not strip the field from the rendered definition: tell the user the error and which step carries the field. Act on the error, not on the producer's name.

## What the SDK guard enforces

The step class raises on a hand-built request dict and on args from a different job type. It does not catch a wrong producer class of the same job type, so call the producer the catalog row names.

## Shapes

There are three ways two steps can relate: in sequence, conditionally, or concurrently. Pick the shape from the request's structure and fill it from the catalog. Do not carry a stage the user did not ask for. Shapes compose: a chain can contain a gate, and a fan-out's join can be gated. Every edge is a property reference or `depends_on`.

### Chain

A property reference from an upstream step into a downstream step's captured arguments **is** the edge. `<PROPERTY_PATH>` comes from the upstream row's Properties shape.

```python
args = producer.method(input=upstream_step.properties.<PROPERTY_PATH>)
downstream_step = SomeStep(name="downstream", step_args=args)
```

- `depends_on` is for ordering with no data flow, never beside a property reference, except on the Evaluate step.
- **A fine-tune trainer's `training_dataset` must be a literal S3 URI or dataset ARN.** A step property or pipeline parameter raises in `train()`. So a fine-tune that reads what an upstream step wrote takes the fixed prefix that step writes to, with `depends_on=[<upstream_step>]` for the edge. Its hyperparameters and its base model are literals too: the trainer type-checks each hyperparameter when it is set, and looks the base model up when it is built.
- **Chain length is the user's contiguous automated run.** It ends where a human decides the next step.
- **An upstream model artifact arrives as an archive.** `ModelArtifacts.S3ModelArtifacts` resolves to `output/model.tar.gz`, and a training input channel does not decompress it. A `from_pretrained`-style load pointed at the channel directory fails on a missing config, so **untar it in the consuming script first.**
- A plain `depends_on` entry waits for the upstream step to succeed. A run condition changes that (`step-catalog.md`, Run condition note).

### Gated branch

A value to read, a condition over it, the branch that runs, and the branch that does not. Any step property is a metric source.

**Reading the value has two forms.** `JsonGet(step_name=..., property_file=<name>, json_path=...)`, with the property file named by its string name, raises at definition time unless the named step is a `ProcessingStep` that declares that file. Otherwise gate on the step's own `Properties`.

**A metric the training job reported is on `FinalMetricDataList`, selected by name.** A `Condition*` class takes the `Properties` reference directly:

```python
accuracy = train_step.properties.FinalMetricDataList["validation:accuracy"].Value
gate = ConditionStep(name="gate",
    conditions=[ConditionGreaterThanOrEqualTo(left=accuracy, right=<THRESHOLD>)],
    if_steps=[...], else_steps=[FailStep(...)])
```

The reference is typed `Float`, so a float threshold compares correctly, and it creates the gate's edge. `FinalMetricDataList[0].Value` also compiles, but metric order is not guaranteed, so index by position only when the user named a position.

**Do not add a step to make the property-file form legal.** If the value is on an upstream step's properties, read it there. Add a reader step only when the number does not exist until something computes it.

**The threshold: read it, or take it from the user, never invent it.** Where the threshold has an owning entity, read it from there. Where it has none, such as a training job's own final metric, the user's stated threshold is the source and inlining it is correct. When the gate's bar comes from the evaluation criteria the evaluation uses, read it there. Also take a threshold from the user as the fallback for when the criteria is not registered as hub content.

**The miss branch gets a `FailStep`. The pass branch never does.** Put it in `else_steps` with a message naming the metric and the threshold. A `FailStep` fails the whole execution, so one in `if_steps` turns every passing run Failed. When a pass leaves nothing to run, `if_steps=[]` is correct and the run ends Succeeded.

**A passing gate is not an authorization.** It decides whether the next automated step runs and nothing a human owns. If the stage after the gate is a human decision, the pipeline ends there.

### Parallel fan-out

N sibling steps that do not reference each other, plus one step that depends on all of them.

- **Build siblings explicitly at authoring time**, one step per trial, in a loop in the authoring code.
- Append each sibling to a named list, and build `steps=` from those lists.
- If you lose a sibling's handle, do not rewrite the script. The SDK pulls in any step the join reads.
- **The join makes it one pipeline.** Without it the siblings are unrelated runs sharing a name. Wire it by reading a property from each sibling, or by `depends_on` over all N when it consumes nothing they produced.
- **Cap the concurrency.** All N siblings become ready at once, and the account's concurrent-job quota does not know about the pipeline. Pass `ParallelismConfiguration(max_parallel_execution_steps=...)` at `upsert`, or per run at `start`. Carry the interactive sweep's default `max_concurrent_trials` (`../../finetuning/hyperparameter-optimization/overview.md`) unless the user raises it.

## Gating on the capability's evaluation

**Gate on the score through a reader `ProcessingStep`.** The reader globs `run-*/eval_results/_scores.json` under the evaluation step's output prefix and writes the metric to a `PropertyFile`, which the `ConditionStep` reads with `JsonGet`. `JobStep` has no `property_files` parameter and reports no metric as a step property. No authoring-time `Join` can name the score file, because the `run-` segment is set at run time. Confirm the key in `GenAIEvaluationExecution.scores()` (`sagemaker.train.evaluate.genai_evaluator`).

**The reader's input prefix is `<s3_output_path>/<execution-id>/`.** `JobStep` joins `ExecutionVariables.PIPELINE_EXECUTION_ID` onto the job's `OutputDataConfig.S3OutputPath`. So the reader passes `Join(on="/", values=[S3_OUTPUT_PATH, ExecutionVariables.PIPELINE_EXECUTION_ID, ""])` as its input and sees only this execution's results. It needs no execution-id argument, filtering, or "newest wins" selection. Anchor the glob to `run-*/eval_results/_scores.json`, so two jobs sharing a prefix cannot return each other's scores. `s3_output_path` is typed `StrPipeVar` and may be a `ParameterString`, which `JobStep` scopes the same way. Pass a prefix without a trailing slash, because a trailing slash survives as an empty key segment.

**Give every evaluation step its own `s3_output_path`.** `JobStep` scopes the prefix per execution, not per step. Each job writes a `run-<id>/` folder under `<s3_output_path>/<execution-id>/`, and nothing in that folder names the job or the model it scored. Two evaluation steps on one prefix, such as the base model and the candidate or one candidate per round, leave two indistinguishable folders side by side. The anchored glob then matches both, so the reader can gate on the base model's score, and anyone comparing the scores afterwards can mix them up. Name each prefix for what it scores, under the run's output prefix: for example `<output>/evaluation/base` and `<output>/evaluation/candidate`, or `<output>/evaluation/round-<n>`. Keep the prefixes siblings, neither inside the other, and give a base-model evaluation run outside the pipeline a sibling prefix too. Point each reader at its own step's prefix.

**`_scores.json` is `{"<task>": {"<metric>": value}}`.** Index the task, then the metric name. If the installed SDK disagrees with this page, follow the SDK. Exit non-zero when the metric is absent, because a `.get(..., 0.0)` default turns a wrong path into a silent rejection of every candidate. This holds even when the user says the job "emits" the metric.

**The measuring step stays a `ProcessingStep`.** In `../code_templates/condition_gate.py` and `../code_templates/promotion_gate.py` the measuring step is the user's own container, and it must be a `ProcessingStep` because only that class takes `property_files=`. A capability step cannot stand in for it while the metric is read this way. The capability's evaluation still feeds a gate, through the reader step above.

## The supported use cases

This reference supports four pipelines, all compositions of the shapes above.

### Fine-tune, score and gate

`../code_templates/promotion_gate.py` builds it end to end: fine-tune, score, gate. A chain feeds a gated branch, and the step count is fixed at authoring. Each stage is a catalog row the probe checks.

- **The fine-tune stage** is the Finetune row. It composes when the probe finds the trainer's `train()` capturable, and takes the decline contract when it does not.
- **The scoring stage** is the user's own container as a `ProcessingStep`, when the user supplied that container's image.
- Run the user's scoring image as a `ProcessingStep` even when it emits final metrics. Do not run it as a `TrainingStep`.
- **The evaluate stage**: when the user names the capability's evaluation instead, it is the Evaluate row as a `JobStep` (§ Capture and wrap). The reader step from § Gating on the capability's evaluation sits between it and the gate.
- An evaluation job the user names without giving an image, such as "my usual SageMaker evaluation job", is the evaluate stage.
- **The gate cannot read the training job's own metric.** The serverless trainers send no metric definitions, so the training step reports no `FinalMetricDataList`. The gate reads a score from a step that measures the tuned model.

**The fine-tune registers the version during training.** `train()` passes the trainer's required `model_package_group` (`step-catalog.md`, Finetune note) into the job, so the training job creates the model package version with status `Pending` before the gate runs. The gate decides whether that version is worth approving, and approval is the user's call after the run. So add no register step and leave `if_steps=[]`. Do not pass `compute=` to get a register-on-pass shape. A serverful job registers no model package until a register step files one, so it is the serverful chain (`../../finetuning/references/serverful-pipeline.md`), with the gate after its evaluation.

### Serverful fine-tune, register and evaluate

The default for a serverful fine-tune that a compute decision chose (`compute_choice.path` is `serverful` and the request named neither a recipe nor an instance), with or without the evaluation after it. A training job that named a recipe or an instance runs from the technique's template instead (`../../finetuning/overview.md` Section 0, Which serverful path). Its stages, template, close-out script and failure handling live in `../../finetuning/references/serverful-pipeline.md`, because serverful compute applies only to fine-tuning. Follow that reference to compose it.

### Train, register and evaluate

A chain of three steps for a training job on the user's own image. No template builds it. Extend `../code_templates/compose_pipeline.py` with these steps in place of its two.

- **The training stage** is the Base / custom training row: `ModelTrainer(training_image=..., compute=Compute(instance_type=..., instance_count=...), role=..., sagemaker_session=pipeline_session)`, then `TrainingStep(name="train", step_args=trainer.train())`. `Compute` is in `sagemaker.core.training.configs`.
- **The register stage** is the Register model row (`step-catalog.md` § Registering a model that a non-serverless-fine-tune step produced). `ModelTrainer` files no version, so this step is required.
- **The evaluate stage** is the Evaluate row on the registered version, with `depends_on=[register_step]`:

```python
evaluator = GenAIEvaluator(inference_provider="SAGEMAKER", model=BASE_MODEL,
    input_model_package_arn=register_step.properties.ModelPackageArn,
    evaluation_criteria=CRITERIA_ARN, dataset=EVAL_DATASET_S3_URI, s3_output_path=EVAL_OUTPUT_S3_URI,
    accept_eula=ACCEPT_EULA, tags=PROJECT_TAGS, sagemaker_session=pipeline_session)
eval_step = JobStep(name="evaluate", step_args=evaluator.evaluate(), depends_on=[register_step])
```

- The pipeline ends after the evaluation. The user approves the registered version after the run.
- Do not use a fine-tune trainer with `compute=` for this training stage. A recipe fine-tune on the user's own capacity is § Serverful fine-tune, register and evaluate.

### Sweep, then evaluate, then select

A parallel fan-out whose siblings are the trials, joined by one selection step, then the gate above. No template builds it. Compose it per request and probe every capability row in it.

- **One `TrainingStep` per trial, as explicit siblings.** Build each in a loop in the authoring code, with its own trainer and that trial's setting (`trainer.hyperparameters.learning_rate = ...` before `train()`).
- **Each trial's `TrainingStep` is followed by its own evaluation step.** A serverless fine-tune reports no training metric, so one evaluation for the whole grid cannot pick a winner.
  - With the user's scorer, the evaluation is a `ProcessingStep` that reads its fine-tune's `properties.ModelArtifacts.S3ModelArtifacts` and declares a `PropertyFile` for its score.
  - With the capability's evaluation, it is a `JobStep` per trial with that trial's `OutputModelPackageArn` as `input_model_package_arn`, plus a reader step per trial (§ Gating on the capability's evaluation).
- **Then one selection `ProcessingStep`** takes each trial's score `JsonGet` as an argument.
  - Those reads are the N edges into it, so it needs no `depends_on`.
  - Pass each `JsonGet` as its own element of `arguments=[...]`, never inside an f-string or `str()`, which turns it into literal text.
  - Each `JsonGet`'s `step_name` is that scoring step's own `.name`, never a name rebuilt from the trial's label.
- Pass every training, evaluation and selection step in `steps=`, and carry the concurrency cap from § Parallel fan-out.
- **Say why this shape before the script:** why explicit siblings joined by a selection step answer "which setting is best" for this request, and whether a gate follows.
- When the user asks for the script, a sweep is one pipeline in one script. The user's own scorer image is own work, a `ProcessingStep` per trial. Do not use `ForEachStep`, because the selection step reads each trial's score by that trial's step name, and explicit sibling steps give every trial its own step and name. Do not use the interactive sweep's scripts either, because they run every trial inside one Processing job that proposes each value from earlier scores, so no trial can become its own pipeline step.
