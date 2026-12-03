# Model Evaluation

Generate code that evaluates a SageMaker model.

## Prerequisites

- The SDK environment has been verified (SDK version, region, execution role). If not done, load the `sdk-getting-started` reference first.

## Principles

1. **One thing at a time.** Each response advances exactly one decision. Never combine multiple questions in a single turn.
2. **Confirm before proceeding.** Wait for the user to agree before moving to the next step.
3. **Don't read files until you need them.** Only read reference files when you've reached the step that requires them.
4. **Don't ask what you already know.** If the answer is in conversation history, workflow_state.json, plan.md, or any file you've already read — use it. Confirm if unsure, but don't re-ask.
5. **No narration.** Share outcomes and ask questions. Keep responses short.
6. **No repetition.** If you said something before a tool call, don't repeat it after.

## Scope

This skill runs and manages SageMaker AI Model Evaluation: evaluations at scale, on public benchmarks or on the user's own benchmarks, to select the best model for the user's use case. It evaluates the candidate forms of *Choosing the candidate* below: a frontier or open-source model from Amazon Bedrock (a Nova base model among them), an open JumpStart base model whose selected Hub version has an evaluation hosting artifact, a model fine-tuned in SageMaker AI through serverless model customization (OSS or Nova), and a deployed SageMaker endpoint. A gated JumpStart model is deployed first and evaluated through that endpoint.

The results of several evaluations can be ranked on a leaderboard of models (`../leaderboard/overview.md`), which helps the user decide which model to deploy to a SageMaker endpoint. Once the model is deployed, a Custom Scorer built from a source template can keep scoring the endpoint's traffic in online evaluation (`references/custom-lambda-scorer.md`, "Online evaluation input"), and the SageMaker Model Monitoring dashboard shows what to improve.

A completed final Training Sessions weight snapshot (`sampler_path`) goes through the Model Package ARN branch after the checks in `references/training-sessions-source.md`; never evaluate a `state_path`.

When the skill is activated, tell the user which of those candidates it can evaluate.

Whether one evaluation job gets a pipeline is decided by `../pipelines/references/wiring.md` § Deciding to compose, "A single operation". The evaluation of a fine-tune this conversation has not run yet follows `../pipelines/references/wiring.md` § Deciding to compose, "A fine-tune and its evaluation": build the evaluation here as usual and hand it to the pipeline as the step after the training step.

Whether an evaluation runs here as a single job or as a pipeline step follows `../pipelines/overview.md` workflow step 1. The evaluation of a fine-tune this conversation has not run yet follows `../pipelines/references/wiring.md` § Deciding to compose, "A fine-tune and its evaluation": build the evaluation here as usual and hand it to the pipeline as the step after the training step.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Evaluating models not fine-tuned through SageMaker Serverless Model Customization (e.g., HuggingFace-trained, HyperPod-trained, or BYO container models)
- Evaluating models deployed outside of SageMaker endpoints
- Traditional ML model evaluation (classification metrics, regression metrics for XGBoost/sklearn models)
- Evaluating a customized (fine-tuned) Nova model with retrieval from a Bedrock Knowledge Base (`[RAG_CONFIGURATION_JSON]`). A customized Nova model has no Bedrock model ID to evaluate it by, and its model package has no validated retrieval workflow. A Nova base model named by its Bedrock model ID is a Bedrock candidate and takes retrieval like any other

A GenAI Evaluation job (`CreateJob`) does not evaluate a SageMaker endpoint in another region: the endpoint and every artifact the evaluation uses must be in the job's region, which is the region in the active project's `ProjectArn`, else the session region. The endpoint's deployment run-log entry records its `endpoint_region`.

## Evaluation Types

A GenAI Evaluation job scores the candidate's responses with **evaluators** and compares the scores with the pass conditions in its **evaluation criteria**. This reference has a workflow for each of three ways to score, and calls the choice the evaluation type:

- **LLM-as-Judge** — an LLM judge evaluator, built-in or with the user's own judge prompt, grades the model's responses. (OSS models only — not supported for Nova.)
- **Custom Scorer** — an AWS Lambda function evaluator scores each response with code (a ready-to-use Exact Match, SQuAD F1 or Faithfulness Lambda, or the user's own), and custom judge metrics as `RewardPrompt` evaluators (`references/create-reward-prompt.md`). The Lambda may itself call a judge model, so a subjective metric does not require the LLM-as-Judge type — which is how a Nova model gets one (`scripts/faithfulness_scorer.py`). For online evaluation of a deployed endpoint's requests, build the scorer from a source template, which reads the endpoint's spans (`references/custom-lambda-scorer.md`, "Online evaluation input"); the ready-to-use scorers do not.
- **Benchmark** — not an evaluator: the criterion compares the candidate against a public benchmark, scored on the user's own copy of its records. The evaluation job supports `mmlu_pro` and `gpqa_diamond` only, and both need a dataset in S3: `mmlu_pro` takes the standard TIGER-Lab/MMLU-Pro record shape, and `gpqa_diamond` takes pre-rendered `prompt`/`target` rows (formats in `references/benchmark-evaluation.md`).

**Judge-model cost.** LLM-as-Judge bills a judge model, priced as `../pricing/references/training-pricing.md` says. A Benchmark has no judge. A Custom Scorer's judge cost follows its scorer type: `references/custom-scorer-evaluation.md` § Step 4, *Judge-model cost*, gives it.

## Evaluating a candidate with retrieval

When the `rag` reference hands off a candidate that retrieves from a Bedrock
Knowledge Base, the evaluation is the baseline's job with retrieval added. Fill
the template with the baseline evaluation's values from its manifest under
`<project-dir>/manifests/`: the same candidate (`[INFERENCE_PROVIDER]`, `[MODEL_ID]`,
`[INPUT_MODEL_PACKAGE_ARN]` or `[ENDPOINT_ARN]`), `[INFERENCE_PARAMS]`,
`[CRITERIA_ARN]`, `[JUDGE_MODEL_ID]`, `[DATASET_S3_URI]`, `[DATASET_ARN]`,
`[SAMPLE_RECORD_COUNT]`, `[LEADERBOARD_ARN]`, `[CUSTOMIZATION_TECHNIQUE]`,
`[ROLE_ARN]`, `[MLFLOW_APP_ARN]` and `[MLFLOW_EXPERIMENT_NAME]` (the manifest records
each under the same name in lowercase), so the two candidates are scored the same
way, under the same decoding settings, sit side by side on the leaderboard, and log
to the same MLflow experiment.

Values the user gives for the baseline count the same as the manifest's. When the
manifest lacks one of these values, read it from the baseline's job: `aws sagemaker
describe-job --job-name <job_name> --job-category GenAIEvaluation --region [REGION]`,
with `<job_name>` the manifest's `job_name`. Its `JobConfigDocument` holds the candidate,
the decoding settings, the criteria, the judge, the dataset, the sample count and
the MLflow app and experiment, and the job's tags hold the leaderboard and the
customization technique. When none of these gives one of the two below, do not
ask the user for it or leave it for them to fill: `[INFERENCE_PARAMS]` is `{}` unless the user names
decoding settings, and `[MLFLOW_EXPERIMENT_NAME]` is filled as its row says for a
new comparison (a baseline that logged to an experiment of its own has none to
reuse). That holds when there is no manifest and `describe-job` is not run (the
user asked for no AWS commands, say): fill the experiment as its row says, show it
on the launch summary, where the user can change it, and never ask for it, beside
the summary or before it.
`[PROJECT_DIR]` is the baseline's project directory: the one the user names for
the project, or the one whose `manifests/` holds the baseline's manifest. Ask the
user only for a candidate or scoring value that none of these give. The dataset is the baseline's file as it is: the
service retrieves for each row and builds the prompt, so nothing is rewritten for
retrieval. A fine-tuned model package with a Knowledge Base is a valid candidate
too, filled the same way from that package's own evaluation, unless its base model
is Nova: a customized Nova model with retrieval is out of scope (*Out of Scope*).

When the baseline's criterion is a `Benchmark` (`mmlu_pro` or `gpqa_diamond`),
evaluating the candidate with retrieval is not supported: `CreateJob` rejects a
`RagConfiguration` with a built-in benchmark, because a benchmark formats its own
prompts. Tell the user so before filling `[RAG_CONFIGURATION_JSON]`, offer to score
the baseline and the candidate with an LLM-as-Judge or Custom Scorer criterion
instead, and stop: write no script for the `Benchmark` run with retrieval.

⏸ Wait for the user to choose the evaluation criteria to score with.

`[RAG_CONFIGURATION_JSON]` carries the settings `rag` hands over: the Knowledge
Base ARN, the number of results, and the versioned Bedrock prompt ARN only when the
user gave their own template. The template validates them before anything is
submitted and passes them to `GenAIEvaluator`'s `rag_configuration`, which puts them
on the request as `EvaluationCandidate.RagConfiguration`. When the installed SDK's
`GenAIEvaluator` has no `rag_configuration`, the template stops before submitting
and asks to rerun the `sdk-getting-started` setup.

The evaluation type and criteria were settled for the baseline, so Step 0 and Step 1
take the baseline's answers without asking again. `[ACCEPT_EULA]` reuses the
baseline's acceptance only when its manifest records `accept_eula` as `True` for the
same `model_id`, or when the user says in this conversation that they accepted this
model's EULA (for the baseline's run counts); either way, do not ask again.
Otherwise, a manifest without `accept_eula` or one for another model among them, the
model goes through the EULA gate in *Emitting the template* as usual.

The launch summary (the confirmation at the end of *Emitting the template*) is the
single checkpoint for this run: show it and wait for the user's yes before writing the
script or notebook, even when every value is already known. Besides the usual values it shows the retrieval
settings: the Knowledge Base (its name and ARN), the number of results, and the
RAG prompt template (the Bedrock prompt ARN with its version, or the evaluation service's
default template), and the MLflow experiment, together with what `rag` adds to that
summary.

⏸ Wait for user approval.

`DescribeJob` returns the retrieval settings as submitted; the leaderboard
candidate's dimensions carry the Knowledge Base ARN and its last-modified time.
The job's results under `ServiceOutput.EvaluationResultsOutputPath` hold the retrieved
passages and the exact prompt each row was sent.

## How the evaluation runs

The three types above describe *what* to measure. The evaluation itself runs as
the GenAI Evaluation job: one `CreateJob` call with
`JobCategory="GenAIEvaluation"` and `JobConfigSchemaVersion="1.0.0"`, submitted
through the SageMaker Python SDK's `GenAIEvaluator`. This is the evaluation experience, and every
run the user sees goes through it.

All three evaluation types run through the GenAI Evaluation job — **LLM-as-Judge**,
**Custom Scorer**, and **Benchmark**. One job evaluates one candidate model, so
comparing several models means submitting one job per model with the same
criteria and dataset, then comparing their verdicts. There is no separate service
behind it: the GenAI Evaluation job is the path for every evaluation this reference
produces.

The evaluation criteria file is not a routing precondition; it is what makes a
pass/fail verdict possible. When `specs/evaluation_criteria_v*.json` is missing, Step
0 obtains it through the `eval-criteria` hand-off, with a bar or without one; a
criteria without a bar produces no pass/fail verdict, and the summary says so. It is
never silently skipped, and a threshold or criteria ARN is never invented to fill the
gap.

Enablement is stated, not probed. Rely on the user or the plan saying the account
is enabled for GenAI Evaluation. Do **not** probe by submitting
a job: a non-enabled account fails with
`ValidationException: Unsupported job category`, which cannot be recovered from
inside the conversation. When an account's enablement cannot be confirmed, say so
and stop rather than switching to another service.

**On a `CreateJob` rejection, stop and report it verbatim.** If the submission is
rejected - for example `ResourceLimitExceeded` on
`genai-evaluation-job/max_job_count`, or `ValidationException: Unsupported job
category` - quote the service's error to the user and stop. Do not coach a quota
increase, do not retry, do not resubmit under another job name, and do not reach
for another service. The next action is outside this conversation: a Service
Quotas increase, or the service team releasing the account's stuck job records.

### The template for the evaluation job

`code_templates/genai_evaluation_sdk.py` submits the GenAI Evaluation job. It
uses the SageMaker Python SDK's `GenAIEvaluator`, which owns job naming, the
job-scoped output prefix, the `DescribeJob` waiter and score discovery. It needs
a SageMaker Python SDK release that includes `GenAIEvaluator`, so run the
`sdk-getting-started` setup first, then confirm
`from sagemaker.train.evaluate import GenAIEvaluator` resolves in that environment.

The template emits every evaluation type for one candidate model: it configures
the candidate (`[INFERENCE_PROVIDER]` plus `[MODEL_ID]`, `[INPUT_MODEL_PACKAGE_ARN]`
or `[ENDPOINT_ARN]`), a dataset, the registered `EvaluationCriteria` ARN, and —
for a built-in LLM-as-Judge criterion — the `[JUDGE_MODEL_ID]` sent as
`JudgeModelConfig`. A **Custom Scorer** needs no extra input: its reward function
is named by the criterion, so `[CRITERIA_ARN]` carries it. A multi-model
comparison is not one job; fill the template once per model and compare the
verdicts.

### Choosing the candidate

Map what the user wants evaluated to one candidate form:

| The user has                                                       | `[INFERENCE_PROVIDER]` | Fill                                                                                     |
| ------------------------------------------------------------------ | ---------------------- | ---------------------------------------------------------------------------------------- |
| A Bedrock model id or inference profile                            | `BEDROCK`              | `[MODEL_ID]` = the Bedrock id                                                            |
| A fine-tuned model package (from serverless model customization)   | `SAGEMAKER`            | `[INPUT_MODEL_PACKAGE_ARN]` = the versioned package ARN; `[MODEL_ID]` = its base model    |
| An open JumpStart base model with an evaluation hosting artifact   | `SAGEMAKER`            | `[MODEL_ID]` = the base model's hub-content Model ARN                                    |
| A gated JumpStart base model                                       | `SAGEMAKER`            | Deploy it through `model-deployment`, then fill `[ENDPOINT_ARN]`; `[MODEL_ID]` = `""`    |
| An already-deployed SageMaker endpoint                             | `SAGEMAKER`            | `[ENDPOINT_ARN]` = the endpoint ARN; `[MODEL_ID]` = `""`                                  |

For a JumpStart base model, resolve the ARN from the id with
`aws sagemaker describe-hub-content --hub-name SageMakerPublicHub
--hub-content-type Model --hub-content-name <model-id>` and inspect the returned
`HubContentDocument`. Use the `model-selection` Step 4a definition: the model is
gated when `GatedBucket` is `true` or `HostingEulaUri` is set; otherwise it is
open.

A gated model must not use the base-model candidate form. If the model-selection
deployment config is not already available, return to `model-selection` to produce
it. Then load `model-deployment`, follow its JumpStart deployment workflow, obtain
the user's explicit EULA acceptance and deployment approval there, and wait for
the endpoint to reach `InService`. Return here with the resulting endpoint ARN,
fill `[ENDPOINT_ARN]`, and leave `[MODEL_ID]` and `[INPUT_MODEL_PACKAGE_ARN]`
empty. Keep the endpoint until the evaluation completes; it is billed by the hour
until the user approves its cleanup through `model-deployment`.

For every candidate that uses `[ENDPOINT_ARN]`, whether the user supplied the endpoint or
`model-deployment` created it, run `python
<skill-root>/references/model-evaluation/scripts/validate_endpoint_compatibility.py
--endpoint-arn <endpoint-arn>` in the `sdk-getting-started` environment before submitting the
evaluation. The check sends the OpenAI chat-completions request and validates the response shape
that GenAIEvaluation uses. If it fails, report the error and do not submit the evaluation. If
`model-deployment` created the endpoint, also offer to clean it up through that workflow.

An open JumpStart base model is a `SAGEMAKER` base-model candidate only when the selected Hub
version publishes an evaluation hosting artifact. Name the candidate
with the returned `HubContentArn` (for example
`arn:aws:sagemaker:us-west-2:aws:hub-content/SageMakerPublicHub/Model/huggingface-reasoning-qwen3-06b/3.15.0`),
never by the bare JumpStart model id. Inspect the same response's `HubContentDocument` for
`InferenceConfigComponents.lmi.HostingArtifactUri`,
`InferenceConfigComponents.vllm.HostingArtifactUri`, or a top-level
`HostingArtifactUri`.

When none exists, tell the user that the selected version cannot use the
`SAGEMAKER` base-model route and return to [model selection](../model-selection/overview.md).
If its live catalog lists the same model on a Bedrock route, ask the user whether
to evaluate it there; the route changes how the user pays and whether an endpoint
runs. Never substitute a different model. Cell 2 repeats the evaluation hosting
artifact check as a backstop before `CreateJob`.

A SageMaker candidate needs a `GenAIEvaluator` that has the
`inference_provider` field. Cell 2 checks the installed class and refuses to submit
a `SAGEMAKER` candidate on an SDK without it rather than sending it as a Bedrock job.

### Candidate and scorer support

| Candidate                                  | LLM-as-Judge                                                                                   | Custom Scorer                                                      | Benchmark (`mmlu_pro` / `gpqa_diamond`) |
| ------------------------------------------ | ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ | --------------------------------------- |
| Bedrock model                              | Supported                                                                                      | Supported                                                          | Supported                               |
| Existing SageMaker endpoint                | Supported                                                                                      | Supported                                                          | Supported                               |
| Open JumpStart base model with an evaluation hosting artifact | Supported                                                                                      | Supported                                                          | Supported                               |
| Fine-tuned model package                   | Supported                                                                                      | Supported                                                          | Supported                               |

A gated JumpStart base model uses the existing SageMaker endpoint row after `model-deployment`
deploys it; it is not submitted as a base-model candidate.

**Reserved capacity.** Only when the user asks to run an evaluation on a training plan or an
ML reservation: the evaluation job takes no reservation, and for an open JumpStart base model or a
fine-tuned model package the service provisions its own temporary endpoint. For a JumpStart
base model, deploy it onto the reservation first
(`../model-deployment/references/reserved-capacity.md`), then evaluate it as an existing
SageMaker endpoint. Deploying a fine-tuned model package onto a reservation has no validated
workflow (that reference's Out of Scope), so tell the user and evaluate it as usual.

Every candidate form supports LLM-as-Judge: the service's `JudgeModelConfig`
(`EvaluationMethod.JudgeModelConfig`) is independent of the candidate's
`InferenceProvider`, so the judge rides through for a `SAGEMAKER` candidate the
same way it does for a Bedrock one. For an open JumpStart base model or a fine-tuned
model package, the service provisions a GPU endpoint for the candidate (via a
SageMaker AI recommendation job), scores against it with the judge, then tears it
down — so the role needs the recommendation-job permissions in *Execution role
permissions*, and the run can take over an hour. A Custom Scorer whose Lambda
calls the judge (`scripts/faithfulness_scorer.py`) remains a valid
alternative — for example when the user wants the judge call on the Lambda's own
role rather than the evaluation role — but it is not required to get a
judge-graded metric for these candidates.

### Execution role permissions

The service scopes the credential it vends to the job and intersects it with
`[ROLE_ARN]`, so the role must allow everything the candidate and scorer need:

- **Every candidate:** S3 read on the dataset and write on the output prefix;
  `lambda:InvokeFunction` on the scorer Lambda for a Custom Scorer; and, for an
  LLM-as-Judge criterion, `bedrock:InvokeModel` and `bedrock:Converse` on the judge
  model.
- **A criteria with a `custom` aggregation:** `s3:GetObject` on its `Aggregator.Reference`
  object (`../eval-criteria/references/criteria-permissions.md`).
- **The MLflow app (every candidate):** `sagemaker:DescribeMlflowApp` and
  `sagemaker:CallMlflowAppApi` on the app, and S3 read and write on its artifact store
  (`ArtifactStoreUri`, from the `[MLFLOW_APP_ARN]` row's `describe-mlflow-app`). Without
  `DescribeMlflowApp` the job is rejected when it is created; without the other two it
  runs, but its MLflow run is missing or failed and nothing reaches the leaderboard.
- **A registered DataSet (`[DATASET_ARN]` set):** `sagemaker:DescribeHubContent` on
  the hub that holds the DataSet. The service reads the DataSet with this role when
  the job is created to find its S3 location, and rejects the job if it cannot; the
  S3 read above applies to that location.
- **Bedrock model:** `bedrock:InvokeModel` and `bedrock:Converse` on the candidate
  model or inference profile.
- **Existing SageMaker endpoint:** `sagemaker:InvokeEndpoint`,
  `sagemaker:DescribeEndpoint`, `sagemaker:DescribeInferenceComponent`, and
  `sagemaker:ListInferenceComponents` on the endpoint.
- **Open JumpStart base model or fine-tuned model package:** the service provisions the
  candidate through a SageMaker AI recommendation job, so the role needs
  `sagemaker:CreateAIRecommendationJob`, `sagemaker:DescribeAIRecommendationJob`,
  `sagemaker:StopAIRecommendationJob`, `sagemaker:CreateAIWorkloadConfig`,
  `sagemaker:DescribeAIWorkloadConfig`, `sagemaker:DescribeModelPackage`,
  `sagemaker:AddTags`, and `iam:PassRole` to `sagemaker.amazonaws.com`. Tell the user
  these candidates provision a GPU endpoint for the run and can take over an hour.
  The service also assumes the role with session tags for these candidates, so before
  `CreateJob` run `../sdk-getting-started/references/execution-role-setup.md` § Validate
  for the role and stop on a STOP: the `sagemaker.amazonaws.com` and
  `job.sagemaker.amazonaws.com` statements need `sts:TagSession` and
  `sts:SetSourceIdentity` as well as `sts:AssumeRole`. A role that lacks either fails
  every such job seconds after it is created, while its Bedrock candidates pass.
- **A candidate with retrieval (`[RAG_CONFIGURATION_JSON]` set):** on the Knowledge
  Base, `bedrock:Retrieve`, `bedrock:GetKnowledgeBase`, `bedrock:ListDataSources` and
  `bedrock:ListIngestionJobs`; with a prompt ARN, `bedrock:GetPrompt` on the prompt
  version, plus `kms:Decrypt` on its key when the prompt is encrypted with a
  customer-managed key. `CreateJob` reads the Knowledge Base and the prompt with this
  role, not with the caller's credentials: it records when the Knowledge Base last
  changed, rejects one that is syncing, and rejects the job with a
  `ValidationException` that names the action the role lacks. The job then retrieves
  with the role for every row.

### Emitting the template

Read [Evaluation Tag Propagation](references/tag-propagation.md) before filling `[PROJECT_ID]` and the leaderboard, customization and prompt placeholders. It owns their attribution rules.

Read the template and emit it with the placeholders filled, following
`../code_output_guide.md` for notebook-vs-script mode selection, naming,
and formatting. Five of its constraints are
load-bearing - an agent that "tidies" them away breaks the job:

- The dataset is a required input for every evaluation type, benchmarks
  included. The data plane loads its evaluation inputs at pod startup, so a
  missing dataset fails to start. `[DATASET_S3_URI]` is an S3 object (for example
  a `.jsonl` file) or a prefix holding the records the job scores. It does **not**
  need a benchmark task file or any task code; the task is derived from the
  `EvaluationCriteria` the job references. Never route here treating the dataset
  as optional. When those records are a registered SageMaker DataSet (for example
  the DataSet a dataset-transformation job registered), also fill `[DATASET_ARN]`
  so the job names the DataSet and its lineage and leaderboard entry record it.
  Use the same form for every evaluation you compare, since the leaderboard keys
  a candidate on its dataset. An evaluation that runs as a SageMaker Pipeline step
  names its dataset by S3 path (`../pipelines/references/step-catalog.md`), so
  when the comparison includes one, leave `[DATASET_ARN]` `""` for all of them.
- The output bucket must be SSE-S3, not CMK-encrypted.
- `[JOB_NAME]` is a base name. Every submission appends an epoch and
  six-hex suffix, then writes under
  `[S3_OUTPUT_PATH]/<effective-job-name>/`. Submission, polling, score lookup,
  and the manifest all use those effective values, so rerunning cannot
  collide with an existing job or read a sibling job's scores. The SDK resolves
  them and the later cells read them back off the execution handle, which is why
  the manifest's `s3_output` is the job-scoped child prefix rather than the
  configured base.
- Score discovery accepts only a direct
  `run-*/eval_results/_scores.json` child beneath that job-owned prefix.
- The terminal `JobStatus` values are `Completed`, `Failed`, `Stopped` and
  `DeleteFailed`. This API never returns `Succeeded`; never wait on it.

**Confirming the model's license.** `[ACCEPT_EULA]` is `True` only after the
user accepts the candidate model's license terms in the conversation. The
template refuses any other value, so ask for every candidate, open or gated, and
in every mode. An open JumpStart base model or a fine-tuned model package is
hosted by a SageMaker AI recommendation job, which receives no license
acceptance from the evaluation job; the user's consent to use the model is still
needed, so ask for it the same way. An autonomous run of the iterative training
plan waits for this answer and never records it as waived. A request for the
evaluation, an instruction to skip confirmations, or an approval of the job or
of a recipe is not an acceptance. `build_config()` has no default for it and
raises if it is unset, so an unconfirmed run fails locally rather than
accepting a license on the user's behalf.

A gated JumpStart model is deployed first and evaluated as a deployed endpoint
(*Choosing the candidate*). `model-deployment` collects the user's explicit
acceptance before it deploys; reuse that acceptance and do not ask again after
the endpoint is deployed.

Show the terms, then ask:

- A `SAGEMAKER` candidate on a hub model (an open JumpStart base model, or the
  base model of a fine-tuned package): read `license`, `source_url`,
  `model_access`, and `eula_url` for that hub model from the
  `get_model_details.py` output of model-selection Step 4a. If it is not in the
  conversation, run
  `python3 model-selection/scripts/get_model_details.py <hub-name> <model-name> <region>`
  from the `aws-ai-ml/references/` directory.
  Show the license. When `license` is set: "This model is licensed under
  **{license}**. The license is published on the model's source page:
  {source_url}." When `license` is `null`, say the Hub document publishes no
  license for this model and the terms are on its source page, {source_url}.
  For a `gated` base model also show the EULA at `{eula_url}`; when `eula_url`
  is `null`, say the weights are in a gated SageMaker JumpStart bucket, the Hub
  document publishes no EULA text, and the terms are the license above. Never
  show `None` or an empty link as the EULA. For an
  `open` model, tell the user the evaluation needs their consent to use the
  model even though fine-tuning it needs none.
- A `BEDROCK` candidate: tell the user the model's use is subject to the
  Amazon Bedrock terms, and show the
  [AWS Service Terms](https://aws.amazon.com/service-terms/) link. The model is
  third-party when its provider is not Amazon: read `providerName` from
  `aws bedrock get-foundation-model --model-identifier <model-id> --region <region>`,
  with `<model-id>` the id without its inference-profile prefix (such as `us.`
  or `global.`). If that call fails, use the id's first segment
  after the prefix (`<provider>` in `us.<provider>.<model>`), and treat it as
  Amazon only when it is `amazon`. For a third-party model, also tell them it is subject to
  its provider's license agreement, and show the
  [third-party model license agreements](https://aws.amazon.com/legal/bedrock/third-party-models/)
  link.
- A deployed endpoint: first find the model it serves. Take it from the
  endpoint's deployment entry in `run-log.jsonl` when there is one. Otherwise
  run these reads, each with `--region <region>`:
  1. `aws sagemaker describe-endpoint --endpoint-name <endpoint-name>`, for
     `EndpointConfigName`.
  2. `aws sagemaker list-inference-components --endpoint-name-equals <endpoint-name>`.
     For each component, `aws sagemaker describe-inference-component
     --inference-component-name <component-name>` gives
     `Specification.ModelName`. A component with
     `Specification.BaseInferenceComponentName` hosts an adapter and names no
     model: describe that base component for the model, and tell the user the
     adapter was fine-tuned from it. With no components, `aws sagemaker
     describe-endpoint-config --endpoint-config-name <endpoint-config-name>`
     gives each variant's `ModelName`.
  3. `aws sagemaker describe-model --model-name <model-name>`, for `ModelArn`
     and the container (`PrimaryContainer` or `Containers`).
  4. `aws sagemaker list-tags --resource-arn <model-arn>`, for a tag ending in
     `jumpstart-model-id`.

  If a read fails (for example `AccessDenied`), tell the user which call failed
  and why, and treat that model as not identified. When the endpoint serves
  more than one model, show the terms of each and ask once for all of them.
  Then show terms by what the reads found:
  - A hub model (the deployment entry or the tag names one; for a fine-tuned
    model, its base hub model when the conversation or the deployment entry
    names it): show its license as the hub-model bullet above says. A
    `jumpstart-model-id` tag names a model in `SageMakerPublicHub`.
  - Any other model (a Hugging Face id in the container's `HF_MODEL_ID`, or
    the user's own artifacts and image): tell the user what the reads found
    (the model name, `HF_MODEL_ID` if set, the image and the artifact
    location) and that this skill has no published license for it. Ask them
    to accept that model's license terms, or to confirm they have the rights
    to evaluate it.
  - Nothing identified: ask the user to name the model, then ask them to
    accept its license terms.

  Identifying the model is not an acceptance: fill `[ACCEPT_EULA]` with
  `True` only on the user's answer.

⏸ Wait for the answer. If the user declines, stop: leave `[ACCEPT_EULA]`
`False` and do not submit; Cell 2 refuses it. Inside the iterative training plan
the run's `approval` entry with `gate` `EULA` for this model
is this acceptance; for a fine-tuned
candidate, the entry that names its base hub model is the acceptance. When it
exists, fill `True` without asking again; otherwise ask, and record the
acceptance that way.

The criteria (`EvaluationCriteria` v0.1.0) is registered in Hub and resolved by
`CreateJob`; the evaluation runtime writes the run summary record to
`run-*/eval_results/_run_summary_record.json`, which Cell 6 reads back through
`EXECUTION.run_summary()` — present that verdict rather than recomputing the bar, and
present the verdict rather than the job status. `CreateJob` runs a job that
submits no dataset on the criteria's `CustomBenchmark.Dataset`; the job's own dataset wins when it submits one. It does not read
the criteria's `OutputDataConfig`, so the job names its own output path; this skill also sends its dataset and, for a judge,
`judge_model`, which grades every built-in and `RewardPrompt` scorer of the criteria. A job can reach `Completed` with every sample not evaluable: a
`PerSamplePassConditions` expression that names a metric outside the scorer's
`OutputMetrics`, or a scorer that failed on the sample, decides nothing for it. Cell 6 then reports
`criteria_status` as `unevaluable` (every sample) or `partially_unevaluable` (some
samples) with a warning; tell the user the bar was not applied to those samples. Record
`"backend": "GenAIEvaluation"` in the manifest so a resumed session chooses the
right describe path.

Keep evaluation-job identifiers out of what the user sees. `JobName` and
`JobArn` are internal: the template holds them in notebook variables for the
`DescribeJob` wait and writes them to the manifest for resume, and they belong in
logs, never in the results table or the summary to the user; to point the user at
a job, offer to open it instead. What the user sees is the model-evaluation fields
only - the model identifier, the metric values (`accuracy`, `stderr`, and the
like), and the runtime criteria verdict. Identifiers the user acts on, such as the
criteria's Hub content ARN or a model package ARN, are shown verbatim.

### Verify leaderboard ingestion after a run

When a job that carried a leaderboard ARN reaches terminal `Completed`, verify that its results reached the leaderboard before presenting the final verdict:

1. Use `MlflowClient.search_runs` on the evaluation's MLflow experiment (`[MLFLOW_EXPERIMENT_NAME]`), filtering the run tag `mlflow.sagemaker.leaderboard.reference.evaluation_job_arn` to the completed job ARN. The matching run supplies `ModelRef`, `DatasetArn`, `EvalCriteriaArn`, the CandidateId outcome tag, and the region already recorded for the job.
2. Pass that run's tags and identifiers to `../leaderboard/scripts/list_candidates.py` `verify_candidate_ingested`, then report the returned state and next action from `../leaderboard/overview.md` § Verify ingestion.
3. When that reference returns `ingestion_failed`, offer its future-run permission repair or its confirmed one-run recovery; the user decides.

Skip this check when no leaderboard ARN was supplied, and for `Failed` / `Stopped` jobs, which never ingest.

`[CRITERIA_ARN]` is the hub-content ARN of the authored `EvaluationCriteria`,
registered in Hub by `eval-criteria` Step 6 and verified with `DescribeHubContent`.
Register it in the same account and region the job runs in: the job reads that
region's hub, so a criteria imported elsewhere does not resolve.
Every criteria registers in Hub — a `CustomBenchmark` whose scorer is a custom-scorer
`Evaluator` ARN or a `BuiltInEvaluator` built-in judge, or a `PublicBenchmark` — so this
field always carries the real registered ARN; never a placeholder and never an
identifier string. The service resolves the criteria and the evaluation runtime writes
the run summary record, which Cell 6 reads back.

**A job you submit, versus a script you hand over.** The rule above governs a job
*you* submit: do not call `CreateJob` with a guessed or invented ARN, because the
call either fails validation or runs against the wrong resource. It does not mean
you refuse to write code when a required value is still unresolved. When the user
has asked for a script to run themselves, write the complete script and carry each
unresolved required value as one clearly-marked fill-in constant at the top —
`CRITERIA_ARN = "FILL_ME"` and the like — naming, next to it, the step that
resolves it (`eval-criteria` for a criteria ARN, `ListModelPackages` for a
versioned model package ARN). Say in your reply which constants the user must fill
before the script will run. Withholding the script instead leaves the user with
nothing to run and nothing to correct, and a marked constant cannot reach the
service: the script stops at the guard the fill-in sits behind. Reserve "stop
before generating code" for the case where the *shape* of the script is still
unknown — no candidate type chosen, no evaluation method settled — not for a value
the user can paste in.

Read "never invent an ARN" and "never a placeholder" below the same way: do not
submit a fabricated ARN, and do not present a guess to the user as the real value.
A constant the reply plainly identifies as needing to be filled in is neither.
Several of these fields are routinely unresolved when the user asks for the script
— the two candidate model package ARNs, the criteria ARN, the execution role, the
leaderboard ARN, the judge model id — and a request for a script is not a request
to resolve them first. Send the script once the user approves the summary at the
end of this section, and do not offer to resolve them first instead.

**Placeholder mapping:**

Every placeholder below sits inside a quoted string in the template, so fill in
the bare value without adding quotes. The ones marked *bare literal* are the
exceptions: they are substituted into Python expressions, and quoting them sends
a string to the service, which fails validation.

| Placeholder             | Format / allowed values                                                                                                                                            | Example                                                                                 |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------- |
| `[REGION]`              | AWS region id the job runs in                                                                                                                                      | `us-west-2`                                                                             |
| `[JOB_NAME]`            | 1-45 char base matching `^[a-zA-Z0-9](-*[a-zA-Z0-9])*$`; each submission appends `-<epoch>-<6 hex>` to stay unique within the account and region                       | `demo-genai-eval`                                                                       |
| `[ROLE_ARN]`            | IAM role ARN the job assumes; needs the permissions for its candidate and scorer listed under *Execution role permissions*                                         | `arn:aws:iam::123456789012:role/SMExecutionRole`                                        |
| `[INFERENCE_PROVIDER]`  | `BEDROCK` or `SAGEMAKER`, per *Choosing the candidate*                                                                                                             | `BEDROCK`                                                                               |
| `[MODEL_ID]`            | `BEDROCK`: Bedrock cross-region inference profile id, `us.` or `global.` prefix (preferred), or a plain regional model id, taken from the live catalog (`../model-selection/references/bedrock-candidates.md`), never from memory. `SAGEMAKER`: the base model of a fine-tuned package, or an open JumpStart base model's hub-content Model ARN (never the bare JumpStart id); see *Choosing the candidate*. `""` for an endpoint | `us.amazon.nova-micro-v1:0`                                                              |
| `[INPUT_MODEL_PACKAGE_ARN]` | `SAGEMAKER` fine-tuned candidate only: the versioned model package ARN; requires `[MODEL_ID]`. `""` otherwise                                                  | `arn:aws:sagemaker:us-west-2:123456789012:model-package/my-group/1`                     |
| `[ENDPOINT_ARN]`        | `SAGEMAKER` deployed-endpoint candidate only: the endpoint ARN; names the candidate alone. `""` otherwise                                                          | `arn:aws:sagemaker:us-west-2:123456789012:endpoint/my-endpoint`                         |
| `[ACCEPT_EULA]`         | *Bare literal* `True` or `False`. `True` only after the user has accepted the model's license, per *Confirming the model's license* above                          | `True`                                                                                  |
| `[INFERENCE_PARAMS]`    | *Bare literal* dict of the decoding settings the user asked for, sent as `EvaluationCandidate.Models[0].InferenceParams`; `{}` when they named none. Read [Decoding Settings](references/decoding-settings.md) before filling it: it owns the names, accepted values, which take effect for each candidate, and what to tell the user before they confirm | `{"max_tokens": 4096}`                                                                  |
| `[CRITERIA_ARN]`        | Hub content JsonDoc ARN of the authored `EvaluationCriteria`, with an optional trailing `x.y.z` version. The registered criteria ARN for every benchmark (a `CustomBenchmark` scorer `Evaluator` or `BuiltInEvaluator`, or a `PublicBenchmark`) — never an identifier string and never a placeholder | `arn:aws:sagemaker:us-west-2:123456789012:hub-content/MyHub/JsonDoc/accuracy-bar/1.0.0` |
| `[DATASET_S3_URI]`      | `s3://` object (for example a `.jsonl` file) or prefix holding the evaluation records; required for every type, benchmarks included; no benchmark task file or task code | `s3://my-bucket/dataset/eval.jsonl`                                                     |
| `[DATASET_ARN]`         | Versioned hub-content DataSet ARN (trailing `x.y.z`) of the registered DataSet holding the `[DATASET_S3_URI]` records; the job then names the DataSet instead of the S3 path. The version is required, because lineage and the leaderboard match the DataSet by this exact ARN. For data a dataset-transformation or synthetic-data job produced, it is the `dataset_arn` of that job's result entry in `run-log.jsonl` (one per output for a split; take the evaluation split's). For a DataSet the user names, take its hub, name and version from its ARN (`hub-content/<hub>/DataSet/<name>/<version>`; ask for the hub if the user gives only a name) and run `aws sagemaker describe-hub-content --hub-name <hub> --hub-content-type DataSet --hub-content-name <name> --hub-content-version <version> --region <region>`; drop `--hub-content-version` when the ARN has no version, and the latest version is returned. It returns the versioned ARN as `HubContentArn`, and its `HubContentDocument` holds the S3 location for `[DATASET_S3_URI]` as `DatasetS3Uri` (or `DatasetS3Bucket` + `DatasetS3Prefix`). The service looks the DataSet up on the endpoint the job is submitted to, so a DataSet registered on another endpoint is not found. `""` when the records are not a registered DataSet, or per the same-form rule above. Never invent an ARN | `arn:aws:sagemaker:us-west-2:123456789012:hub-content/MyHub/DataSet/my-eval-set/1.0.0` |
| `[S3_OUTPUT_PATH]`      | `s3://` base prefix on an SSE-S3 bucket, not CMK-encrypted; each submission writes under its `<effective-job-name>/` child                                                             | `s3://my-bucket/eval-output/`                                                           |
| `[SAMPLE_RECORD_COUNT]` | *Bare literal* integer 1-50, or `None` to read the whole dataset                                                                                                   | `5`                                                                                     |
| `[JUDGE_MODEL_ID]`      | For a built-in LLM-as-Judge scorer: the judge model id as `references/supported-judge-models.md` resolves it for the job's region, sent as `EvaluationMethod.JudgeModelConfig.ModelIdentity.ModelId`; for a `RewardPrompt` scorer, the model its evaluator's `JudgeModels` names. The criteria names no judge, so the job grades every built-in and `RewardPrompt` scorer with this one. Leave `""` for a public benchmark or a Lambda Custom Scorer; an empty value is omitted | `us.anthropic.claude-haiku-4-5-20251001-v1:0`                                            |
| `[LEADERBOARD_ARN]`     | A SageMaker Customer Leaderboard ARN to auto-ingest results into. Always resolve it (mandatory step), but set `""` when the user has no leaderboard. Passed as the `sagemaker:leaderboard-arn` tag on the CreateJob request. Never invent an ARN; see [Leaderboard ARN Tag Propagation](references/tag-propagation.md#leaderboard-arn-tag-propagation) | `arn:aws:sagemaker:us-west-2:123456789012:leaderboard/my-leaderboard`                    |
| `[CUSTOMIZATION_TECHNIQUE]` | The technique a **fine-tuned model package** candidate was customized with: `SFT`, `DPO`, `RLVR`, or `RLAIF`. Passed as the `sagemaker:customization-technique` tag on the CreateJob request to label the leaderboard candidate. Set `""` for a base model, a deployed endpoint, or a Bedrock candidate, and whenever the technique cannot be resolved — never guess. See `references/tag-propagation.md` § Customization Technique Tag Propagation | `SFT`                                                                                   |
| `[PROMPT_TEMPLATE_ARN]` | The prompt template the candidate is evaluated with: the optimized prompt's Prompt Management version ARN, the `optimized_prompt_uri` of the prompt-optimization run's prompt `artifact` entry in `run-log.jsonl`, when this eval follows a PO run, else `""`. Passed as the `sagemaker:prompt-template-arn` tag on the CreateJob request; must be a full ARN. Never invent an ARN; see [Prompt Template ARN Tag Propagation](references/tag-propagation.md#prompt-template-arn-tag-propagation) | `arn:aws:bedrock:us-west-2:123456789012:prompt/WJIJ8C31CB:1` |
| `[RAG_CONFIGURATION_JSON]` | `""` for an evaluation without retrieval. For a candidate from `rag` (*Evaluating a candidate with retrieval*): a one-line JSON object with `knowledge_base_arn` (a Bedrock Knowledge Base ARN in `[REGION]`), `number_of_results` (integer 1-100) and, only when the user gave their own template, `rag_prompt_arn` (a versioned Bedrock prompt ARN in `[REGION]`, ending in `:<version>`). Unknown keys are refused. With a `Benchmark` criterion retrieval is not supported (*Evaluating a candidate with retrieval*): leave it unfilled and stop. It sits inside single quotes in the template | `{"knowledge_base_arn": "arn:aws:bedrock:us-west-2:123456789012:knowledge-base/KB12345678", "number_of_results": 5}` |
| `[MLFLOW_APP_ARN]`      | Required: the MLflow app (arn:...:mlflow-app/...) the run is tracked under. With a project active, its `MlflowAppArn` (`../projects/overview.md` § Cross-skill MLflow contract); with none, the app `../manage-mlflow/references/app-discovery-workflow.md` § Pick without asking returns, through that file's commands as written. Either way, check it before the first job as that file's § Usable before a job says (its `describe-mlflow-app` also gives the `Name` the configuration summary shows beside the ARN, so the user can change it). When there is no app, the project that the code-generation step sets up through `directory-management` creates one when a role is at hand (`../projects/references/project-lifecycle.md` § MLflow App; say so in the summary); with no project to set up, a project that could not create one, or a failed lookup, say the evaluation needs one, which the user names or creates with `manage-mlflow`, and stop before generating code. Never invent an ARN | `arn:aws:sagemaker:us-west-2:123456789012:mlflow-app/app-A1B2C3D4E5F6`                   |
| `[MLFLOW_EXPERIMENT_NAME]` | Required: the MLflow experiment in `[MLFLOW_APP_ARN]` the run is logged to, sent as `OutputDataConfig.MlflowConfig.MlflowExperimentName`. Every evaluation compared with this one uses the same name, so a baseline and its candidates sit in one experiment; without a name the service creates an experiment per job. For a candidate evaluated again (with retrieval, per *Evaluating a candidate with retrieval*, or rerun), the `mlflow_experiment_name` of the earlier evaluation's manifest, or the experiment its job logged to. When neither gives one, and for a new comparison, with a project active the project's name followed by `-evaluation`; with none, a short name for the use case followed by `-evaluation`. Letters, digits, `-` and `_` only, up to 256 characters. Never ask the user for it: the configuration summary shows it, so the user can change it | `my-project-evaluation` |
| `[PROJECT_ID]`          | The active SageMaker Project's `ProjectId`, passed as the `sagemaker:project-id` tag on the CreateJob request; `""` when no project is active. See [Project Tag Propagation](references/tag-propagation.md#project-tag-propagation) | `p-abc123def456` |
| `[PROJECT_DIR]`         | Local project directory the `manifests/` folder and the run log are written under                                                                                  | `./my-project`                                                                          |
| `[EVALUATION_ARN]`      | Set in Cell 1, used by Cell 8 only: the GenAIEvaluation job ARN the launch entry in `run-log.jsonl` holds, when a fresh session shows the results of a job it did not submit; `""` otherwise | `arn:aws:sagemaker:us-west-2:123456789012:job/demo-genai-eval-1730000000-a1b2c3` |
| `[RUN_LOG_FIELDS]`      | *Bare literal* dict of extra fields for the launch entry: inside a plan, the extra launch-entry fields the plan's step defines, other than `arn` (the run-log entry schema is `../directory-management/overview.md` § *Run Log*); `{}` when the plan defines none | `{"split": "test", "model_package": "arn:aws:sagemaker:us-west-2:123456789012:model-package/my-group/1"}` |

`[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]` and `[RUN_LOG_ITERATION]` are the run-log placeholders in `../directory-management/overview.md` § *Run Log*.

There is one transport: the SDK to SageMaker. The account must therefore be
enabled for the `GenAIEvaluation` job category - a non-enabled account is
rejected with `ValidationException: Unsupported job category`, which is
service-side enablement, not a template setting. Confirm enablement before the
run rather than probing by submitting a job.

Once the values are resolved, summarize them back to the user and wait for their
confirmation before emitting the filled template. Do not write the notebook or
script until they approve. This holds when the user has already given every value
and asked for a script to run themselves: the summary and their yes still come
first, and nothing that holds the filled template (the script, a draft of it, or a
fill script that writes it) is written in the same reply as the summary. When the
summary gives a cost, or the user asks for one, price the job with
`../pricing/references/training-pricing.md` (the model's evaluation rates, with the
dataset's input and output tokens) and an LLM-as-a-judge's judge with
`../pricing/references/inference-pricing.md`, and show each line as
`../pricing/overview.md` § *Rules* says: rate × quantity = total, a fixed charge on
its own line, and token counts called estimates unless a tokenizer counted them.

⏸ Wait for user approval.

## Running and stopping the job

**Running the script.** Never run it in the foreground; a run can take hours (this
replaces the foreground run in `../code_output_guide.md`). Run the unchanged script
in the background, logging to `<project-dir>/scripts/<script-name>.log`. The script
waits for the job and records its result. Check status with
`aws sagemaker describe-job --job-name <name> --job-category GenAIEvaluation --region <region>`;
`<name>` is the last segment of the ARN in Cell 3's launch entry. When the script
exits, report the results from its log. Then, for a `completed` job, when `specs/metric_plan.md` has a
`## Pending thresholds` section, follow `../eval-criteria/references/pending-thresholds.md`. If the turn ends first, or for *Start it but
don't wait*, tell the user the evaluation is running. If the script exits before the
job ends, collect the job as *Collect pending evaluations* describes.

**Reporting job status.** With several jobs, read each status from that job's own
`describe-job` and label it by job name; never infer one job's status or outcome from
another's. `Completed`, `Failed`, `Stopped` and `DeleteFailed` are terminal: a `Failed`
job never resumes, and its rerun is a new job. A job that is not terminal is reported
as its current status, with no prediction of how it will end.

**A failed job.** Quote its `FailureReason` as the service wrote it. A reason that
names the execution role or its trust policy maps to
`../sdk-getting-started/references/execution-role-setup.md` § Troubleshooting, and the
fix is the one its entry gives. Never name a service principal or IAM action that
neither that file nor the error text names. When no entry matches, report the error
as it is and propose no IAM change.

**Stopping a job.**

1. Confirm first: a stopped job cannot be resumed and produces no scores or verdict;
   rerunning bills a new job.

   ⏸ Wait for the user to confirm.

2. Run `aws sagemaker stop-job --job-name <name> --job-category GenAIEvaluation --region <region>`.
   The service also stops the recommendation job and endpoint serving a JumpStart
   or fine-tuned candidate.
3. Check `describe-job` until the job is terminal; a stop can take over an hour, so
   after a few checks, hand off. A stopped job can end `Failed`: report that status,
   its `FailureReason`, and that a stop was requested.
4. With no script waiting, record the result as *Collect pending evaluations*
   describes.

**Hosting failure while the service hosts the candidate.** When an evaluation
reaches terminal `Failed`, read `references/hosting-fallback.md` and apply its eligibility
check. Only a failed AI recommendation job that hosted a JumpStart base model or a fine-tuned
model package enters that workflow; every other failure is reported normally. When a resumed project has an `incident` / `recorded`
entry with `symptom` `service_hosting_failure` or `service_hosting_capacity` and no closing decision, resume that reference from
its *Resume This Recovery* state table instead of starting another fallback. Its closing decisions
are `wait`, `quota-help`, `endpoint-deleted` and `endpoint-kept`.

## Workflow

### Step 0: Check for evaluation criteria

For an evaluation inside the iterative training plan, enter `references/eval-criteria-input.md` Step A's registered-run branch (the run's `register-evaluation-criteria` entry) whether or not a criteria file exists. For other evaluations, follow the branches below.

Look for a `specs/evaluation_criteria_v*.json` file (the highest version is the current bar) in the project directory (produced by the `eval-criteria` skill). This is the authored quality bar and it pre-answers several of the questions below.

- **If the user asks to change the criteria:** follow `../eval-criteria/references/criteria-change.md`, then continue with the branch below.
- **If it exists:** read `references/eval-criteria-input.md` and follow it — starting with Step A, which resolves the registered criteria for every evaluator type. The bar holds **one benchmark and its scorers**, which decide the evaluation type and run as one evaluation (Step B). Derive the evaluation type, evaluator, and metric(s) from that criteria, carry the thresholds forward for the results comparison, and continue the workflow below, skipping any step whose answer the criteria already provides. The configuration summary names the criteria and its version, which the user can change through `../eval-criteria/references/criteria-change.md`, and the plan's pending thresholds, which this evaluation does not gate on.
- **If only `specs/metric_plan.md` exists (no criteria file):** the metrics were planned but the bar was never authored. Read `../eval-criteria/overview.md` and follow it to author the bar from the plan, then return here and follow the branch above.
- **If neither exists:** do not proceed without a registered criteria: the job always
  needs a criteria ARN. Hand off to `../eval-criteria/overview.md` and offer the user
  a choice between two options. One option is to **author the quality bar first**:
  eval-criteria reads the use-case spec's Success Tenets, recommends the evaluator
  type, resolves the evaluator, and writes the CEL threshold as a versioned
  `specs/evaluation_criteria_v*.json`. The other is a **criteria without a bar**: the
  same benchmark and scorers with no pass conditions, so the run reports scores with
  the verdict `NONE` and no pass/fail verdict. A bar is added later as a new criteria
  version. Resume this Step 0 once the criteria file exists. Describe both options and
  let the host render the choice; never invent a threshold or a criteria ARN to fill
  the gap.

  ⏸ Wait for user.

### Step 1: Determine evaluation type

**If the evaluation type is already set** — the user named it, or `plan.md` records it — confirm that evaluation type with the user.

⏸ Wait for confirmation. If confirmed → go to Step 2.

**Otherwise,** ask the user to choose the evaluation type; do not recommend one (see below):

- **LLM-as-Judge** — an LLM grades your model's responses
- **Custom Scorer** — scoring by a Lambda function (a ready-to-use scorer or your own logic)
- **Benchmark** — a standard benchmark (MMLU-Pro or GPQA Diamond) scored on your copy of its records

Also offer "help me decide" for a user who is not sure.

⏸ Wait for user.

- If user picks one → go to Step 2.
- If user indicates uncertainty, by saying something like "help me decide," "whatever you think," "I'm not sure" → do not choose an eval type here. The evaluator type is a consequence of the metrics the evaluation must compute, so it is decided while authoring the metric plan (`specs/metric_plan.md`): `eval-criteria`'s `metric-derivation.md` derives the scorers from the use case's Success Tenets (and states that cost and latency are not eval criteria). If `specs/metric_plan.md` already exists, read it and take the evaluator type it records. If it does not, hand off to `../eval-criteria/overview.md` to author it, then return here with that evaluator type.

  You MUST NEVER make an eval-type recommendation on your own — it follows from the metric plan.

### Step 2: Validate and hand off to evaluation workflow

Before reading the reference file, validate that the chosen evaluation type is compatible with the user's situation.

#### LLM-as-Judge validation

1. **What model type are we evaluating?** LLM-as-Judge is not supported for Nova models. To determine model type:
   - If you have the **training job name or ARN**, run `aws sagemaker list-tags --resource-arn <training-job-arn>` and look for the `sagemaker-studio:jumpstart-model-id` tag. Contains "nova" → Nova. Anything else → OSS.
   - If you have a **Model Package ARN**, run `aws sagemaker describe-model-package --model-package-name <arn>` and check the model description or source tags.
   - If neither is available, ask the user.
2. **Does the user have an evaluation dataset?** LLM-as-Judge requires one.
3. **Is the candidate supported?** LLM-as-Judge runs for four candidate forms — a Bedrock model, an existing SageMaker endpoint, an open JumpStart base model with an evaluation hosting artifact, and a fine-tuned model package. A gated JumpStart model is first deployed and then uses the endpoint form. For a qualifying open JumpStart base or fine-tuned candidate the service provisions a GPU endpoint for the run and can take over an hour; see *Candidate and scorer support* and tell the user.

#### Custom Scorer validation

1. **Does the user have an evaluation dataset?** Custom Scorer requires one. (Works with both OSS and Nova models, though for Nova only custom lambdas are supported.)

#### Benchmark validation

1. **Is the benchmark supported?** The GenAI Evaluation job runs `mmlu_pro` and `gpqa_diamond` only. For any other benchmark, say it is not available on this path and offer one of these or a Custom Scorer.
2. **Does the user have the benchmark's records in S3?** A dataset is required, in the format `references/benchmark-evaluation.md` gives for the chosen benchmark.

---

If validation fails, tell the user which requirement(s) aren't met and offer alternatives:

> "[Evaluation type] won't work because [reason]."

If the failure reason was lack of an eval dataset, inform the user that this skill's evaluation workflows require one, but do not dead-end the conversation. Offer to build one first from their own data or a public benchmark they name with `../planning/references/eval-dataset-construction-plan.md`, in a project folder of its own; once it freezes, return to Step 2 with the registered dataset.

If the failure reason is something else, offer to help them pick a different evaluation type.

⏸ Wait for user.

If they say they do want help choosing a different eval type → the evaluator type follows from the metric plan: read `specs/metric_plan.md` if it exists, otherwise author it via `../eval-criteria/overview.md` (its `metric-derivation.md` derives the evaluator from the use case's Success Tenets), then return here.

If validation passes, read the corresponding reference file:

| User chose    | Read                                     |
| ------------- | ---------------------------------------- |
| LLM-as-Judge  | `references/llmaaj-evaluation.md`        |
| Custom Scorer | `references/custom-scorer-evaluation.md` |
| Benchmark     | `references/benchmark-evaluation.md`     |

Follow the reference file's instructions from the beginning for the
type-specific setup (dataset, evaluator, judge or scorer configuration).

All types are submitted as the GenAI Evaluation job through
`code_templates/genai_evaluation_sdk.py`: each type's reference file runs the
type-specific setup (dataset, criterion, judge or scorer) and then fills that
template. For a comparison between models, fill it once per model.
The type-specific validation above applies to every type regardless.

## Inside the iterative training plan

Which evaluations the plan runs is defined by that plan. Each fills
`code_templates/genai_evaluation_sdk.py` with the run's registered scorer, and
`[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` and `[RUN_LOG_FIELDS]` that plan defines. The plan's **Prepare evaluation file** stage
supplies the file: query/response rows, the SageMaker AI Evaluation format, with
split tags and the run's row id in each gold payload, test rows included (I10). The
job takes the file as it is; its per-split scores come from the GapAnalysis job that names it (*Handoff rule* below; which job, *Which ARNs each kind of job sends* in `gap-analysis/references/io-contract.md`). For an evaluation collected at **Finalize run**, start it without waiting; the launch entry marks it pending.

**Collect pending evaluations.** A pending evaluation is a `job` entry with status
`launched` and no result entry for the same `arn`. Collect it, never relaunch it.
Read `JobStatus` from the GenAIEvaluation job ARN the launch entry holds (written by
`code_templates/genai_evaluation_sdk.py`) with `aws sagemaker describe-job
--job-name <name> --job-category GenAIEvaluation --region <region>` (the name is the
last segment of the ARN). Terminal values map to `--status` `completed`
(`Completed`), `stopped` (`Stopped`), or `failed` (`Failed`, `DeleteFailed`). Once
it is terminal, run the writer (`../directory-management/overview.md` § *Run Log*)
with `--kind job`, the launch entry's `step` and `iteration`, its `--arn`, and that
`--status`. A job still running stays pending. For a `completed` job, when `specs/metric_plan.md`
has a `## Pending thresholds` section, follow `../eval-criteria/references/pending-thresholds.md`.

**Read a collected job's scores through a handle rebuilt from the job, and call
`refresh()` before `scores()`.** Build `GenAIEvaluationExecution(job_name=<name>,
s3_output_path=<prefix>, region=<region>)` from
`sagemaker.train.evaluate`. A handle built from a name has no status until `refresh()` reads it, and
`scores()` checks the status the handle holds rather than asking the service, so
without `refresh()` it refuses a job that `describe-job` reports `Completed`
("job '<name>' is 'unobserved', not 'Completed'"). `<prefix>` is the job-scoped
output prefix: `OutputDataConfig.S3OutputPath` inside the `JobConfigDocument` JSON
string that the same `describe-job` returns (the configured `S3_OUTPUT` with the job
name appended). The bare `S3_OUTPUT` does not work: `scores()` and Cell 6's
`run_summary()` read only `run-*/eval_results/` directly under the prefix
on the handle.

With several jobs pending, read each status from that job's own ARN and label it by
job name; never infer one job's status from another's. Report every terminal
status, with the `FailureReason` of any `Failed` or `DeleteFailed`. When a launch entry has
`hosting_incident_id` or `capacity_incident_id`, follow `references/hosting-fallback.md` Step 4 for every terminal result,
including endpoint cleanup; do not apply eligibility again. For any other `Failed` job, apply that
reference's eligibility check before ending collection.

## Evaluation output layout (the row-wise scored report)

An evaluation job writes two kinds of per-example output to the eval S3 output location. Know which is which, because the downstream handoff depends on it:

- **`inference_output.jsonl`** — raw generations only: `prompt` / `inference` / `reference`. **No score.** Consuming this forces whoever reads it to re-run the scorer client-side, which bypasses this skill's scoring contract. It is not the handoff to gap-analysis.
- **The row-wise scored report — `details_*.parquet`** — one row per example carrying the **scorer's own per-row score/verdict** (e.g. `exact_match`) **alongside** the job's own row id, the `split` tag, and prompt/inference/gold.

The report lands under a timestamped prefix (note: the `additonals3data` segment is spelled that way in the actual eval output — it is not a typo to "fix" in a glob), nested under the evaluation pipeline's own output prefix:

```
.../output/output/eval-<model>/eval_results/details/additonals3data/{yyyy-MM-ddThh-mm-ss.ffffff+ZZ-ZZ}/details_<scorer>|<task>|<n>_{timestamp}.parquet
```

A real full path, for example:

```
s3://sagemaker-us-west-2-<account>/auto-customize/hotpotqa-auto-customize-20260916-145003/iter_0/eval/base_seed_dev/pipelines-5q2xv0gwqldh-EvaluateBaseModel-dYVdw3Z30K/output/output/eval-huggingface_vlm_qwen3_5_4b-jo-yjisr/eval_results/details/additonals3data/2026-09-17T18-35-39.497884+00-00/details_custom|gen_qa_gen_qa|0_2026-09-17T18-35-39.497884+00-00.parquet
```

**Evaluation results.** The GenAI Evaluation job also keeps every scored row under
`ServiceOutput.EvaluationResultsOutputPath`, the S3 prefix that holds `events.parquet`, `spans.parquet`,
`samples.parquet` and `run_summary_record.json`. An `EvaluationCriteria` 0.1.0 job no longer uploads
its `.eval` logs. Inside the iterative plan each row carries the run's id and split in the gold payload
the plan's evaluation file puts there. The client
hands the job, not these files, to gap-analysis (*Handoff rule* below).

**Handoff rule.** Hand gap-analysis the completed GenAIEvaluation job's ARN, never a local file: the GapAnalysis job reads its scored rows server-side and returns per-split scores, failing rows and passing ids; the client never downloads or reads the job's rows (`gap-analysis/references/io-contract.md`). The scorer's per-row verdict is authoritative — the service reads it and nothing recomputes the score. Rows join on the row id they carry, never on prompt text. Every evaluated row must carry its split; outside the iterative plan, *Use outside the plan* in `gap-analysis/overview.md` says how to tell whether the file is tagged and, when it is not, has a tagged copy made and evaluated again.
