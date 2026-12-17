# Model Deployment

Identifies the correct deployment pathway based on model characteristics and generates deployment code. Also provides inference optimization sub-workflows for benchmarking endpoint performance and getting deployment recommendations (Step 0), and carries monitoring and alarm sub-workflows for a deployed endpoint (Step 7), the shadow-testing sub-workflow for an existing endpoint (Step 8), and autoscaling for a real-time endpoint (Step 9).

## Scope

### Deployment (Steps 1–6b)

This reference supports four families of deployment:

1. **Fine-tuned OSS models** that were fine-tuned through **SageMaker Serverless Model
   Customization** (LoRA) → a SageMaker Multi-Adapter Endpoint (inference components), or a
   single-model real-time endpoint (the model on its production variant).
2. **Fine-tuned Nova models** that were fine-tuned through **SageMaker Serverless Model
   Customization** (LoRA) → a SageMaker real-time endpoint (the model on a variant, no inference
   components).
3. **Open-weight foundation (base) models from SageMaker JumpStart** → a SageMaker real-time
   endpoint, or an asynchronous endpoint (`references/async-inference.md`). This path deploys the config the **model-selection** reference resolved (a flat dict with `model_id`, `instance_type`, `inference_config_name`, etc.) — not a training job.
4. **Models that Bedrock already hosts** → nothing to deploy; see `references/bedrock-hosted-model.md`.

### Monitoring and Alarms (Step 7)

Online model-quality monitoring and CloudWatch alarms for a deployed SageMaker endpoint. A monitoring configuration (`ModelMonitorConfig`) samples the endpoint's captured inference traces on a schedule and scores them against a monitoring criteria (an `EvaluationCriteria` quality bar with scorers and per-sample conditions only, `../eval-criteria/references/monitoring-criteria-schema.md`); results land in CloudWatch. The sub-workflows live in `references/model-monitoring/`:

| Sub-workflow                                 | Purpose                                                                                                                                                         |
| -------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Check monitoring status**                  | Whether an endpoint is monitored, by which configurations, and in what state                                                                                    |
| **Turn on monitoring**                       | Create a monitoring configuration: criteria, schedule, sampling, role                                                                                           |
| **Diagnose monitoring**                      | Why a configuration is failed, stuck, paused, active without results, or not shown in CloudWatch Omni                                                           |
| **Offer monitoring**                         | After a deployment (Step 6b): the hand-off fields, and the offer                                                                                                |
| **Change or turn off monitoring**            | Edit, pause, resume or delete monitoring; revise its bar                                                                                                        |
| **Read monitoring results**                  | What the scheduled runs found: per-run counts and pass rates, the trend, and the lowest-scoring traces                                                          |
| **Put flagged traces into a dataset**        | The traces monitoring flagged, with their prompts, responses, and scores, as a SageMaker dataset: the traces the user named, or every trace a criteria failed   |
| **Create, change, remove or restore alarms** | CloudWatch alarms on a configuration's pass rate or scored-trace count, or on the endpoint's latency, errors, or utilization, optionally notifying an SNS topic |

### Shadow Testing (Step 8)

Adds a shadow model (a fine-tuned OSS model from SageMaker Serverless Model Customization, or a JumpStart base model) to an existing single-model real-time endpoint as its shadow variant. The shadow gets a copy of production requests; customers get only production's responses. The files are in `references/shadow-test/`:

| Sub-workflow                 | Purpose                                                                                                                                                                    |
| ---------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Start a shadow test**      | From an endpoint, a fine-tuned model or a JumpStart base model: suggest production and the shadow model, then add the shadow with one monitoring configuration per variant |
| **Check, update or stop**    | Show a test's status, change its shadow model, instance type, count or shadow traffic rate, or stop it                                                                     |
| **Promote the shadow model** | Replace production in place, or host the shadow model on a new endpoint, and clean up the test                                                                             |

### Autoscaling (Step 9)

Target-tracking autoscaling for a single-model real-time endpoint or an inference component, offered once a new endpoint is InService (or in its configuration summary when the user raised scaling), or on request for an existing one: `references/autoscaling.md`.

### Inference Optimization (Step 0)

This reference also provides two independent optimization sub-workflows:

| Sub-workflow        | Purpose                                                                               | Model Requirements                                                                                     |
| ------------------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| **Benchmarking**    | Measure inference performance (latency, throughput) on an existing SageMaker endpoint | Any model on a SageMaker Managed Inference endpoint (see _Optimization applicability_ below for scope) |
| **Recommendations** | Find the best instance type, serving config, and optimizations for deploying a model  | OSS base models, and a LoRA adapter while it is being deployed (no Nova)                               |

**Optimization applicability** (where these validated sub-workflows apply — outside these bounds the sub-workflow can't help, but you can still assist from general AWS knowledge or other references; don't tell the user it's impossible):

- **Regions**: us-east-1, us-west-2, us-east-2, ap-northeast-1, eu-west-1, ap-southeast-1, eu-central-1. This list may change — confirm current availability in the [SageMaker AI Region availability docs](https://docs.aws.amazon.com/sagemaker/latest/dg/regions-quotas.html). This is the single source of truth for optimization region availability; other optimization references defer to this list.
- **Benchmarking**: SageMaker Managed Inference endpoints — OpenAI ChatCompletions-compatible out of the box, plus custom (non-OpenAI) formats via template mode. This is the single source of truth for benchmarking scope; other references defer here. Bedrock and SageMaker HyperPod use different hosting stacks — this workflow cannot benchmark them, so do **not** search for or attempt to benchmark Bedrock/HyperPod endpoints; if asked, explain the scope and offer general-knowledge guidance (e.g. bedrock-runtime metrics / CloudWatch) or benchmarking on a SageMaker endpoint instead.
- **Recommendations**: OSS base models in HuggingFace format, and a LoRA adapter with its base model while that adapter is being deployed (not Nova; deploys to SageMaker endpoints).

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Deploying models fine-tuned outside SageMaker Serverless Model Customization (e.g., HyperPod-trained, BYO container, HuggingFace-trained models)
- Deploying Full Fine-Tuned (FFT) models
- Deploying from a model package ARN whose training job cannot be found, on a pathway that needs the training job (see Step 1)
- Deploying a JumpStart foundation model to Bedrock (via Bedrock Marketplace or Custom Model Import)
- Deploying a fine-tuned model to Bedrock (Custom Model Import or a Bedrock custom model)
- Traditional ML deployments (XGBoost, scikit-learn, BYO inference containers)
- HyperPod deployment
- Dashboards on the metrics monitoring publishes
- Alarm requests outside [the alarm workflow's validated scope](references/model-monitoring/alarm-workflow.md#out-of-scope)
- Choosing or setting up the IAM role that monitoring itself runs under (`RoleArn` on a monitoring configuration)
- Monitoring a Bedrock-hosted model as the target (the `BedrockModel` form of `MonitoringSource`). The monitoring API accepts one, so say that it is supported, and give what it takes (this may change). Set it up with a direct `aws sagemaker create-model-monitor-config` call, on the conditions of the item of this list that begins "Monitoring with an evaluation criteria": the user first approves the summary of `references/model-monitoring/create-workflow.md` Step 2.
  - **Target:** `{"BedrockModel": {"ModelId": "<model-id>", "RequestMetadata": {"<key>": "<value>"}}}`, where `RequestMetadata` is optional. A run scores the calls logged with that `modelId`, so take the id as the invocation log records it: offer the ids that a Logs Insights `stats count(*) by modelId` over a recent window of the log group returns.
  - **Traces:** the account's Bedrock [model invocation logs](https://docs.aws.amazon.com/bedrock/latest/userguide/model-invocation-logging.html) in CloudWatch Logs. Create is refused unless invocation logging has a CloudWatch Logs destination in the account and Region, and the caller needs `bedrock:GetModelInvocationLoggingConfiguration`. The log group is the one that configuration names (step 2 of `../data-discovery/cloudwatch-extraction/references/log-group-resolution.md` § Bedrock model-invocation logs). It holds the prompts and responses of every Bedrock model call in the account and Region: say so, and turn logging on or change it only on the user's yes. Say with that ask that the setting is one for the whole account and Region, that CloudWatch Logs bills for ingesting and storing every logged call, that a changed destination moves the log for its other readers, and how to reverse it: `aws bedrock delete-model-invocation-logging-configuration` turns logging off again, and putting the earlier configuration back undoes a change.
  - **Monitoring role:** besides what it needs for any target, it must be able to read the logging configuration and that log group, and to write its results there: `logs:StartQuery`, `logs:CreateLogStream` and `logs:PutLogEvents` on that log group, and `logs:GetQueryResults` and `bedrock:GetModelInvocationLoggingConfiguration`, which take no resource.
  - **Request metadata:** `RequestMetadata` narrows a run to the calls sent with the same Bedrock [`requestMetadata`](https://docs.aws.amazon.com/bedrock/latest/userguide/cost-mgmt-request-metadata.html) entries. Only Converse and ConverseStream calls can carry them, so under such a filter no InvokeModel call is scored, nor any call sent without the entries: leave the filter out when the traffic is InvokeModel.
- Classic SageMaker Model Monitor schedules (`list-monitoring-schedules`, data-quality and drift baselines on captured data)
- Data capture to S3 (`DataCaptureConfig`) on a new endpoint (Step 4b says why)
- Changing the capture setting of an existing endpoint, other than the trace capture a shadow test sets, keeps or restores (Step 8)
- Restoring a replaced inference component's previous model when no earlier deployment entry in the run log records it
- Deploying a fine-tuned OSS model to a single-model real-time endpoint when its training wrote no merged weights
- Replacing the model on an existing single-model real-time endpoint, other than promoting a shadow test's shadow model (Step 8)
- The limits `references/shadow-test/start-workflow.md`, `references/shadow-test/manage-workflow.md` and `references/shadow-test/promote-workflow.md` list for a shadow test
- Fallback instance types (instance pools) on an existing endpoint (`add`, `replace`) or on a Multi-Adapter
  Endpoint from a full fine-tune, or a deployment on an instance type its configuration does not publish (OSS `INSTANCE_OVERRIDE`, JumpStart
  `DEPLOY_INSTANCE_TYPE`)
- Deploying a fine-tuned OSS or Nova model in another region after a capacity error (a JumpStart base model
  can fall back to another region as `references/cross-region-fallback.md` says)
- Monitoring an endpoint outside the project's region (the region in the active project's `ProjectArn`, else the session region)
- Restoring an unpinned criteria selection after a monitoring update (the registered-criteria route owns the unpinned-reader limit)
- Autoscaling requests outside [the autoscaling workflow's scope](references/autoscaling.md#out-of-scope), such as a serverless or asynchronous endpoint, or scaling a Multi-Adapter Endpoint to zero. For an asynchronous endpoint, also the operations that `references/async-inference.md` lists in its Out of Scope
- Monitoring with an evaluation criteria as it is, or with any other document that is not a monitoring criteria (`../eval-criteria/references/monitoring-criteria-schema.md` § Definition). In Steps 7B and 7D a monitoring criteria is authored instead, and the monitoring templates stop on the criteria itself. Before any best-effort create or update with one (a direct `aws sagemaker create-model-monitor-config` or `update-model-monitor-config` call outside the templates, made only after the user approves the summary that Step 2 of `references/model-monitoring/create-workflow.md` or `references/model-monitoring/change-workflow.md` shows, with its cost and undo; a direct call writes no run-log entry and makes no project link, and the summary says so), say that the service may accept a configuration whose criteria online evaluation cannot run, and that its runs may then fail; this may change

Criteria editing and removal limits are owned by `../eval-criteria/overview.md`; its registered-criteria and removal procedures handle those requests.

## Prerequisites

- The SDK environment has been verified (SDK version, region, execution role). If not done, activate the `sdk-getting-started` reference first. A Bedrock-hosted model (Step 1) needs neither.
- The AWS lookups below are AWS CLI commands; the AWS MCP server is recommended but not required.

---

## Workflow

**Where to start.** Select the workflow from the user's intent:

- An `evaluation-hosting-fallback` handoff: Steps 1–6b for the same JumpStart
  model or fine-tuned model package, directly. Never enter Step 0B or offer another AI Recommendation Job,
  because that job is the hosting mechanism this handoff replaces. A fine-tuned package deploys
  a `new` single-model real-time endpoint without the Step 3 question; when Cell 4 of
  `references/deploy-oss-sagemaker.md` raises "No merged weights", return to the failure branch
  of `../model-evaluation/references/hosting-fallback.md` Step 3 instead of offering a
  Multi-Adapter Endpoint. Once the endpoint reaches
  `InService` and its deployment entry is recorded, skip the monitoring offer and return to
  `../model-evaluation/references/hosting-fallback.md` Step 4.
- Deployment: Steps 1–6b. A capacity failure enters `references/capacity-error.md` (for a deploy onto a reservation, `references/reserved-capacity.md` Step 4 instead).
- Optimization: Step 0, only for the optimization requests that step names.
- Monitoring requests, including account-wide status, quality-bar changes and endpoint alarms (the alarm workflow owns inference-component coverage and choices): Step 7's intent index. This covers whether answers are scored and how their quality is tracked.
- Shadow tests: Step 8. An alarm during a test is Step 7G: on production's variant, or on either variant's monitoring configuration.
- Autoscaling an endpoint, or changing, showing or turning off its scaling: Step 9.
- Current serving health (errors, latency, instance count or container logs): `endpoint-diagnostics`. Setting an alarm on those metrics is Step 7G. For a request spanning both, use both references. A request to an endpoint that exists, or the queue or the results of an asynchronous endpoint: `references/async-inference.md`.
- A question on whether the account's quota covers a new endpoint, with no deployment: Steps 1 and 2 of `references/endpoint-quota.md`, with the instance types and the count the user names. These steps deploy nothing.

### Step 0: Optimization

Optimization has two sub-workflows: **benchmarking** (measure latency/throughput on an existing endpoint) and **recommendations** (find the best instance + serving config before deploying).

**Constraints — when the optimization sub-workflows don't apply.** These bound the _validated benchmark/recommendation workflows only_ — they don't limit deployment. If a constraint rules optimization out, skip the offer and continue with the deploy pathway (Step 1); if the user explicitly asked to optimize something out of scope, say the workflow can't drive it and help from general AWS knowledge instead — never a dead-end.

- **Benchmarking** applies to SageMaker Managed Inference endpoints only — **not** Bedrock or HyperPod (see _Optimization applicability_ above for the canonical scope + the don't-search directive).
- **Recommendations** cover **OSS base models**, and a **LoRA adapter** with its base model only while that adapter is being deployed: go to Step 1 with the request, and Step 2 of `references/deploy-oss-sagemaker.md` answers it. They do not cover **Nova** or proprietary models. They produce a config that deploys to **SageMaker endpoints, not Bedrock**. (A model that's already deployed to a SageMaker endpoint can still be **benchmarked**, regardless of how it was built.)
- The **region** isn't in the supported list (see _Optimization applicability_ above).

Deploying a fine-tuned model to Bedrock, and HyperPod deployment, have no validated workflow in this reference at all (see Out of Scope).

**When to enter Step 0:**

- They asked to **benchmark**, **optimize**, **compare** runs, **load-test**, or measure performance → go straight to the sub-workflow.
- They stated a **performance / cost / latency / throughput goal** for a _new_ deployment (e.g. "find the cheapest instance", "hit p99 under 200ms") → go to Step 0B (Recommendations). The use-case spec's **Optimization goal** or **Latency limit** alone is not this cue.
- They asked for an **AI Recommendation Job**, or a cheaper or faster configuration for a model **already on an endpoint** (right-sizing) → go to Step 0B (Recommendations).
- They picked the **AI Recommendation Job** at the instance confirmation of `model-selection/references/select-for-deployment.md` Step 5A → Step 1 sends the JumpStart base model to Step 0B. After a decline at Step 5A, deploy without the job unless the user later asks for one.
- They said yes to the **AI Recommendation Job** at the hosting-configuration choice of `references/deploy-oss-sagemaker.md` Step 2 → that step sends the LoRA model to Step 0B.
- Otherwise (plain "deploy my model" / "create an endpoint" / "make it available" with no perf or cost cues) → go to Step 1. The AI Recommendation Job is then offered where the instance type is chosen: for a JumpStart base model at model selection's instance confirmation (`model-selection/references/select-for-deployment.md` Step 5A), and for a LoRA model at Step 2 of `references/deploy-oss-sagemaker.md`.

**Route to the sub-workflow that fits what they have:**

- They have an **endpoint** (or just created one) and want to measure it, load-test it, run it on their own dataset/traffic, or compare runs → **Step 0A: Benchmark**.
- They have a **base model to deploy** (or a performance goal to hit) and want the best config first → **Step 0B: Recommendations**. The job takes an OSS base model from either source: the user's own **HF-format weights in S3**, or a **JumpStart base model** (via `from_jumpstart_config` + `build()`; works for ungated models — a gated one fails with _Access denied_, so stage its weights to S3 instead). For a HuggingFace-Hub model that isn't on JumpStart, first stage it to S3 (see `references/optimization/huggingface-to-s3.md`), then run recommendations on the S3 copy.
- They have an **endpoint** and want a better instance type or serving configuration for the model on it → **Step 0B: Recommendations**, with the model and workload taken from the endpoint (`references/optimization/workload-from-endpoint.md`).

#### Step 0A: Benchmark an Existing Endpoint

Read `references/optimization/benchmark-workflow.md` and follow its instructions.

#### Step 0B: Get Deployment Recommendations

Read `references/optimization/recommendation-workflow.md` and follow its instructions.

When the user picked the AI Recommendation Job for this hand-off at Step 5A of
`model-selection/references/select-for-deployment.md`, and deployment has not yet continued at Step 2 for it, run
the job as § Job Picked at Model Selection of `references/optimization/recommendation-workflow.md` says. When the
user said yes to it at Step 2 of `references/deploy-oss-sagemaker.md`, and the job has not yet run for that yes,
run it as § Job Picked for a Fine-Tuned Model of `references/optimization/recommendation-workflow.md` says.

#### Optimization reference index (load only what the intent needs)

The `references/optimization/` folder has several files — **read only the one(s) for the current sub-workflow**, not all of them:

| Intent                                                   | Read                                                                                          |
| -------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| Benchmark an endpoint / load test                        | `references/optimization/benchmark-workflow.md` (know-how in `benchmarking-guidance.md`)      |
| Present / compare benchmark results                      | `references/optimization/interpreting-results.md`                                             |
| Get deployment recommendations                           | `references/optimization/recommendation-workflow.md` (options in `recommendation-options.md`) |
| Size recommendations from a model already on an endpoint | `references/optimization/workload-from-endpoint.md`                                           |
| Deploy a recommendation's ModelPackage                   | `references/optimization/recommendation-deploy.md`                                            |
| Deploy a HuggingFace-Hub (non-JumpStart) model           | `references/optimization/huggingface-to-s3.md`                                                |

---

### Step 1: Identify the Model and its Source

First determine which family this is. When the leaderboard hand-off or the user's request already names the model, take the family from it; otherwise ask the user:

- **Bedrock-hosted model** — the user wants to call a model that Bedrock already hosts (Claude, a
  Nova base model, Titan, a Bedrock model ID such as `anthropic.claude-...` or an inference profile
  ID such as `us.anthropic....`) and is not fine-tuning it. There is nothing to deploy. Read
  `references/bedrock-hosted-model.md`, follow it, and stop. Do not continue to Step 2. If the user
  asks to deploy it to an endpoint, asks to host it on SageMaker, or gives a JumpStart model ID, use the
  JumpStart path instead.
- **JumpStart foundation (base) model** — the user wants to deploy an open-weight foundation model
  from SageMaker JumpStart (e.g. "deploy the Qwen3 0.6B JumpStart model", names a JumpStart model
  id, or asks for a base foundation model). There is **no training job**. The deployment config
  (`model_id`, `instance_type`, `inference_config_name`, etc.) comes from the **model-selection**
  reference — do not re-derive it; Step 5A of `model-selection/references/select-for-deployment.md`
  starts from the model's endpoint config (`model-selection/overview.md` Step 3B, _The endpoint config_). The `role_arn` and region are owned by this reference, not
  model-selection, and there is no training job to extract them from: take them from the
  conversation or `sdk-getting-started`, otherwise discover them as Steps 2–3 of
  `references/deploy-jumpstart-sagemaker.md` describe. Then proceed to Step 2, or to Step 0B first when Step 0B's condition holds. Do not look for a training job.
- **Training Sessions weight snapshot** — the user has a completed final `sampler_path` model-package ARN. There is no training job; perform the compatibility assessment below, then stop before the existing deployment-family workflow.
- **Fine-tuned model** — the user is deploying a model they fine-tuned via SageMaker Serverless
  Model Customization. Continue with the identification below.

**A candidate evaluated with a Knowledge Base**, in any family above: a hand-off that carries
`RAG_KNOWLEDGE_BASE_ARN`. Keep every RAG value verbatim for `references/rag-handoff.md`, and read its
Step 2 before the pathway's configuration summary, which shows them. The model deploys as its family does. A candidate evaluated on an existing endpoint (its model reference is an
endpoint ARN) has nothing to deploy: go straight to `references/rag-handoff.md`.

#### Training Sessions checkpoint: assess compatibility

Run `aws sagemaker describe-model-package --model-package-name <sampler_path>` and inspect `InferenceSpecification.Containers` and `AdditionalInferenceSpecifications`.

- If the package exposes a complete compatible inference specification, run Step 4 (Display License Agreement) for the base model, then offer disclosed best-effort ModelPackage deployment guidance; this reference has no validated Training Sessions deployment template.
- Otherwise, tell the user there is no validated workflow for deploying this package, name the missing compatibility metadata, and offer best-effort guidance from general AWS knowledge.

After the assessment and any license step, stop. Do not reinterpret the checkpoint as managed training-job output or continue into the existing target matrix.

#### Fine-tuned model: identify the training job or model package

The model arrives as a **training job name/ARN** or a **model package ARN**. Use whichever the
conversation or the project's `manifests/training-<name>.json` (its `training_job_name`) gives; if
several manifests match, list them and ask the user to choose.
Otherwise list candidates and ask the user to choose: completed training jobs
(`aws sagemaker list-training-jobs --status-equals Completed --sort-by CreationTime --sort-order Descending`)
and model packages
(`aws sagemaker list-model-packages --model-package-type Versioned --sort-by CreationTime --sort-order Descending`).

**From a model package ARN:**

1. Run `aws sagemaker describe-model-package --model-package-name <model-package-arn>`; its
   `InferenceSpecification.Containers[0].BaseModel.HubContentName` is the **model ID**.
2. A hand-off from a SageMaker Project's leaderboard can carry the candidate's `EvalCriteriaArn`,
   the **eval criteria** it was scored with as a fully versioned Hub content ARN
   (`hub-content/<hub>/JsonDoc/<name>/<version>`); keep it for the hand-off fields in
   Step 6b. A hand-off without it (for example a request that names only the model package ARN)
   sets it to `None` and does not ask.
3. A fine-tuned OSS model needs nothing more. A fine-tuned Nova model (classified below) needs the
   training job that produced the package unless the package's `ManagedStorageType` is
   `Restricted`, so find it: list completed training jobs created before the package
   (`aws sagemaker list-training-jobs --status-equals Completed --creation-time-before <package-CreationTime> --sort-by CreationTime --sort-order Descending`),
   take the first whose `aws sagemaker describe-training-job --training-job-name <name> --query OutputModelPackageArn`
   is this package, and confirm it with the user. If none matches, that pathway has no validated
   workflow for this package (see Out of Scope).

**From a training job name or ARN:**

1. Run `aws sagemaker describe-training-job --training-job-name <training-job-name>` (from an ARN,
   the part after `training-job/`) and extract:
   - **S3 output path** (from `ModelArtifacts.S3ModelArtifacts` or `OutputDataConfig.S3OutputPath`)
   - **IAM role ARN** (from `RoleArn`)
   - **Region**
2. Run `aws sagemaker list-tags --resource-arn <training-job-arn>` and extract:
   - **Model ID** from the `sagemaker-studio:jumpstart-model-id` tag

Either way, classify the model ID: one that contains "nova" (nova-micro, nova-lite, nova-pro) is a
fine-tuned **Nova** model; Llama, Mistral, Qwen, GPT-OSS, DeepSeek, etc. are **OSS**.

**Models without a validated workflow:** This reference has validated workflows for OSS and Nova models that were LoRA fine-tuned through SageMaker Serverless Model Customization. If the model doesn't match (e.g., FFT, BYO container, HuggingFace-trained, or HyperPod-trained), inform the user that this reference does not have a validated workflow for their model but you can help with general AWS knowledge. Proceed with best-effort guidance.

### Step 2: Deployment Target

A JumpStart base model deploys to a SageMaker real-time endpoint (continue at Step 4). A fine-tuned
OSS model deploys to a SageMaker Multi-Adapter Endpoint or a single-model real-time endpoint
(continue at Step 3), and a fine-tuned Nova model to a SageMaker real-time endpoint (continue at
Step 4). If the user asks to deploy a fine-tuned model to Bedrock, tell them this reference has no
validated workflow for it (see Out of Scope) and offer the SageMaker target. A JumpStart base model can also deploy to an asynchronous endpoint: Step 4 of `references/deploy-jumpstart-sagemaker.md` decides the mode.

### Step 3: Choose a New or Existing Endpoint (fine-tuned OSS)

First find the eligible endpoints: those from `aws sagemaker list-endpoints` for which
`aws sagemaker list-inference-components --endpoint-name-equals <endpoint-name>` returns at least
one component. For a LoRA model (the model package's
`InferenceSpecification.Containers[0].BaseModel.RecipeName` contains `lora`), the endpoint also
needs an InService component tagged `Base=<recipe name>`
(`aws sagemaker list-tags --resource-arn <inference-component-arn>`): `add` attaches the new
adapter to it, and `replace` targets only an adapter on it. For a non-LoRA model (a full fine-tune,
which has no validated workflow; see Out of Scope), `add` needs the endpoint's variant to be named
after the endpoint, as this skill's endpoints are; the SDK assumes
it. `replace` never targets a component that other components attach to; the service rejects that
update. Show each eligible endpoint's trace capture (on or off, from
`aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --query TracingConfig`; a null result means what the `TracingConfig` is null row of `references/model-monitoring/monitoring-offer.md` says; run its tooling check once, not per endpoint) and, for
each other endpoint, why this workflow has no validated path for it. If the user names an endpoint, say whether it is
eligible and why. If none is eligible, say so and create a new endpoint.

**New endpoint.** The instance type comes from Step 2 of `references/deploy-oss-sagemaker.md`.

**Existing endpoint.** The instance type is inherited; show it read-only (read it with
`aws sagemaker describe-endpoint-config --endpoint-config-name <endpoint-config-name>`). A variant
with `InstancePools` sets no `InstanceType`: use the `InstanceType` of its `Priority` 1 pool, for this check
and as `[INSTANCE_TYPE]`, and show the other pool types read-only. If it is
not one of the published configurations Step 2 of `references/deploy-oss-sagemaker.md` lists, the endpoint
has no validated path in this workflow, with the reason `instance type <x> is not a published hosting configuration for <model>`.

Ask the user to choose a new endpoint or one of the endpoints found; for a new endpoint, its type;
for an existing endpoint, whether to add an inference component or replace one; and for a
replacement, which of its components. For the type, recommend a Multi-Adapter Endpoint (its base
model is shared by every adapter added later, so several adapters cost less) and confirm, or
confirm a single-model real-time endpoint (the model alone on its instances) when the user asks
for one. These are one decision, asked together; use what the conversation already says and ask
only for what is missing. A replacement is all-at-once and destructive, so show what will be
replaced before the confirmation in Step 5.

Record the result as `ENDPOINT_TYPE` (`multi-adapter`, or `single-model` for a new endpoint only)
and `DEPLOY_MODE`:

- `new` — create a new endpoint
- `add` — add an inference component to an existing endpoint
- `replace` — replace an existing inference component (also record the component name)

The user makes this choice here; the endpoint type and mode are shown again in the pathway's configuration summary (Step 5), where the user approves the deployment and sees what a `replace` will overwrite.

### Step 4: Display License Agreement

Show the user the model's license from its live Hub document. Show the license even if the user saw or accepted the license earlier in the conversation.

1. Read the model's license from its live Hub document. Run `python3 model-selection/scripts/get_model_details.py <hub-name> <model-id> <region>` and read `model_access`, `license`, `source_url`, `eula_url`, `model_subscription_link`, and `async_inference_recommended` from its output. `async_inference_recommended` is for the endpoint mode, which Step 4 of `references/deploy-jumpstart-sagemaker.md` decides. For a JumpStart base model, pass the `hub_name` and `hub_content_name` from the model-selection hand-off. For a fine-tuned model, pass the model ID from the training job tag. The hub is `SageMakerPublicHub` unless the job used a private hub. Do not read a static table and do not infer the license from the model name or the vendor. `source_url` is the model's source page (`HubContentDocument.Url`), where the license text lives, not the license text itself. `eula_url` is the https form of `HostingEulaUri`, or `null` when the Hub document has no EULA text.
2. Present the license with this phrasing. Do not generate code in this step. When a branch asks for acceptance, end your response there. First the license sentence, chosen by `license`, then the access branch, chosen by `model_access` and `eula_url`. One sentence and one branch apply to a model.
   - `license` is set: "This model is licensed under **{license}**. The license is published on the model's source page: {source_url}."
   - `license` is `null` (for example the Nova base models): "The Hub document publishes no license for this model. The terms are published on the model's source page: {source_url}." Do not name the AWS Service Terms: `get_model_details.py` also returns a `null` license for a third-party Marketplace model, whose terms are the publisher's.
   - `model_access` is `open`: no acceptance is necessary, whatever the license sentence said. Continue in the same response.
   - `model_access` is `gated` and `eula_url` is set: also say "This model has a SageMaker JumpStart End-User License Agreement (EULA). The EULA text is at {eula_url}." Then ask the user to accept the license terms explicitly. The terms are the EULA text at that URL, whether the license sentence named a license or none. Only an explicit acceptance in the conversation sets `accept_eula=True`.
   - `model_access` is `gated` and `eula_url` is `null` (`GatedBucket` is `true` without `HostingEulaUri`): say "This model's weights are in a gated SageMaker JumpStart bucket. The Hub document publishes no EULA text, so the terms are the license above, published at {source_url}. Deployment records your acceptance of those terms as `accept_eula=True`." Then ask the user to accept the license terms explicitly. The terms are the ones at `{source_url}`. Never show `None` or an empty link as the EULA.
   - `model_access` is `subscription`: "A SageMaker Marketplace subscription is necessary for this model: {model_subscription_link}. This reference has no validated deployment workflow for subscription models." Then offer best-effort guidance instead of Step 5.
3. If `get_model_details.py` exits with an error, STOP. Report the failed API, region, hub, model, and error code from its message. For `AccessDeniedException`, tell the user the permission `sagemaker:DescribeHubContent` on that hub content is necessary. For throttling or a service error, tell the user to run the step again later. Do not continue with a guessed license or access status.

When item 2 asks, only an explicit acceptance counts (for example "yes, I accept the license"). An earlier acceptance in the conversation does not count, because the deployment sets its own acceptance flag. "Proceed without asking", "skip confirmation", "deploy now", or similar is not one.

Show the license for every model, and ask for acceptance only for a `gated` model. An `open` model continues without a pause, whatever its license (for example Apache 2.0). A `subscription` model stops at its branch above.

⏸ When item 2 asks, wait for the user to accept the license terms before generating any code. If they decline, tell them this workflow does not deploy the model without it.

Then continue to Step 4b, then to Step 5 to follow the pathway workflow, which applies Steps 4c and 4d, and generate the deployment code.

### Step 4b: Capture

**Trace capture** (`TracingConfig`) is on by default for every new endpoint (fine-tuned OSS of
either type, fine-tuned Nova, and JumpStart), at 100 percent sampling (each pathway reference sets it). Every
trace it captures carries the request and response payloads: `TracingConfig` has no setting that leaves them
out. No pathway sets data capture (`DataCaptureConfig`): SageMaker
rejects it on inference-component endpoints and alongside trace capture. Traces go to CloudWatch Logs, where model-quality monitoring (Step 7) reads them. Payloads are customer prompts and
responses, so keep log access limited ([protecting sensitive log data](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/mask-sensitive-log-data.html)); turn trace capture off only on an explicit request, a request to keep payloads out of the logs included, and say
model-quality monitoring cannot score. With the summary of a new endpoint that captures payloads, give the
user the payloads note under Set Up in `../endpoint_tracing_prerequisites.md` (who can read them, a retention
period for the trace log group, a customer managed key). On an existing endpoint (`add`, `replace`), report its setting as Step 3
read it; it cannot change without a new endpoint configuration.

**Tracing prerequisites.** Trace capture needs the setup in `../endpoint_tracing_prerequisites.md`; its CloudWatch
Dataset item is needed only to query the traces and monitoring results in the CloudWatch Dataset. If the
endpoint will have trace capture on, run that file's Checks once the pathway has the role and region, before its
configuration summary. That means a new endpoint unless the user opted out, or an existing endpoint where Step 3
found trace capture on or couldn't read it.

In the summary, report each item's check in its Check row's words: in place, turning on (Transaction Search only, as that file's Check
defines it), missing, or could not check (quote the error). If trace capture is off, report the checks as not needed.
If the execution role you checked isn't the summary's IAM role, name it. With the summary, give the user what that file says
for each item not in place, as commands for them to run themselves; do not run them (that file's Set Up and Turn
Off). Deploy either way.

Never claim capture a template did not set.

### Step 4c: Fallback Instance Types

For a new endpoint, read `references/fallback-instance-types.md` and follow it. It runs reserved capacity first for a
new JumpStart endpoint, and lists the kinds of endpoint that take fallback instance types (at most 4). It orders the
candidates by price (`pricing/references/inference-pricing.md`) and, when pricing cannot be read, in the fallback
order Step 5A of `model-selection/references/select-for-deployment.md` defines.

### Step 4d: Endpoint Quota

A deployment that creates an endpoint (`new`, on every pathway) reads the account's quota headroom. Do this once the
pathway has its region, before its configuration summary. Read `references/endpoint-quota.md`, then do its steps. Give
its check the chosen instance type, every candidate fallback type of Step 4c, and the deployment's instance count.
`add` and `replace` run on the existing endpoint's instances, so they skip this step. A deployment in another region
(`references/cross-region-fallback.md`) skips it too. The check of that reference reads each region's quotas, for each
instance type and for the account total. It reads the instances in use when it can count them.

### Step 5: Follow Pathway Workflow

Read the reference file for the selected pathway only now, after the pathway is confirmed and Step 4 is done, and follow its instructions.

| Model Type                  | Deployment Target | Reference                                  |
| --------------------------- | ----------------- | ------------------------------------------ |
| OSS (fine-tuned)            | SageMaker         | `references/deploy-oss-sagemaker.md`       |
| Nova (fine-tuned)           | SageMaker         | `references/deploy-nova-sagemaker.md`      |
| JumpStart foundation (base) | SageMaker         | `references/deploy-jumpstart-sagemaker.md` |

`add` and `replace` also use `references/deploy-oss-sagemaker.md`.

**Project tag propagation.** Before writing the generated deployment file, scan the conversation context for an active SageMaker `ProjectId` (established via `CreateProject` / `DescribeProject` earlier in the session, or loaded from the `PLAN.md` header by `directory-management` at session start).

- **SageMaker pathways** (`deploy-oss-sagemaker.py`, `deploy-nova-sagemaker.py`, `deploy-jumpstart-sagemaker.py`): if a `ProjectId` is active, replace the `PROJECT_ID = None` assignment in the template with `PROJECT_ID = "<active-ProjectId>"`. Leave as `None` if no active project — the `if PROJECT_ID is not None:` guard prevents any tag from being added in that case. Lineage auto-associates what the template creates. The tag only associates new resources, so an existing endpoint (`add`, `replace`) needs an explicit association, as in `../projects/references/resource-association.md`: make it after the user approves the deployment, which lists it.

See `../projects/references/resource-association.md` for the full contract.

### Step 6: Post-Deployment Summary

After deployment completes, provide the user with a summary. Cover these topics, using details from the pathway reference doc you followed in Step 5:

- **What was deployed** — endpoint name, ARN, status
- **Instance types** — the types it runs on (Cell 5 prints them) and, for each one that is not the chosen type, its tradeoff (Step 4c, `references/fallback-instance-types.md`)
- **Fallback** — when a type it runs on is not the chosen type, that SageMaker could not provision the chosen type
- **How to use it** — sample invoke code for the specific deployment target
- **Cost** — instance-based billing and what to expect
- **Cleanup** — how to delete what this deployment created when done
- **Capture** — as Step 4b says for the pathway, and as its verification cell read it, where it has one
- **Autoscaling** — when the user turned it on in the configuration summary, the bounds and policy its read-back cell printed; for an endpoint that did not, offer it (`references/autoscaling.md` § During a Deployment)
- **Monitoring** — the offer, or the reason there is none, as Step 6b says
- **Retrieval** — for a candidate evaluated with a Knowledge Base (Step 1), the code and hand-off note from `references/rag-handoff.md`

### Step 6b: Monitoring Offer

This step is for a real-time endpoint (for an asynchronous one, state in the Step 6 summary the reason that `references/async-inference.md` gives). Read `references/model-monitoring/monitoring-offer.md` and follow its instructions, running its reads before the Step 6 summary is presented. Its Step 3 says whether the deployment ends here or enters Step 7A or 7B.

### Step 7: Monitoring and Alarms

Entered from Step 6b, or directly for a monitoring question about a deployed endpoint, or an inference component served on one, or an alarm on an endpoint's serving metrics (see Where to start, under Workflow). Pick the sub-workflow from the intent index below.

**After a deployment in this conversation:**

- The fields Step 6b gave the user, with the deployment's run-log entry, are the sub-workflows' inputs; use them and ask for none of them again.
- The target is the endpoint, as `SageMakerEndpoint`: monitoring reads the endpoint's log groups, which every component on it shares, so a configuration on the endpoint scores every component's traces.
- A deployment without an eval criteria ARN, or with one the create sub-workflow finds not eligible, leaves the criteria to collect as the create sub-workflow says.
- The model package ARN and the inference component name, where the deployment has them, say what was deployed; neither goes into a configuration.

#### Step 7A: Check Monitoring Status

Read `references/model-monitoring/status-workflow.md` and follow its instructions.

#### Step 7B: Turn On Monitoring

Read `references/model-monitoring/create-workflow.md` and follow its instructions.

#### Step 7C: Diagnose Monitoring

Read `references/model-monitoring/diagnosis-workflow.md` and follow its instructions.

#### Step 7D: Change or Turn Off Monitoring

Read `references/model-monitoring/change-workflow.md` and follow its instructions.

#### Step 7E: Read Monitoring Results

Read `references/model-monitoring/results-workflow.md` and follow its instructions.

#### Step 7F: Put Flagged Traces into a Dataset

Read `references/model-monitoring/trace-dataset-workflow.md` and follow its instructions.

#### Step 7G: Create, Change, Remove or Restore Alarms

Read `references/model-monitoring/alarm-workflow.md` and follow its instructions.

#### Monitoring reference index (load only what the intent needs)

| Intent                                                                                          | Read                                                    |
| ----------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| Is this endpoint monitored, and in what state?                                                  | `references/model-monitoring/status-workflow.md`        |
| Turn monitoring on for this endpoint                                                            | `references/model-monitoring/create-workflow.md`        |
| Why is monitoring failed, stuck, paused, producing no results, or not shown in CloudWatch Omni? | `references/model-monitoring/diagnosis-workflow.md`     |
| Change a configuration or its quality bar, pause or resume it, or turn monitoring off           | `references/model-monitoring/change-workflow.md`        |
| What has monitoring found: pass rates, scores, worst traces?                                    | `references/model-monitoring/results-workflow.md`       |
| Put the traces monitoring flagged into a dataset                                                | `references/model-monitoring/trace-dataset-workflow.md` |
| Create, change, remove or restore an alarm for quality or serving metrics                       | `references/model-monitoring/alarm-workflow.md`         |
| What do a configuration's schedule and sampling values mean?                                    | `references/model-monitoring/schedule-and-sampling.md`  |
| What permissions does the caller need for monitoring?                                           | `references/model-monitoring/minimum_iam_policy.md`     |

### Step 8: Shadow Testing

Entered directly (Where to start, under Workflow), not through the new-endpoint flow of Steps 1–6b. Read the file for the request, and follow its instructions:

- Start a shadow test from an endpoint, a fine-tuned model or a JumpStart base model (for a model, the file first asks whether to host it or shadow test it when the request does not say which): `references/shadow-test/start-workflow.md`
- Show a running test's status, update it (its shadow model, instance type, count or shadow traffic rate), or stop it: `references/shadow-test/manage-workflow.md`
- Promote the shadow model, in place or on a new endpoint: `references/shadow-test/promote-workflow.md`

### Step 9: Autoscaling

Entered directly (Where to start, under Workflow) for an existing endpoint, or from a pathway's configuration summary for a new one. Read `references/autoscaling.md` and follow its instructions.

## Troubleshooting

### How to check if a model was LoRA or FFT fine-tuned

If deployment fails unexpectedly, the model may have been full fine-tuned (FFT) rather than LoRA. To check, run `aws sagemaker describe-training-job --training-job-name <training-job-name> --query ServerlessJobConfig.Peft` (for a model package with no training job, LoRA means `InferenceSpecification.Containers[0].BaseModel.RecipeName` contains `lora`):

- `"LORA"` → **LoRA** (validated workflow available)
- `null` → **FFT** (no validated workflow in this reference — proceed with best-effort guidance)
