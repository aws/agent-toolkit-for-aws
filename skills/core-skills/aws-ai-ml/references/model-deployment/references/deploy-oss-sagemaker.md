# Deploy Fine-Tuned OSS Model to SageMaker

## Scenario

- **Model Type**: OSS (Open Source)
- **Fine-tuning Method**: LoRA
- **Deployment Target**: SageMaker Multi-Adapter Endpoint, or a single-model real-time endpoint (Step 3 of the main workflow)
- **Approach**: SageMaker Python SDK v3 `ModelBuilder`, built directly from the training job or model package

## Overview

Builds via `ModelBuilder(model=training_job)` or `ModelBuilder(model=model_package)`, which resolves the base model S3 URI and serving container image from the model package + JumpStart metadata — no need to manually query `describe-hub-content` and parse the hub content document JSON in the generated code.

**Right-sizing philosophy — pick a published hosting configuration, do not invent one** (exception: an instance type the user names, Step 2). The base model's recipe ships a set of **pre-benchmarked hosting configurations** (published in the hub document under `RecipeCollection[<recipe>].HostingConfigs`; the recipe source repo calls these `inference_configs`). Each configuration is a self-consistent bundle: an instance type, a serving container image, the container environment (tensor-parallel degree and other LMI/vLLM knobs), and the base inference component's compute requirements — all validated together for that instance. Our job is to surface those alternatives and help the user **choose one**, not to hand-assemble an instance/env combination. This avoids the failure modes of ad-hoc sizing (e.g., a GPU-fit instance that starves the base inference component on host memory, or a max-model-len the instance can't hold).

**Required inputs** (collected in the steps below):

- Training job name (to resolve the JumpStart model ID from its tags) or model package ARN; either one resolves the base model and container image
- Hosting configuration — a published one, or an instance type the user names (Step 2)
- Endpoint type and deploy mode: new endpoint of either type, add a component to an existing Multi-Adapter Endpoint, or replace a component (Step 3 of the main workflow)
- IAM execution role ARN
- AWS region
- License acceptance, when Step 4 of the main workflow asks for it

## Prerequisites

### SDK Version

Runs on the SageMaker Python SDK (`sagemaker_core` and `sagemaker_serve`) from `sdk-getting-started`, which carries `TracingConfig`, fine-tuned support in `list_deployment_configs()` / `set_deployment_config()`, single-model deployment of a fine-tuned model, and the other deploy options the template uses. Do not upgrade it here; `sdk-getting-started` Step 1 sets its version.

### EC2 Read Access

Step 2's `--instance-type` run and Cell 3's `build()` read the instance's GPUs with `ec2:DescribeInstanceTypes`, using the credentials that run the code; without it, a `new` Multi-Adapter Endpoint fails at Cell 4. For a `new` Multi-Adapter Endpoint, check it with `aws ec2 describe-instance-types --instance-types <instance-type> --query "InstanceTypes[0].GpuInfo.Gpus[0].Count"` (`<instance-type>` without the `ml.` prefix) and report the result in the Step 5 summary.

## Key Gotchas

- **ArtifactUrl for adapter inference components**: An S3 prefix (directory) works despite docs saying it must be `.tar.gz`. No need to repackage.
- **Container version**: LMI 0.31.0 does NOT have the `vllm_async_service` entrypoint, so a configuration that uses it fails (Common Issues).
- **Gated models**: Use JumpStart S3 cache via ModelDataSource to avoid needing HF_TOKEN.
- **Multi-Adapter Endpoint config**: Including ExecutionRoleArn enables inference-component mode. Do NOT include ModelName in ProductionVariants.
- **Single-model real-time endpoint from a LoRA model**: it serves the merged weights the training wrote, through a `-merged` Model the SDK creates; Cell 4 prints its name and the deployment's run-log entry records it as `merged_model_name`.
- **Trace capture, not data capture**: see Step 4b of the main workflow; the template needs a botocore whose SageMaker service model has `TracingConfig` (Common Issues).

## Workflow

### Step 1: Gather the Training Job Name or Model Package ARN

Confirm you have the training job name or model package ARN from Step 1 of the main workflow; `ModelBuilder` resolves the JumpStart model ID, and from it the base model S3 URI and container image, from either. Set the one you have and set the other to `None`:

- **Training job name** → `TRAINING_JOB_NAME`
- **Model package ARN** → `MODEL_PACKAGE_ARN`

### Step 2: Select a Hosting Configuration

`add` and `replace` inherit the instance type: skip the choice and the quota check.

For this step, you need: **the hosting configuration to deploy.**

Do NOT invent an instance or hand-tune env vars — enumerate the recipe's published configs, present them, and let the user pick one, or use an instance type the user names (below).

**Enumerate the alternatives with the SDK (preferred).** The SageMaker Python SDK exposes one unified deployment-config API for base and fine-tuned models — the base "deployment config" vs recipe "hosting config" split is internal and never surfaces here. In the `sdk-getting-started` environment, run `python model-deployment/scripts/list_hosting_configs.py --region <region> --role-arn <role-arn> --training-job-name <training-job-name>` (or `--model-package-arn <model-package-arn>`). The script builds a `ModelBuilder` from the training job or model package, as Cell 3 does, and prints each configuration from `list_deployment_configs()`.

Each returned config uses the SAME shape as the base/JumpStart response, so you read it identically for base and fine-tuned models: a top-level `DeploymentConfigName` (the `Default` profile, else the instance type as a stable identifier) plus a nested `DeploymentArgs` block with `InstanceType`, `SupportedInstanceTypes` (every type it offers), `ImageUri`, `Environment`, and `ComputeResourceRequirements`. `BenchmarkMetrics` is present but may be empty, and an additive `IsDefault` flag marks the recipe's Default config. `list_deployment_configs(instance_type="ml.g6e.48xlarge")` narrows to configs offering that instance type.

**Fallback (if you cannot run Python during planning, or the script raises — then quote the error to the user first):** resolve the same alternatives read-only with the SageMaker APIs. From a training job, `aws sagemaker describe-training-job --training-job-name <training-job-name> --query OutputModelPackageArn` gives the model package ARN (skip this hop when starting from a model package ARN). `aws sagemaker describe-model-package --model-package-name <model-package-arn> --query "InferenceSpecification.Containers[0].BaseModel"` gives `HubContentName`, `HubContentVersion`, and `RecipeName`. `aws sagemaker describe-hub-content --hub-name SageMakerPublicHub --hub-content-type Model --hub-content-name <HubContentName> --hub-content-version <HubContentVersion> --query HubContentDocument` returns a JSON string: parse its `RecipeCollection`, match `RecipeName`, and read that recipe's `HostingConfigs` (NOT the top-level `InferenceConfigs`). Same configs `list_deployment_configs()` returns, un-normalized.

**A failed type from an evaluation.** For an `evaluation-hosting-fallback` handoff (`../overview.md` § Workflow), a configuration on an instance type the handoff names as failed is not selectable, with the reason `failed when the evaluation service hosted it`, and that type is not a Step 4c fallback type.

**Endpoint-usage quota:** before offering a configuration, read the account's quota for its instance type. For a `new` endpoint, this read is the check of Step 4d of the main workflow: read `endpoint-quota.md`, and run its Step 1 here, with the instance type of every configuration. Take the `quota` of each row. Step 4d then uses the headroom of the same rows, because each candidate fallback type of Step 4c is one of those types. Show that headroom with each configuration, so the user sees a quota that is in use before they choose. A configuration whose quota is 0 is not selectable, with the reason `no endpoint-usage quota for <instance-type>`. Only when the script exits non-zero or prints no JSON, quote its error. Report the headroom of each configuration as could not check. Then read the quota of each configuration with `aws service-quotas list-service-quotas --service-code sagemaker --region <region> --query "Quotas[?QuotaName=='<instance-type> for endpoint usage'].[QuotaCode, Value]"` instead. This read is the exception of this step to § Read a Row of `../../quota_headroom_check.md`: the quota value still says which configuration is selectable. If the query returns nothing, run it on `aws service-quotas list-aws-default-service-quotas --service-code sagemaker --region <region>` instead. A call that fails (for example `TooManyRequestsException` or access denied) gave nothing to read, so it is not a quota of 0: retry after a pause, or read the quota with `aws service-quotas get-service-quota --service-code sagemaker --quota-code <quota-code> --region <region>` when its code is known; if it still cannot be read, report the quota as could not check, quoting the error, and never mark the configuration 0 or not selectable for that reason. If no configuration is selectable, tell the user, recommend requesting an increase for the Default configuration's instance type, and ask them to confirm or choose another configuration. The offer and the request follow `../../quota_increase_request.md`, with the deployment's region and that instance type's row: its `quota_code` and its `increase_to`. After the CLI query, give the `QuotaCode` of the query and a desired value of 1.

**Present the alternatives to the user.** For each config, show its instance type, GPU count and model, tensor-parallel degree, and rough cost and throughput relative to the others; mark the Default (`IsDefault: true`) and any config that is not selectable, with its reason. Derive GPU model and rough cost/throughput ordering from the instance family and GPU count (more GPUs / newer accelerator = higher throughput and cost). Recommend the **Default** config as the baseline, name the larger option for more throughput or longer context, and ask the user to choose one.

**AI Recommendation Job question.** Ask it only when every condition below holds. Otherwise leave it out of the ask and do not mention the job unless the user asks for it (below): Step 5A's "do not skip" covers model selection, not this step. When they hold, in the same ask, also ask the question of `model-selection/references/select-for-deployment.md` Step 5A: whether to run an AI Recommendation Job before deploying. Here the job benchmarks the base model with this adapter on up to three of these configurations' instance types. These conditions replace that step's:

- `DEPLOY_MODE` is `new`, `ENDPOINT_TYPE` is `multi-adapter`, and the model is a LoRA model with a model package ARN (from a training job, its `OutputModelPackageArn`).
- Step 4 of the main workflow read `model_access` `open` for the base model in `SageMakerPublicHub`, and its `input_modalities` and `output_modalities` both include `text`.
- The script ran in this conversation and its `RECOMMENDATION_JOB_INSTANCE_TYPES` line lists the types of at least two selectable configurations. A `None` line fails this, and so do configurations read another way (`describe-hub-content`, or before the SDK is installed). § Applies to of `references/optimization/recommendation-workflow.md` covers the region.
- The user named no instance type or family, and has not picked the job for this model earlier in this conversation.

After a decline, do not ask again. When the user asks for an AI Recommendation Job, or states a latency or throughput goal for this deployment, take it as the yes when these conditions hold, and otherwise say which condition rules the job out. A cost goal is not a yes, because the job ranks these types by latency or throughput, not by price: ask. On a yes, the job chooses among these configurations, and Step 0B of the main workflow runs it before this step continues.

- The user's chosen config determines `INSTANCE_TYPE` (its `InstanceType`) in Cell 2; with fallbacks, priority 1 does (Step 4c of the main workflow).
- Do NOT mix and match — do not take one config's instance with another's env/TP. Deploy a config as published (exception below).
- If the recipe has only one hosting config, present it and confirm.
- If the model has no recipe hosting config at all, `list_deployment_configs()` / `ModelBuilder.build()` fails with "not supported for deployment" / "does not publish any hosting configurations" — this pathway has no validated workflow for that model; tell the user and proceed with best-effort guidance.

**SDK selection mechanism:** apply the user's choice with `set_deployment_config(instance_type=...)` — the same unified API, selecting by instance type since recipe configs are largely unnamed:

```python
mb.set_deployment_config(instance_type="ml.g6e.48xlarge")
```

It raises if the instance type isn't published (listing the available ones); `get_deployment_config()` returns the config that will be applied. Cell 3 makes exactly this call before `build()` (unless `INSTANCE_OVERRIDE`, below), so the deployed artifact fails loudly on an unpublished instance instead of silently falling back. So:

- **Any config, including the Default:** set `INSTANCE_TYPE` (Cell 2) to that config's `InstanceType` — for the Default, its own instance type. Cell 3's `set_deployment_config(instance_type=INSTANCE_TYPE)` then applies that published config as-is. This covers different-topology alternatives too (e.g. the 8-GPU / TP=8 `ml.g6e.48xlarge` or `ml.p5.48xlarge`).
- **An instance type or family the user names** (e.g. `ml.g7`): add `--instance-type <instance-type-or-family>` to the `list_hosting_configs.py` command above and run it again; Cell 2 takes the `INSTANCE_TYPE` and `INSTANCE_OVERRIDE` it prints, and its comment line, if any, gives the GPUs for Step 5. With `INSTANCE_OVERRIDE = True`, Cell 3 runs the Default configuration on that type. Read that type's endpoint-usage quota as above; if it is 0, the increase request is for it, not the Default's. If the run exits non-zero, tell the user its reason. If the reason starts with "The SageMaker Python SDK in this environment lacks", do the "No module named 'sagemaker.core'" item of Common Issues and run the script again; otherwise ask them to grant a denied `ec2:DescribeInstanceTypes` (Prerequisites) and re-run, or to choose a published configuration or another type; never substitute one.

For a `new` endpoint without `INSTANCE_OVERRIDE` (a Multi-Adapter Endpoint only from a LoRA model), recommend fallback instance types and confirm them in the Step 5 configuration summary (Step 4c of the main workflow, including its GPU-count and container rules for a Multi-Adapter Endpoint in `fallback-instance-types.md`).

The user picks the config here; its instance, GPU count, and tensor-parallel degree are shown again in the Step 5 configuration summary, where the user approves the deployment.

### Step 3: Verify IAM Role

- **From a training job** — use the IAM role from the training job (extracted in Step 1 of the main workflow via `describe-training-job`). This role should already have the necessary SageMaker and S3 permissions.
- **From a model package ARN** — use the execution role from `sdk-getting-started` or the conversation.

Either way, state the role; the configuration step below confirms it.

### Step 4: Confirm Region

The region comes from the training job (Step 1 of the main workflow) or the model package ARN (`arn:aws:sagemaker:<region>:...`). State it; the configuration step below confirms it.

### Step 5: Confirm Configuration

Show the user the deployment setup and ask them to approve it. It must state:

- Target: SageMaker Multi-Adapter Endpoint (inference components: base model plus adapter) | single-model real-time endpoint (the model on its production variant)
- Endpoint: new `[name]` | existing `[name]`, add component | replace component `[ic-name]`
- Source: training job `[name]` | model package `[arn]`
- Eval criteria: `[eval-criteria-arn]` | none
- Instance types: [in priority order, the chosen one marked, with tradeoffs as Step 4c of the main workflow (`fallback-instance-types.md`) says; each with its configuration's GPU count and tensor-parallel degree]; with `INSTANCE_OVERRIDE`, that it is the Default configuration on an unpublished type, which the recipe has not validated there, so later `add` or `replace` on the endpoint has no validated path (Step 3 of the main workflow)
- Endpoint quota (`new` only): as Step 2 of `endpoint-quota.md` says
- Trace capture: on, [n]% sampling, request and response payloads (customer prompts and responses) | off (the user opted out) | as set on the existing endpoint
- Tracing prerequisites: as Step 4b of the main workflow says
- Autoscaling (`new` single-model only): only when the user raised scaling or traffic, or a target exists, as `autoscaling.md` § During a Deployment says
- EC2 read access (`new` Multi-Adapter only): in place | denied, so the user grants it before approving | could not check: quote the error (Prerequisites)
- IAM role: [arn]
- Region: [region]
- Project: for `add` and `replace` with an active project, the existing endpoint is associated with it after approval (Step 5 of the main workflow); the association costs nothing, and Cleanup removes it
- Cost: a new endpoint bills per instance-hour until it is deleted; `add` and `replace` run on the existing endpoint's instances; traces bill as CloudWatch Logs ingestion and storage
- `replace` takes effect at once: the previous model stops serving. It can be restored only from an earlier deployment entry in the run log that records that model (Cleanup); say whether one exists
- Undo: as Cleanup in the Post-Deployment Summary describes for each mode; traces already captured stay in CloudWatch Logs and bill until deleted

⏸ Wait for user approval.

### Step 6: Generate Code

Read `../references/code_output_guide.md` for output format rules.

If a project directory already exists (from earlier in the workflow), use it. Otherwise, load the **directory-management** reference to set one up.

The project directory is `./<project-name>/` under the working directory, never `~` or `/tmp`:
`code_output_guide.md` § _Project Directory_ has the rule.

## Code Structure

### Markdown Header

Begin the notebook with a markdown cell whose only content is the title
`# Deploy Fine-Tuned OSS Model to SageMaker`.

### Cells

Each cell's content comes from `../code_templates/deploy-oss-sagemaker.py`, split on the `# Cell N:` comments. Each marker starts a new notebook cell — everything between one marker and the next becomes that cell's content.

- **Cell 1**: Setup (installs nothing; see SDK Version)
- **Cell 2**: Configuration
- **Cell 3**: Build Model
- **Cell 4**: Deploy Endpoint — `new` calls `ModelBuilder.deploy` with `tracing_config`, which creates the endpoint configuration with trace capture, the endpoint, and the base and adapter components (`<endpoint>-adapter`) or, on a single-model real-time endpoint, the model on its production variant; `add` adds an adapter component to an existing endpoint; `replace` points an existing component at the new model (an adapter component at the new adapter weights). `add` and `replace` name new resources `<endpoint>-adapter-<timestamp>` (at most 63 characters) so they never collide
- **Cell 5**: Verify Trace Capture (reads `Endpoint.get(...).tracing_config`; warns, without raising, in `new` if it is off; prints the instance types the endpoint runs on)
- **Cell 6**: Test Inference
- **Cell 7**: Record the Deployment (one run-log entry with the endpoint type, the adapter component name as `inference_component_name`, the `-merged` Model as `merged_model_name`, the fallback instance types as `fallback_instance_types` and their Models as `instance_pool_model_names`, the eval criteria ARN, and the trace-capture setting)
- **Cells 8–12** (`new` single-model, only when the user turned autoscaling on): Cells 1–5 of `../code_templates/endpoint-autoscaling.py`, as `autoscaling.md` § During a Deployment says

### Placeholders

Cell 2:

- `[REGION]` → AWS region (e.g., `us-west-2`)
- `[INSTANCE_TYPE]` → the `InstanceType` of the hosting config selected in Step 2 or, with fallbacks, priority 1 of the order the user confirmed in Step 5 (e.g., `ml.g6.4xlarge`), or the type Step 2's `--instance-type` run printed. For `add` and `replace`, the existing endpoint's instance type, read in Step 3 of the main workflow.
- `[TRAINING_JOB_NAME]` → Training job name (e.g., `qwen3-support-sft-20260515`), used to look up the JumpStart model ID from its tags. Set to `None` (unquoted) when deploying from a model package ARN.
- `[MODEL_PACKAGE_ARN]` → Model package ARN, when the model arrived as one (`arn:aws:sagemaker:<region>:<account-id>:model-package/<group-name>/<version>`, e.g. `arn:aws:sagemaker:us-west-2:111122223333:model-package/support-lora/3`). Set to `None` (unquoted) when deploying from a training job name. Exactly one of the two is set.
- `[EVAL_CRITERIA_ARN]` → the eval criteria's fully versioned Hub content ARN from a project leaderboard's hand-off (Step 1 of the main workflow): `arn:aws:sagemaker:<region>:<account-id>:hub-content/<hub-name>/JsonDoc/<name>/<version>`, e.g. `arn:aws:sagemaker:us-west-2:111122223333:hub-content/my-hub/JsonDoc/complaint-accuracy/1.0.0`. Set to `None` (unquoted) if not known.
- `[ROLE_ARN]` → IAM execution role ARN (e.g., `arn:aws:iam::111122223333:role/SageMakerExecutionRole`)
- `[ENDPOINT_NAME]` → Name for the endpoint. For `new`, the agent proposes an unused name of at most 43 characters (e.g., `qwen3-support-lora`), because the SDK names the base component `<endpoint>-inference-component` and component names are limited to 63. Unused means `aws sagemaker describe-endpoint --endpoint-name <name>`, `aws sagemaker describe-endpoint-config --endpoint-config-name <name>`, and `aws sagemaker describe-model --model-name <name>` each fail with "Could not find": Cell 3 and Cell 4 create all three under that name, and the SDK adds components to an existing endpoint. For `add` and `replace`, the name of the existing endpoint chosen in Step 3 of the main workflow.
- `[ENDPOINT_TYPE]` → `multi-adapter` or `single-model`, from Step 3 of the main workflow; `single-model` only with `new`
- `[DEPLOY_MODE]` → `new`, `add`, or `replace`, from Step 3 of the main workflow
- `[REPLACE_IC_NAME]` → the inference component being replaced, as chosen in Step 3 of the main workflow (e.g., `qwen3-support-lora-adapter`). Only for `replace`; set to `None` (unquoted) otherwise.
- `INSTANCE_OVERRIDE` (a setting, not a placeholder) → `False`, or the value Step 2's `--instance-type` run printed.
- `FALLBACK_INSTANCE_TYPES` (a setting, not a placeholder) → `[]`; for `new` with `INSTANCE_OVERRIDE = False` (a Multi-Adapter Endpoint only from a LoRA model, and only types that meet Step 4c's GPU-count and container rules in `fallback-instance-types.md`), the fallback instance types the user confirmed in Step 5, in priority order (Step 4c of the main workflow), e.g. `["ml.g5.4xlarge"]`.
- `INSTANCE_PROVISION_TIMEOUT_SECONDS` (a setting, not a placeholder) → `1200`, or the number of seconds the user asks for, within the range in Step 4c of the main workflow (`fallback-instance-types.md`).
- `TRACE_CAPTURE_ENABLED` (a setting, not a placeholder) → `True`; `False` only when the user asks to deploy without trace capture (Step 4b of the main workflow, or after the TracingConfig error in Common Issues).
- `TRACE_SAMPLING_PERCENTAGE` (a setting, not a placeholder) → the percentage of requests a `new` endpoint traces, 0–100; `100` unless the user asks for less, since model monitoring scores only what is traced.
- `[ACCEPT_EULA]` → `True` once the user explicitly accepts the model's license terms in Step 4 of the main workflow. The SDK requires it for a gated model: `model_access` is `gated` in the `get_model_details.py` output that Step 4 read (the model-selection `overview.md` Step 4a rule). The model name and the vendor do not decide this. Otherwise `False`, and a gated model cannot build.
- `[PROJECT_DIR]` → local project directory whose `run-log.jsonl` records the deployment (Step 6), e.g., `./my-project`
- `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` → as `../../directory-management/overview.md` § _Run Log_ describes them; Cell 7 records the deployment as one `artifact` entry with status `deployed`

### Step 7: Confirm License Acceptance

If the user accepted the license terms in Step 4 of the main workflow, say that `ACCEPT_EULA` is `True` in the generated code.

### Step 8: Provide Run Instructions

Tell the user how to run the cells:

- Cell 1 — setup note; the SageMaker SDK comes from `sdk-getting-started`, so nothing to install
- Cell 2 — configuration
- Cell 3 — build the model via ModelBuilder (creates the SageMaker Model; ~30s)
- Cell 4 — deploy (new: creates the endpoint, its configuration with trace capture, and the base and adapter inference components or, on a single-model real-time endpoint, from a LoRA model a `-merged` Model; add: adds an adapter component; replace: updates an existing component in place — waits for InService, ~5-15 min)
- Cell 5 — verify trace capture and print the instance types the endpoint runs on
- Cell 6 — test inference with a sample prompt
- Cell 7 — records the deployment in the project's run log, a new entry for every mode; it prints the entry's `id`
- Cells 8–12 — with autoscaling on (`new` single-model), turn it on once the endpoint is InService and print what was set

Cell 4 waits on AWS (Running a Deployment in `code_output_guide.md`). Name the endpoint and, on a Multi-Adapter Endpoint, the component Cell 2 prints: the new adapter component, or for `replace`, the component it updates. To check later:

- Multi-Adapter, every mode: `aws sagemaker describe-inference-component --inference-component-name <component-name> --query "[InferenceComponentStatus, FailureReason]"`, with the name Cell 2 printed. The endpoint is InService before its components are, and stays InService while one is created or updated.
- Multi-Adapter `new`: the adapter component is created last, so "Could not find" can mean the endpoint and base component are still being created, or that one of them failed. Check `aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --query "[EndpointStatus, FailureReason]"` and `aws sagemaker describe-inference-component --inference-component-name <endpoint-name>-inference-component --query "[InferenceComponentStatus, FailureReason]"`.
- Single-model real-time endpoint: `aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --query "[EndpointStatus, FailureReason]"`.
- If it is `Failed` because SageMaker could not provision the instances (`InsufficientInstanceCapacity`), stop there and follow `capacity-error.md` before anything else: no deletion, retry, pricing or other lookup first.

Once the component (single-model: the endpoint) is InService, run Cells 5–7 (5–12 with autoscaling on). In script mode, never re-run an `add` or `replace` script: `add` builds another Model and adds another adapter component on the existing endpoint's instances, and `replace` updates the component again. In `new`, a re-run fails at Cell 3 because its Model exists.

## Common Issues

- **"No module named 'sagemaker.core'" or "'sagemaker.serve'", "cannot import name 'TracingConfig'", Cell 2 raises "cannot deploy a single-model real-time endpoint", or Cell 3 raises "missing 1 required positional argument: 'config_name'"**: the SDK from `sdk-getting-started` is missing or below its baseline. Report the error, and ask the user before re-running the `sdk-getting-started` Step 1 install, which installs a release at or above the baseline when the installed one is older; it changes only that Python environment and costs nothing on AWS, and the versions installed before can be put back by reinstalling those exact versions with pip, so record them first (`pip show sagemaker sagemaker-core sagemaker-serve sagemaker-train sagemaker-mlops boto3 botocore`). Once it succeeds, restart the notebook kernel, because the old SDK and service model stay loaded in it, and re-run the cells.
- **Cell 3 raises "N deployment configs match"**: more than one published configuration offers `INSTANCE_TYPE`. Add `config_name="<DeploymentConfigName>"`, the name of the Step 2 configuration `INSTANCE_TYPE` was taken from, to Cell 3's `set_deployment_config` call, then re-run Cells 2 and 3; nothing was created yet.
- **Cell 4 raises "No merged weights"** (single-model, from a LoRA model): the training wrote no merged weights, and Cell 4 created nothing. Tell the user, recommend a Multi-Adapter Endpoint and confirm, saying it bills per instance-hour at the configuration of `INSTANCE_TYPE`, and that without it this workflow has no validated path (Out of Scope in the main workflow). Apply Step 4c of the main workflow again for a Multi-Adapter Endpoint: keep only the confirmed fallbacks that meet its GPU-count and container rules, and name any dropped in the same confirmation. Then set `ENDPOINT_TYPE = "multi-adapter"` and `FALLBACK_INSTANCE_TYPES` to the kept fallbacks (or `[]`) and re-run Cells 2 and 4, which reuse Cell 3's Model (the SDK's "deploy() has already been called" warning is expected); in a script, first delete Cell 3's Model with `aws sagemaker delete-model --model-name <endpoint-name>` once the user confirms (permanent; the script rebuilds it).
- **Cell 4 raises `ValueError` on a `multi-adapter` `new` deploy with `FALLBACK_INSTANCE_TYPES` set, naming a fallback's accelerator count or its container** (for example "Fallback instance type '<type>' has <n> accelerators but the primary instance type '<type>' has <m>; ..." or "Fallback instance type '<type>' is served by a hosting config with a different container image than the primary instance type '<type>'. ..."): a fallback breaks Step 4c's GPU-count or container rule, and Cell 4 created nothing, but Cell 3's Model exists. Tell the user which fallback failed and why, drop every fallback that breaks either rule, and confirm the remaining list. Then re-run Cells 2 and 4, which reuse Cell 3's Model; in a script, first delete Cell 3's Model with `aws sagemaker delete-model --model-name <endpoint-name>` once the user confirms (permanent; the script rebuilds it).
- **Cell 4 printed a `Merged Model:` name other than `None` or `Fallback Models:` other than `{}`, then raised** (single-model): those Models exist. When `aws sagemaker describe-endpoint --endpoint-name <endpoint-name>` fails with "Could not find", they serve nothing, and Models cost nothing: offer to delete each named Model with `aws sagemaker delete-model --model-name <model-name>` once the user confirms (permanent). Otherwise the endpoint exists: follow the check-later commands in Step 8.
- **Cell 4 or the check-later command reports `InsufficientInstanceCapacity`** (`new`; with fallbacks,
  on every type): follow `capacity-error.md`, which offers every way forward in one reply.
- **Cell 4 or the check-later command reports `ResourceLimitExceeded`** (`new`): a quota does not
  cover the endpoint. Follow the rule for that error in Step 1 of `endpoint-quota.md`.
- **Cell 4 raises "Number of accelerator devices required must be specified"** (Multi-Adapter, `new`): the credentials lacked `ec2:DescribeInstanceTypes` when Cell 3 ran (Prerequisites), and the endpoint bills per instance-hour with no component on it. Once the user grants it, confirm Step 5 again with a new endpoint name (a second endpoint, billed per instance-hour) or with deleting this one, its configuration and Model first (Cleanup, `new`; permanent), then re-run Cells 2–4.
- **"ModuleNotFoundError" for vllm_async_service, or the endpoint or base inference component fails its health check**: the configuration's container (LMI 0.31.0 has no such entrypoint) or its `MinMemoryRequiredInMb` does not suit the instance. Tell the user that the failed endpoint still bills per instance-hour until it is deleted, and offer another published configuration from Step 2 rather than editing it. A retry needs a new endpoint name, which provisions a second endpoint billed per instance-hour at that configuration's rate, or deleting the failed endpoint, its configuration and Models (Cleanup, `new`) first, once the user confirms (permanent).
- **"Inference Component Name header is required"** (Multi-Adapter): Must pass `InferenceComponentName` when invoking the endpoint.
- **Console shows "Missing required key 'ModelName'"**: This is a console UI issue, not a deployment issue. The endpoint works correctly.
- **Adapter inference component fails**: check that the adapter weights exist with `aws s3 ls <model-s3-uri>/checkpoints/hf/` (from a model package, `<package-s3-uri>/model/checkpoints/hf/`), and that the execution role can read them with `aws iam simulate-principal-policy --policy-source-arn <role-arn> --action-names s3:GetObject --resource-arns <adapter-object-arn>`.
- **`ValidationException` ... not allowed to use TracingConfig**: the service refused trace capture for this account. Ask the user to choose: contact the user's AWS account team about trace capture (no API changes this), or deploy without trace capture, after which model monitoring cannot score the endpoint and turning trace capture on later needs a new endpoint configuration (Out of Scope in the main workflow), by setting `TRACE_CAPTURE_ENABLED = False` in Cell 2. Then re-run Cell 2 and Cell 4, not Cell 3, because Cell 3's Model already exists; in a script, first delete that Model with `aws sagemaker delete-model --model-name <endpoint-name>` (permanent; the script rebuilds it), and say so in the choice. On a single-model real-time endpoint, also see the `Merged Model:` or `Fallback Models:` item.
- **Cell 5 warns "Trace capture is not on"** (`new`): the endpoint exists and bills without trace capture, and the run-log entry records it off; never report it as on. Tell the user model monitoring cannot score it, and rerun the `sdk-getting-started` version check, the read-only first command of Step 1 in `../../sdk-getting-started/references/sagemaker-python-sdk-setup.md`: `python -c "from importlib.metadata import version; print(version('sagemaker'))"`. If the SDK is below the baseline, handle it as the "No module named 'sagemaker.core'" item above says, then offer to keep the endpoint or to delete it (Cleanup, `new`; permanent) and redeploy, a new endpoint billed per instance-hour. If it meets the baseline, tell the user that SageMaker created the endpoint configuration without trace capture although Cell 4 asked for it, and give best-effort guidance: this workflow has no validated cause or fix for it.
- **Unknown parameter in input: "TracingConfig"**: the installed botocore predates trace capture. Report the error, and ask the user before running the `sdk-getting-started` Step 1 install command with `--upgrade` added, in that environment (Step 1 alone keeps an installed boto3): it moves the SageMaker Python SDK, boto3 and botocore to the newest releases the setup's range allows. It changes only that Python environment and costs nothing on AWS, and it can be undone as the "No module named 'sagemaker.core'" item says. Once it succeeds, restart the notebook kernel, because botocore keeps the old model loaded; in `new`, delete Cell 3's Model with `aws sagemaker delete-model --model-name <endpoint-name>` once the user confirms (permanent; Cell 3 rebuilds it); then re-run Cells 2–4. On a single-model real-time endpoint, also see the `Merged Model:` or `Fallback Models:` item.

## Post-Deployment Summary

After the notebook runs successfully, tell the user:

- **Endpoint**: `[ENDPOINT_NAME]` is now InService
- **How to invoke**: Use SageMaker runtime `InvokeEndpoint`; on a Multi-Adapter Endpoint, with `InferenceComponentName` set to the adapter component name (`inference_component_name` in the deployment's run-log entry)
- **Capture**: trace capture on or off as Cell 5 read it, and the sampling percentage
- **Billing**: The endpoint is billed by the hour while running, even when idle.
- **Cleanup**, by `DEPLOY_MODE`:
  - `new`: delete the adapter inference component, then the base inference component, then the endpoint, waiting for each deletion to complete, then the endpoint configuration and the model:
    1. `aws sagemaker delete-inference-component --inference-component-name <adapter-ic-name>`
    2. `aws sagemaker delete-inference-component --inference-component-name <base-ic-name>`
    3. `aws sagemaker delete-endpoint --endpoint-name <endpoint-name>`
    4. `aws sagemaker delete-endpoint-config --endpoint-config-name <endpoint-name>`
    5. `aws sagemaker delete-model --model-name <endpoint-name>`
    6. Captured traces stay in CloudWatch Logs and bill as storage until deleted. List the log groups that name the endpoint (`aws logs describe-log-groups --log-group-name-pattern <endpoint-name>`) and show the user every match; container logs are the `/aws/sagemaker/Endpoints/` and `/aws/sagemaker/InferenceComponents/` groups. Ask the user which to delete, say that deletion is permanent, then run `aws logs delete-log-group --log-group-name <log-group-name>` for each one they choose.

    A single-model real-time endpoint has no components: run steps 3–6, then delete the `-merged` Model, if any (the deployment entry's `merged_model_name`, or the `Merged Model:` name Cell 4 printed), with `aws sagemaker delete-model --model-name <merged-model-name>`. Then run `aws sagemaker delete-model --model-name <fallback-model-name>` for each value of the deployment entry's `instance_pool_model_names`, or of the `Fallback Models:` Cell 4 printed. When autoscaling is on, read `autoscaling.md` § Common Issues (Deleting the endpoint) first.
  - `add`: delete only the added component, `aws sagemaker delete-inference-component --inference-component-name <adapter-ic-name>`; the endpoint and base component are shared. Then delete the Model Cell 3 built, which has the same name: `aws sagemaker delete-model --model-name <adapter-ic-name>`. If the endpoint was associated with a project, remove that only once the user confirms nothing else on the endpoint needs it: `aws sagemaker delete-association --source-arn <endpoint-lineage-arn> --destination-arn <project-context-arn>`, with the lineage ARNs the association used (`../../projects/references/resource-association.md`).
  - `replace`: for an adapter component, delete the Model Cell 3 built, which the component does not use: `aws sagemaker delete-model --model-name <endpoint>-adapter-<timestamp>`; a non-adapter component now serves that Model, so keep it. Remove a project association made for this run as `add` describes. To restore the previous model, run `replace` again with the model an earlier deployment entry for that component records (training job or model package; `run_log.py list --project-dir <project-dir> --kind artifact --status deployed` lists them). With no such entry, there is no validated way to restore it; offer best-effort help, such as `replace` from a training job or model package the user names.
- **Autoscaling** (single-model `new` only): when Cells 8–12 ran, the bounds and policy they printed. Otherwise offer it as a next step (`autoscaling.md`): it needs a maximum instance count and a target, and with no benchmark yet, a benchmark first (Step 0A of the main workflow) measures the target. Turn nothing on until the user says yes.
- **Monitoring**: as Step 6b of the main workflow says; the deployment's run-log entry is the one whose `id` Cell 7 printed

<!-- markdownlint-disable-file MD033 -->
