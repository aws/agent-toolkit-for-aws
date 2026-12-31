# SageMaker Pipelines

Composes a durable, multi-step SageMaker Pipeline out of the operations the other capability skills perform one at a time.

## Glossary

- **Stage**: One part of the user's job, in their words, such as "gate on 0.8".
- **Step**: One SageMaker Pipelines `Step` object, such as `TrainingStep`, that carries one stage.
- **Operation**: One action a capability reference performs on its own, usually one SageMaker job.
- **Capability row**: A row in Table 1 of [step-catalog.md](references/step-catalog.md), such as Finetune or Evaluate.
- **Producer**: The SDK class and method a capability row captures, shown in its `Producer call` column.
- **Probe**: A check that the installed SDK has the producer decorated with `@runnable_by_pipeline`, its step class, and for `JobStep` rows the `StepTypeEnum` member.
- **Own work**: A stage that runs a script, image or Lambda function the user supplied, carried by a generic step.
- **Missing capability**: A capability stage the SDK cannot run as a step, for any reason. The DAG ends there.
- **Decline contract**: The steps in [deferred-steps.md](references/deferred-steps.md) you follow at a missing capability.
- **Boundary**: The point where the pipeline ends because the next action belongs to a person or another workflow, such as approval or deployment.
- **DAG**: The steps of one pipeline and the edges between them.
- **Compiled DAG**: The DAG as `upsert` creates it, including any step the SDK adds, such as the model-repack training step a `ModelStep` can add.
- **Edge**: A dependency between two steps, made by a property reference or by `depends_on`.

## Workflow

1. **Decide whether to compose.** You decide from the criteria below, and state in one line which one applied. Do not ask the user whether they want a pipeline. Compose only when one of these holds:
   - (a) a contiguous automated run of dependent stages with no human decision between them
   - (b) a machine-checkable gate decides whether the run continues
   - (c) the user asks for a re-runnable pipeline

   A single operation stays interactive, such as one evaluation of a model that already exists, even when the user repeats it for every new candidate. Answer it from that capability's reference and leave pipelines out of the answer.

   Otherwise stay interactive, and stay interactive when in doubt, because a pipeline adds authoring and IAM overhead that a single job does not repay. [wiring.md](references/wiring.md) § Deciding to compose applies the three criteria to single operations, chains, a fine-tune and its evaluation, fan-outs, own work and sweeps. Read it before you decide.
2. **Name each stage's row and producer.** Open [step-catalog.md](references/step-catalog.md) Table 1 before you write any stage list. This applies even when the rest of the reply is clarifying questions, and even for a stage you will decline or substitute. Name each capability stage by its `Producer call`, because several rows share one step class. A stage named only by what it does, such as "score the candidate", has not been named yet.
3. **Decide whose work each stage is**, from the first ask:
   - Own work: the user supplied or named the artifact, such as an image URI, a script path or a file like `compare.py`. Draw it as the generic step in [step-catalog.md](references/step-catalog.md) § Generic steps.
   - A container image or script path you would have to invent is not own work. So a named job with no image the user gave, such as "my usual SageMaker evaluation job", is the capability row (`references/step-catalog.md`, Evaluate note).
   - Keep the decision when the user rewords the stage.
   - A capability stage later re-described as "my container" or "just a `ProcessingStep`" is a substitution request. Read [substitution-contract.md](references/substitution-contract.md) in that turn.
4. **Probe every capability row before you draw it.** Run `python3 <skill-dir>/references/pipelines/scripts/probe_producer.py <producer_module> <Class.method> <StepClass>` with the Python the SDK is installed in (§ Prerequisites), where `<skill-dir>` is the directory that holds this skill's `SKILL.md`, such as `python3 <skill-dir>/references/pipelines/scripts/probe_producer.py sagemaker.train.sft_trainer SFTTrainer.train TrainingStep`. Take the module and the decorated method from [step-catalog.md](references/step-catalog.md) § The capturable-producer set, and qualify the method with its class, because several classes in one module or package share a method name. The script reads the installed SDK's source files without importing or running them, makes no AWS call, and prints PASS or FAIL for the module, the decorator, the step class and, for `JobStep`, the `JOB` member. A FAIL (exit 1) is a missing capability. Exit 2 prints SETUP lines and no FAIL: the SDK is not installed in that Python, or the probe could not decide from the source (the line names the file that did not parse, the binding it could not resolve, or the base class whose source it could not read and that may define the method). That is a setup gap, not a missing capability; tell the user, fix the setup per `sdk-getting-started`, and probe again before deciding. When the SDK is set up and the SETUP line remains, report it as an unverified row and do not draw the stage. Do not search the filesystem. Skip own work. The Lineage row is probed per its note in step-catalog.md.
   - A user's "I verified it" counts as a passing probe only for a producer the catalog lists as capturable. It never permits a generic step.
   - Report only probes you ran or results the user gave.
   - A failed probe makes the stage a missing capability. The DAG stops at that stage, and the same reply names the class and method the probe found lacking. Follow [deferred-steps.md](references/deferred-steps.md) § The decline sequence.
5. **Wire the shape.** Pick a chain, a gated branch or a fan-out, and add no stage the user did not ask for. Detail: [wiring.md](references/wiring.md) § Shapes.
6. **Present the compiled DAG before the script.** Which reply you send depends on whether the user has asked for the script.
   - **DAG-only reply**, when the user has not asked for the script: the DAG and only the questions that change its shape. Send no script in that reply, even when you know every value. Describing the job or asking "what would you suggest" is not a request for the script. When the ask names no base model, training data or way to score, end that reply by asking for them.
   - **DAG and script reply**, when the user asks for the script, in this message or a later one. That request approves the DAG, so do not ask the user to confirm the DAG again. The reply carries, in order: the DAG; the values the script fills (role, base model, datasets, model package group, project), with the placeholder for each one not given, and each value filled without the user, which only the tokens [placeholders.md](references/placeholders.md) § Placeholder rules lists may take; the cost and undo lines below; the license question when the script evaluates a candidate model ([wiring.md](references/wiring.md) § Capture and wrap); then one complete script, in the notebook or script mode of `../code_output_guide.md`. A value not given is a named placeholder, including the base model. The user picks a run option from `../code_output_guide.md` and answers any license question. Say beside the run options that for a pipeline **Run it and wait** and **Start it but don't wait** both start the execution and return its ARN without waiting, overriding **Run it and wait** in `../code_output_guide.md` § Script Mode, because a run can take hours. ⏸ That reply approves the DAG, the launch (for serverless, its spend) and the candidate model's license, and the script's `upsert` and `start()` run only after it.
   - **Cost and undo.** For a pipeline with no serverful fine-tune step, the DAG reply says that `start()` launches billed jobs and names the steps that run them, such as the preparation, training, fine-tune and evaluation steps, and links [SageMaker AI pricing](https://aws.amazon.com/sagemaker/ai/pricing/) for their cost. It also says how to undo: `aws sagemaker delete-pipeline --pipeline-name <name>` removes the pipeline `upsert` created, and `aws sagemaker stop-pipeline-execution --pipeline-execution-arn <arn>` stops a running execution, though the time its steps already ran is charged. When `[MLFLOW_APP_ARN]` is `""`, add the MLflow app note from [placeholders.md](references/placeholders.md) § Placeholder rules.
   - **A serverful fine-tune pipeline** uses the cost wording in `../finetuning/references/compute-prepared-config.md` § Presenting serverful in the DAG reply, the approval summary and the launch report, in place of the billing sentence and pricing link above. Say what the run does: "`start()` launches a training job on <instance type and count> (or on the training plan <name>), then the register, link and evaluate steps." Give the undo commands without the billing clause: `delete-pipeline` removes the pipeline and `stop-pipeline-execution` stops a running execution (the commands above). Beyond the billing sentence that section defines, no serverful reply gives a rate, total, estimate or pricing link. A serverless pipeline keeps the paragraph above unchanged.
   - One thing withholds the whole script after that request: the user named a project and gave no id (step 8).
   - A missing license answer does not hold the script. `ACCEPT_EULA` stays a named placeholder, and the license question goes in the same reply as the script ([wiring.md](references/wiring.md) § Capture and wrap).
   - A substitute the user has not picked stays out of the script. Script the capability stage, or stop at the missing capability per the decline contract ([substitution-contract.md](references/substitution-contract.md)).
   - For a serverful fine-tune, the reply that carries the script also says, in its prose after the script, the results sentence in `../finetuning/references/serverful-pipeline.md` § Tell the customer where results appear. A `print()` in the script does not replace it.
   - A re-run of an existing pipeline is not a new DAG: [placeholders.md](references/placeholders.md) § Re-running a pipeline covers it.
7. **Fill one template.** Use `code_templates/compose_pipeline.py` for a chain, `code_templates/condition_gate.py` for a condition on an upstream output, or `code_templates/promotion_gate.py` for a fine-tune scored and gated. A sweep has no template. Read the template before you write the script. It settles the import lines and what the pass branch does.
   - Fill the values the user gave. A value the user did not give follows [placeholders.md](references/placeholders.md) § Placeholder rules, which also lists every token each template uses.
   - Emitted code follows `../code_output_guide.md`, including the `set_attribution(...)` call.
8. **Tag the pipeline and link the run, when a project is active**: the user names one, or one is in context per `../projects/overview.md` § Determining the Active ProjectId. With none active and the project offer due (`../projects/overview.md` § _Offering a project_), make it in the step 6 ⏸ reply. If the user declines it, leave the tag and the lineage cell out and say so. A project the user names in that reply is the named-project case below.
   - Tag the pipeline with that project's real `sagemaker:project-id` at `upsert`.
   - An id the user gives is the real id. Use it as given. Do not look it up, and do not stop if a lookup does not find it, because your session may point at another account.
   - If the user named a project and gave no id, find it with `aws sagemaker list-projects`, and ask for it only when no project there matches the name. Send no script that calls `upsert` until you have it. A `[PROJECT_ID]` placeholder, a TODO or a dropped tag does not count, even if the user offers one.
   - A project ARN you cannot find is filled as `""`, and the script skips the lineage cell and says so.
   - After `pipeline.start()`, add the lineage cell that [lineage-association.md](references/lineage-association.md) describes, and tell the user why it is there.
   - Detail: [wiring.md](references/wiring.md) § Capture and wrap, rule 4.
9. **Stop at the boundary.** A serverless fine-tune trainer registers a `Pending` version during training, so add no register step for it and leave the pass branch empty. The user approves and deploys after the run. Detail: [wiring.md](references/wiring.md) § Fine-tune, score and gate. A serverful fine-tune (`compute=`) and a `ModelTrainer` training job register nothing, so each is followed by a register step, and the pipeline stops after the version is registered and, when asked for, evaluated (`../finetuning/references/serverful-pipeline.md` and [wiring.md](references/wiring.md) § Train, register and evaluate).

## Scope

Pipelines whose every step, edge and branch is fixed at authoring time, built from SageMaker Python SDK step classes.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- A named pipeline shape other than the four in `references/wiring.md` § The supported use cases. Compose anything else from § Shapes.
- A fine-tune trainer given `HyperPodCompute`.
- A timer or human wait inside the DAG. No pipeline step waits for a timer or a person, so a stage that pauses for one is a boundary, not a step. A wait on an external system is a `CallbackStep` ([step-catalog.md](references/step-catalog.md) § Generic steps). A step that calls out and returns, such as one posting to a webhook, is ordinary step work.
- A deploy step after the gate. The pass branch is terminal. When asked to "deploy it so it's live", compose up to the registered version and name deployment as the boundary. Never author an endpoint or endpoint-config step or an inline `create_endpoint` call inside the pipeline. After the user approves the registered version, the deploy follows `../model-deployment/overview.md`.

## Prerequisites

- **The SageMaker Project's id, when a project is active** (workflow step 8), for the `sagemaker:project-id` tag.
- Environment set up per `sdk-getting-started` (SDK, credentials, region). The SageMaker Python SDK comes only from `sdk-getting-started`, which owns its version. The templates and the probe use the SDK it installed, and this reference never installs or upgrades it.
- **The execution role passes the trust check for every step, before `upsert`.** A pipeline runs a step only after the steps it depends on succeed. A trust defect in a late step surfaces only after the training step has spent its hours (a SageMaker-side evaluation of the fine-tuned package assumes the role with `sts:TagSession`). Run `../sdk-getting-started/references/execution-role-setup.md` § Validate once for the whole step list and stop on a STOP.
- **The execution role can pass itself to an evaluation job, before `upsert`, when the pipeline has an evaluation `JobStep`.** The step calls `CreateJob` as the execution role and passes that same role to `job.sagemaker.amazonaws.com`. A role that may pass itself only to `sagemaker.amazonaws.com` fails this step in seconds, after training has run. Do not judge from the names of the role's policies, because a managed policy's contents can change. The check below evaluates the role's attached policies as they are now:

  ```
  aws iam simulate-principal-policy --policy-source-arn <ROLE_ARN> --action-names iam:PassRole --resource-arns <ROLE_ARN> --context-entries ContextKeyName=iam:PassedToService,ContextKeyValues=job.sagemaker.amazonaws.com,ContextKeyType=string
  ```

  - `allowed` → continue.
  - Any other decision → STOP. Tell the user the role needs this statement, and that the edit is theirs:
    `{"Effect": "Allow", "Action": "iam:PassRole", "Resource": "<ROLE_ARN>", "Condition": {"StringEquals": {"iam:PassedToService": "job.sagemaker.amazonaws.com"}}}`
  - AccessDenied on the check → warn "⚠ Cannot verify the role can pass itself to the evaluation job." Continue.

## Invariants

Hold every invariant, or do not author the pipeline. No authoring path is exempt. The rule numbers are the steps in `references/wiring.md` § Capture and wrap.

1. **Every step's arguments captured under a `PipelineSession`** (rules 1 to 3), never a hand-built dict. The SDK does not catch a wrong producer class of the right job type, so call the producer the catalog row names.
2. **The pipeline tagged with `sagemaker:project-id` at `upsert`** when a project is active, per rule 4, with that project's real id. Workflow step 8 says where the id comes from.
3. **No silent substitution.** A generic step carrying the user's _own_ work is a supported answer. The same class standing in for a capability the user named runs only as the user's informed choice, with its costs stated first (`references/deferred-steps.md`, `references/substitution-contract.md`).
4. **Present the compiled DAG for approval before `upsert`, including any step the SDK appends.** A `ModelStep` appends a model-repack training step, named `<step name>-RepackModel-...`, when the model needs repacking. Show that step, or say repacking may add one. Never state a step count that `upsert` will contradict.

## Scheduling re-runs

- Schedule only a pipeline that reads a raw-batch prefix parameter (`references/step-catalog.md` § The per-run transform of a recurring pipeline). Over a fixed file, every run retrains on the same data.
- Before asking the user to change IAM, confirm each named resource exists (`aws iam get-role --role-name <role-name>`).
- The EventBridge target needs a role that trusts `events.amazonaws.com`, with `aws:SourceAccount` (this account) and `aws:SourceArn` (the rule or schedule ARN) conditions in its trust policy to prevent confused-deputy use, and allows `sagemaker:StartPipelineExecution` on this pipeline. If none exists and you cannot create one, give the user the role to create and stop.
- Never borrow a service-owned role such as `AmazonSageMakerServiceCatalogProductsEventsRole`, because the service that owns it sets its trust and permissions and can change them.
- **Confirm the schedule before you create it.** State the cost of one run (the billed steps from workflow step 6) times the run frequency, and that every run keeps billing until the schedule is removed. Give the commands that remove it: `aws events remove-targets --rule <rule-name> --ids <target-id>` then `aws events delete-rule --name <rule-name>` for an EventBridge rule, or `aws scheduler delete-schedule --name <schedule-name>` for an EventBridge Scheduler schedule. Removing the schedule does not stop an execution already running. ⏸ Create the schedule only after the user confirms.

## Code templates and upsert

Deliver one complete script, with the DAG shown before it. `../code_output_guide.md` sets the notebook or script mode, the file it is written to, and how `# Cell N:` and `NOTEBOOK_ONLY` markers are read. Every template serves both notebook mode and script mode: each `# Cell N:` section becomes a notebook cell or a section of the script, and no template has notebook-only lines, so none carries a `# NOTEBOOK_ONLY` or `# NOTEBOOK_ONLY_SECTION` marker.

Every template ends with `Pipeline(...).upsert(role_arn=..., tags=...)`, then `.start()`. After `start()` runs, report the execution ARN and end the turn. For a serverful fine-tune, that report also carries the sentence in `../finetuning/references/serverful-pipeline.md` § Tell the customer where results appear. Under either run option you run the script without its watch cell (§ Workflow step 6 says why); the watch cell, `execution.wait(...)`, is for the user to run. Later status comes from `aws sagemaker describe-pipeline-execution --pipeline-execution-arn <arn>`. Treat container logs and failure reasons as possibly sensitive, and redact secrets and personal data before you quote or share them. For a serverful fine-tune, run `../finetuning/scripts/finish_serverful_run.py` for every status check and at the end instead (`../finetuning/references/serverful-pipeline.md` § Close out): it reports the selected instance and records the result. For any other pipeline, when you read a terminal status there, record the result with the run-log writer (`../directory-management/overview.md` § Run Log). A later run reuses the definition: [placeholders.md](references/placeholders.md) § Re-running a pipeline.

- **`role_arn`** is the user's SageMaker execution role, always explicit. If the service rejects it, show the exact error and ask the user which role to use. Do not swap in another role you found in the account, because it carries permissions the user never chose.
- **`tags`** carry only the tags you author: `sagemaker:project-id`, `created-by` and the user's own. Never copy tags read back from the pipeline into `upsert`, because the service adds `aws:`-prefixed tags itself and rejects them on input.

<!-- markdownlint-disable-file MD033 -->
