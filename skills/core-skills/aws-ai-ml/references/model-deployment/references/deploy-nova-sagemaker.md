# Deploy Nova LoRA to SageMaker

## Scenario

- **Model Type**: Nova
- **Fine-tuning Method**: LoRA
- **Deployment Target**: SageMaker real-time endpoint
- **Approach**: SageMaker ModelBuilder, built directly from the training job or model package

## Overview

Deploys a Nova fine-tuned model to a SageMaker endpoint using `ModelBuilder`.

Nova deploys as a model-on-variant (no inference components), so you invoke the endpoint directly without specifying an `InferenceComponentName`.

**Required inputs** (collected in the steps below):

- Training job name or model package ARN
- Instance type
- IAM execution role ARN
- AWS region
- Endpoint name

## Prerequisites

Runs on the SDK `sdk-getting-started` installs. Do not install or upgrade it here; that can change the SDK that `sdk-getting-started` checked, and a running kernel keeps the old one loaded.

## Workflow

### Step 1: Gather the Training Job Name or Model Package ARN

Confirm you have the training job name or model package ARN from Step 1 of the main workflow. Set the one you have and set the other to `None`:

- **Training job name** → `TRAINING_JOB_NAME`
- **Model package ARN** → `MODEL_PACKAGE_ARN`

For a model package that is not `Restricted`, use the training job Step 1 of the main workflow finds for it.

### Step 2: Determine Instance Type

For this step, you need: **the instance type.**

First, determine the Nova variant from the model package: the ARN given, or for a training job, `aws sagemaker describe-training-job --training-job-name <training-job-name> --query OutputModelPackageArn`. Then `aws sagemaker describe-model-package --model-package-name <model-package-arn> --query "InferenceSpecification.Containers[0].BaseModel.HubContentName"` gives the variant (e.g., `nova-textgeneration-micro`).

The SageMaker Python SDK's hosting configurations accept exactly these instance types per variant (Default marked), and `ModelBuilder.build()` rejects any other. The lists mirror that SDK and may change with it; [Supported models and instances](https://docs.aws.amazon.com/nova/latest/userguide/nova-model-sagemaker-inference.html#nova-sagemaker-inference-supported) gives the service's own list:

Nova Micro (`nova-textgeneration-micro`): ml.g5.12xlarge, ml.g5.24xlarge (Default), ml.g6.12xlarge, ml.g6.24xlarge, ml.g6.48xlarge, ml.g6e.xlarge, ml.g6e.2xlarge, ml.g6e.4xlarge, ml.p5.48xlarge

Nova Lite (`nova-textgeneration-lite`): ml.g6.12xlarge, ml.g6.24xlarge, ml.g6.48xlarge (Default), ml.p5.48xlarge

Nova Lite v2 (`nova-textgeneration-lite-v2`): ml.g6.48xlarge, ml.p5.48xlarge (Default)

Nova Pro (`nova-textgeneration-pro`): ml.p5.48xlarge (Default)

Present the variant's instance types and ask the user to choose one. Larger instances cost more; every g5, g6 and g6e configuration runs an 8K context, larger ones serve as many or more concurrent requests, and only p5 raises the context. Recommend fallback instance types as Step 4c of the main workflow says. If the deploy fails for capacity, report the error and ask the user whether to try another listed type: that re-runs Cells 2–4 with the new type and a new endpoint name, which provisions a new endpoint billed per instance-hour, and deleting the failed endpoint, its configuration and models needs the user's confirmation.

Step 4d of the main workflow reads the quota headroom of the chosen type and every candidate fallback type (`endpoint-quota.md`). A deploy that fails with `ResourceLimitExceeded` follows the rule for that error in Step 1 of that reference, not another listed type.

The chosen instance type is shown again in the Step 6 configuration summary, where the user approves the deployment.

### Step 3: Verify IAM Role

Determine the role as the OSS pathway does (`deploy-oss-sagemaker.md`, Step 3): a training-job deploy reuses that job's role (from Step 1 via `describe-training-job`); a model-package deploy uses the `sdk-getting-started` execution role. State it; the configuration step below confirms it.

### Step 4: Confirm Region

The region comes from the training job (Step 1 of the main workflow) or the model package ARN (`arn:aws:sagemaker:<region>:...`). Nova on SageMaker inference is available in the regions [Supported AWS Regions](https://docs.aws.amazon.com/nova/latest/userguide/nova-model-sagemaker-inference.html#nova-sagemaker-inference-regions) lists; this may change. The SageMaker Python SDK also builds Nova only in us-east-1, us-west-2, eu-west-2, and ap-northeast-1, and Cell 3 raises "Nova deployment is not supported in region" anywhere else. If the user's region is not in both, tell them this pathway has no validated workflow there and proceed with best-effort guidance outside this template.

### Step 5: Choose Endpoint Name

Suggest a name based on the model, e.g., `nova-micro-deploy-<timestamp>`. Ask the user to confirm or provide their own. The name is shown again in the Step 6 configuration summary, where the user approves the deployment.

### Step 6: Confirm Configuration

Show the user the deployment setup and ask them to approve it. It must state:

- Model: [base-model-name] fine-tuned with LoRA (e.g., "Nova Micro fine-tuned with LoRA")
- Target: SageMaker real-time endpoint
- Source: training job `[name]` | model package `[arn]`
- Instance types: [in priority order, the chosen one marked, with tradeoffs as Step 4c of the main workflow (`fallback-instance-types.md`) says]
- IAM role: [arn]
- Region: [region]
- Endpoint name: [name]
- Trace capture: on, [n]% sampling, request and response payloads (customer prompts and responses) | off (the user opted out)
- Tracing prerequisites: as Step 4b of the main workflow says
- Endpoint quota: as Step 2 of `endpoint-quota.md` says
- Autoscaling: only when the user raised scaling or traffic, or a target exists, as `autoscaling.md` § During a Deployment says
- Cost: the endpoint bills per instance-hour until it is deleted; traces bill as CloudWatch Logs ingestion and storage
- Undo: delete it as Cleanup in the Post-Deployment Summary describes; traces already captured stay in CloudWatch Logs and bill until deleted

⏸ Wait for user approval.

### Step 7: Generate Code

Read `../references/code_output_guide.md` for output format rules.

If a project directory already exists (from earlier in the workflow), use it. Otherwise, load the **directory-management** reference to set one up.

The project directory is `./<project-name>/` under the working directory, never `~` or `/tmp`:
`code_output_guide.md` § _Project Directory_ has the rule.

## Code Structure

### Markdown Header

Begin the notebook with a markdown cell whose only content is the title
`# Deploy Nova Fine-Tuned Model to SageMaker`.

### Cells

Each cell's content comes from `../code_templates/deploy-nova-sagemaker.py`, split on the `# Cell N:` comments. Each marker starts a new notebook cell — everything between one marker and the next becomes that cell's content.

- **Cell 1**: Setup (installs nothing; see Prerequisites)
- **Cell 2**: Configuration
- **Cell 3**: Build Model
- **Cell 4**: Deploy Endpoint (passes `tracing_config`, which sets trace capture on the endpoint configuration it creates)
- **Cell 5**: Verify Trace Capture (reads `Endpoint.get(...).tracing_config`; warns, without raising, if it was requested and is off; prints the instance types the endpoint runs on)
- **Cell 6**: Test Inference
- **Cell 7**: Record the Deployment (one run-log entry, with the trace-capture setting, the fallback instance types as `fallback_instance_types`, and their Models as `instance_pool_model_names`)
- **Cells 8–12** (only when the user turned autoscaling on): Cells 1–5 of `../code_templates/endpoint-autoscaling.py`, as `autoscaling.md` § During a Deployment says

### Placeholders

Cell 2:

- `[REGION]` → AWS region (e.g., `us-west-2`)
- `[TRAINING_JOB_NAME]` → Training job name (e.g., `nova-micro-sft-20260515`). Set to `None` (unquoted) when deploying from a model package ARN.
- `[MODEL_PACKAGE_ARN]` → Model package ARN, when the model arrived as one (`arn:aws:sagemaker:<region>:<account-id>:model-package/<group-name>/<version>`, e.g. `arn:aws:sagemaker:us-west-2:111122223333:model-package/support-nova/3`). Set to `None` (unquoted) when deploying from a training job name. Exactly one of the two is set.
- `[ROLE_ARN]` → IAM execution role ARN (e.g., `arn:aws:iam::111122223333:role/SageMakerExecutionRole`)
- `[INSTANCE_TYPE]` → one of the variant's instance types from Step 2 or, with fallbacks, priority 1 of the order the user confirmed in Step 6 (e.g., `ml.g6e.xlarge`)
- `[ENDPOINT_NAME]` → the endpoint name from Step 5 (e.g., `nova-micro-deploy-20260515`)
- `[PROJECT_DIR]` → local project directory whose `run-log.jsonl` records the deployment (Step 7), e.g., `./my-project`
- `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` → as `../../directory-management/overview.md` § _Run Log_ describes them; Cell 7 records the deployment as one `artifact` entry with status `deployed`
- `FALLBACK_INSTANCE_TYPES` (a setting, not a placeholder) → `[]`, or the fallback instance types the user confirmed in Step 6, in priority order (Step 4c of the main workflow), e.g. `["ml.g6e.2xlarge", "ml.g6e.4xlarge", "ml.g6.12xlarge", "ml.g5.24xlarge"]`
- `INSTANCE_PROVISION_TIMEOUT_SECONDS` (a setting, not a placeholder) → `1200`, or the number of seconds the user asks for, within the range in Step 4c of the main workflow (`fallback-instance-types.md`)
- `TRACE_CAPTURE_ENABLED`, `TRACE_SAMPLING_PERCENTAGE` (settings, not placeholders) → `True`, `100`, as Step 4b of the main workflow describes; `TRACE_CAPTURE_ENABLED = False` only when the user asks to deploy without trace capture (Step 4b of the main workflow, or Common Issues)

### Step 8: Provide Run Instructions

Tell the user how to run the cells:

- Cell 1 — setup note; the SageMaker SDK comes from `sdk-getting-started`, so nothing to install
- Cell 2 — set configuration values
- Cell 3 — build model via ModelBuilder (~30s, creates SageMaker Model resource)
- Cell 4 — deploy endpoint with trace capture (waits for InService, ~10-15 min)
- Cell 5 — verify trace capture and print the instance types the endpoint runs on
- Cell 6 — test inference with a sample prompt
- Cell 7 — records the deployment in the project's run log; it prints the entry's `id`
- Cells 8–12 — with autoscaling on, turn it on once the endpoint is InService and print what was set

Cell 4 waits on AWS, names the endpoint, and is checked the same way as in `deploy-jumpstart-sagemaker.md` (Step 7); once it is InService, run Cells 5–7 (5–12 with autoscaling on).

## Common Issues

- **"No module named 'sagemaker.core'" or "No module named 'sagemaker.train'"**: the SDK from `sdk-getting-started` is missing or below its baseline. Report the error, and ask the user before re-running the `sdk-getting-started` Step 1 install, which installs a release at or above the baseline when the installed one is older; it changes only that Python environment and costs nothing on AWS, and the versions installed before can be put back by reinstalling those exact versions with pip, so record them first (`pip show sagemaker sagemaker-core sagemaker-serve sagemaker-train sagemaker-mlops boto3 botocore`). Once it succeeds, restart the notebook kernel, because the old SDK and service model stay loaded in it, and re-run the cells from Cell 2.
- **"Must setup local AWS configuration with a region"**: Set `AWS_DEFAULT_REGION` env var or configure `~/.aws/config`
- **"Cannot create already existing endpoint configuration"**: An endpoint with that name already exists. Propose a different name and confirm it with the user (re-running Cells 2–4 provisions a new endpoint billed per instance-hour); delete the existing one only if the user confirms it is theirs to remove, saying that deletion is permanent and that what it serves stops.
- **A `TracingConfig` error at Cell 4**: handle it as the matching item in the Common Issues of `deploy-oss-sagemaker.md` says, with this template's cells: to deploy without trace capture, set `TRACE_CAPTURE_ENABLED = False` and re-run Cells 2 and 4, which reuse Cell 3's Model; when Cell 3 must re-run too (in a script, or after a kernel restart), first delete that Model with `aws sagemaker delete-model --model-name <model-name>` (Cell 3 prints it) once the user confirms (permanent; Cell 3 rebuilds it).
- **Cell 5 warns "Trace capture is not on"**: handle it as that item in the Common Issues of `deploy-oss-sagemaker.md` says, deleting with this reference's Cleanup.
- **Cell 4 printed `Fallback Models:` other than `{}`, then raised**: handle it as the `Merged Model:` or `Fallback Models:` item in the Common Issues of `deploy-oss-sagemaker.md` says, checking as Step 7 of `deploy-jumpstart-sagemaker.md` says and deleting with this reference's Cleanup.
- **Endpoint fails to reach InService**: read the reason with the check-later command (`FailureReason`) and report it to the user; container logs are in the `/aws/sagemaker/Endpoints/<endpoint-name>` log group. Common causes: wrong instance type for the model size, or IAM role missing permissions.

## Post-Deployment Summary

After the notebook runs successfully, tell the user:

- **Endpoint**: `[ENDPOINT_NAME]` is now InService
- **How to invoke**: use the SageMaker runtime `InvokeEndpoint`; no `InferenceComponentName` (Cell 6 shows the request body)
- **Capture**: trace capture on or off as Cell 5 read it, and the sampling percentage
- **Billing**: the endpoint is billed by the hour while running, even when idle
- **Cleanup**: `aws sagemaker delete-endpoint --endpoint-name <endpoint-name>`, then
  `aws sagemaker delete-endpoint-config --endpoint-config-name <endpoint-config-name>` (from
  `aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --query EndpointConfigName`, read
  before the endpoint is deleted), then `aws sagemaker delete-model --model-name <model-name>` (Cell 3
  prints it), then delete the fallback Models as the single-model Cleanup of `new` in
  `deploy-oss-sagemaker.md` says. Offer to delete captured traces as step 6 of the `new` Cleanup in
  `deploy-oss-sagemaker.md` describes. When autoscaling is on, read `autoscaling.md` § Common Issues (Deleting the endpoint) first.
- **Autoscaling**: when Cells 8–12 ran, the bounds and policy they printed. Otherwise offer it as a next step (`autoscaling.md`): it needs a maximum instance count and a target, and with no benchmark yet, a benchmark first (Step 0A of the main workflow) measures the target. Turn nothing on until the user says yes.
- **Monitoring**: as Step 6b of the main workflow says; the deployment's run-log entry is the one whose `id` Cell 7 printed
