# Deploy a JumpStart Foundation Model to a SageMaker Endpoint

## Scenario

- **Model Type**: open-weight foundation model resolved through **SageMaker JumpStart** (a base
  model, identified by a JumpStart model id — NOT a fine-tuned training job)
- **Deployment Target**: SageMaker real-time endpoint, or an asynchronous endpoint for requests that
  are longer than the real-time limit (`async-inference.md`)
- **Approach**: SageMaker Python SDK v3 `ModelBuilder.from_jumpstart_config(...)`, deployed from the
  **deployment config emitted by the model-selection reference**

## Overview

Deploys a base JumpStart foundation model to a real-time endpoint. With the `async_inference` block,
the same template deploys the model to an asynchronous endpoint. This pathway is the deployment
half of the base-model flow: the **model-selection** reference chose the model and instance type (and,
where the model has hosting configs, the config it optimized for) and hands them over. This reference
maps those onto the v3 SDK config objects and does **not** re-derive anything from the model spec.
It is a thin passthrough with safe defaults for the fields model-selection does not supply (see the
input contract below).

The v3 SDK (the SageMaker Python SDK that `sdk-getting-started` installs) has **no** `sagemaker.jumpstart` module and **no** `JumpStartModel`
class. A JumpStart model is deployed by building a `JumpStartConfig` + `Compute` and calling
`ModelBuilder.from_jumpstart_config(...)`. The SDK resolves the serving container, environment, and
inference-component sizing internally from the config — the deployment code never digs into the
model spec or `HubContentDocument`.

### The input contract (from model-selection)

The template consumes a flat `CONFIG` dict. model-selection's Step 6 hand-off emits **ten**
fields — `model_id`, `hub_name`, `hub_content_name`, `model_version`, `instance_type`,
`inference_config_name`, `model_access`, `license`, `example_payload`, and
`fallback_instance_types`. Every value except the user-confirmed `instance_type`,
`inference_config_name`, and `fallback_instance_types` is copied from the model's live Hub
document (`get_model_details.py`). The remaining fields are deployment-side with safe defaults.

| Config field              | v3 destination                                                                                      | Producer / default                                                                                                                                                                        |
| ------------------------- | --------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `model_id`                | `JumpStartConfig.model_id` (necessary)                                                              | **model-selection** (public JumpStart model ID)                                                                                                                                           |
| `hub_name`                | `JumpStartConfig.hub_name`, as its ARN (necessary)                                                  | **model-selection** (the Hub it was selected from, `SageMakerPublicHub` by default)                                                                                                       |
| `hub_content_name`        | `JumpStartConfig.hub_content_name` (necessary)                                                      | **model-selection** (the model's name in that hub; equals `model_id` in the public hub)                                                                                                   |
| `model_version`           | `JumpStartConfig.model_version` (necessary)                                                         | **model-selection** (the resolved `HubContentVersion`)                                                                                                                                    |
| `instance_type`           | `Compute.instance_type` (necessary)                                                                 | **model-selection** (user-confirmed), or the AI Recommendation Job's type (Step 0B of the main workflow), or priority 1 (Step 4c of the main workflow), or Step 4's `--instance-type` run |
| `inference_config_name`   | `JumpStartConfig.inference_config_name`                                                             | **model-selection** (the config it chose; `null` when the model has no labeled configs)                                                                                                   |
| `model_access`            | the Step 4 license gate and `accept_eula` (necessary)                                               | **model-selection** (`open` or `gated` from the Hub document; a `subscription` model stops in model-selection)                                                                            |
| `license`                 | the Step 4 license gate                                                                             | **model-selection** (the Hub document `License`, or `null`)                                                                                                                               |
| `example_payload`         | Cell 6 first request (`content_type`, `body`, and `custom_attributes` when the Hub request has one) | **model-selection** (the Hub document example request, and `null` stops Cell 2)                                                                                                           |
| `fallback_instance_types` | `deploy(fallback_instance_types=...)`                                                               | **model-selection** (unordered candidates; Step 4c of the main workflow orders them and the user confirms), plus the type Step 0B of the main workflow replaced; default `[]`             |
| `instance_count`          | `Compute.instance_count`                                                                            | deployment default `1` unless supplied                                                                                                                                                    |
| `accept_eula`             | `JumpStartConfig.accept_eula`                                                                       | deployment-owned (set at the license gate, Step 4 of the main workflow)                                                                                                                   |
| `env_vars`                | `from_jumpstart_config(env_vars=...)`                                                               | deployment default `None` unless supplied                                                                                                                                                 |
| `capacity_reservation`    | `CapacityReservationConfig.MlReservationArn` on the endpoint config's production variant            | `references/reserved-capacity.md`, or the block model-selection's hand-off carries; default `None` (on-demand capacity)                                                                   |
| `async_inference`         | `deploy(inference_config=AsyncInferenceConfig(...))`, and the S3 prefix that gets the first request | `async-inference.md`, which Step 4 of this reference enters. The default is `None` (a real-time endpoint)                                                                                 |

`inference_config_name` is tri-state: a real config name deploys that specific config; `None` lets
the SDK resolve the spec's top-ranked config; `None` for a model with no labeled configs is a plain
base deploy. Deployment honors whatever value it receives — never override it.

`model_id`, `hub_name`, `hub_content_name`, `model_version`, `instance_type`, and `model_access`
are **all necessary** for an endpoint of each mode. The template fails fast if one is missing.
`model_version` pins the exact Hub version model-selection read, so the deployed model and the
manifest agree. `hub_name` and `hub_content_name` make the SDK resolve the content from the
selected hub: a private hub stores curated public models as `ModelReference` content, and without
these two fields the SDK deploys the public hub version instead.

### Hardening the hand-off

The config comes from another reference, so treat it as untrusted. The template's Cell 2 defines
`validate_deployment_config(cfg)` and calls it before building — it fails fast with a clear,
actionable message when the config is missing fields or otherwise broken, rather than failing deep
in the SDK or silently misbehaving. It checks:

- `CONFIG` is a dict (a `None`/list/string hand-off is rejected with a readable error)
- `model_id`, `hub_name`, `hub_content_name`, `model_version`, and `instance_type` are non-empty
  strings and not un-substituted placeholders
- `instance_count` is a positive integer (`bool` rejected — it is a subclass of `int`)
- `inference_config_name` is a non-empty name or `None` (an empty string would be treated as a
  real config name and fail deep in the SDK)
- `model_access` is `open` or `gated`, and a `gated` model has `accept_eula=True` — a gated model
  without explicit acceptance stops here instead of failing in `CreateModel` with
  `accept_eula must be set to True to deploy this model`
- `license` is a string or `None`
- `example_payload` is a dict with a non-empty `content_type` and a non-empty `body`. A `None` value stops Cell 2
  before Cell 4 deploys a billable endpoint, with the `HubContentMarkdown` command to get a request
- `accept_eula` is a **real bool** — a non-bool such as the string `"false"` is truthy in Python
  and could silently auto-accept a gated model's license, so it is rejected (a safety check)
- `env_vars` is `None` or a flat dict of string → string
- `fallback_instance_types` is a list of non-empty instance types, not un-substituted placeholders
- `custom_attributes` of `example_payload`, when present, is a non-empty string

`validate_capacity_reservation(cfg, region, deploy_instance_type)` runs next. With a
`capacity_reservation` block it checks that the ARN is a `training-plan/` or `ml-reservation/` ARN
matching `kind`, that it is in the deployment region, that `instance_type` is one of the reserved
types, and that neither `fallback_instance_types` nor `DEPLOY_INSTANCE_TYPE` is set.

`validate_async_inference(cfg)` runs next, on an `async_inference` block. It checks that `s3_uri` is a
prefix in an S3 bucket with no trailing slash, and not a bucket alone. It also checks that
`invocation_timeout_seconds` is an integer from 1 to 3600. Last, Cell 2 checks `RUN_LOG_ITERATION` and the
three settings of the first request of an asynchronous endpoint (§ Placeholders).

Keep this validator in the generated notebook. It is the runtime guard; the agent-time check in
Step 1 is the first line of defence.

### Deployment-owned fields (NOT from model-selection)

`role_arn`, `endpoint_name`, and `model_name` are owned by this reference, not model-selection. Collect
them in the steps below.

## Prerequisites

### SDK Version

Runs on the SDK `sdk-getting-started` installs. Do not install
or upgrade it here; that can change the SDK that `sdk-getting-started` checked, and a running kernel keeps the old one loaded. Its `JumpStartConfig` accepts `hub_content_name`,
which the private-hub path depends on. Do not use the v2 `JumpStartModel` / `sagemaker.enums.EndpointType`
/ `sagemaker.compute_resource_requirements` imports — they do not exist in v3, which is what the
user's environment runs. Write the template's v3 calls even when no SDK is installed where you run
or the user asks for a custom script; v2 code fails in their environment.

## Key Gotchas

- **Do not re-resolve the config.** model-selection already picked `instance_type` and
  `inference_config_name`. Do not call `get_config_names` / `list_deployment_configs` or read the
  `HubContentDocument` here — pass the dict through. The SDK resolves container/env/sizing from the
  config name.
- **`inference_config_name` must be valid or `None`.** A name the model doesn't expose fails inside
  `from_jumpstart_config`. model-selection validates the name against `get_config_names` before
  emitting it, so treat a non-`None` value as trusted.
- **Pass the Hub ARN, not the Hub name.** Cell 3 looks up the ARN of `CONFIG["hub_name"]` with
  `Hub.get` and passes it to `JumpStartConfig` as `hub_name`, so the SDK takes the model artifact
  URI from that Hub.
- **Gated models**: `accept_eula` defaults to `False`, the correct value for an `open` model. The
  `accept_eula` paragraph of § Placeholders holds the rule for setting it. `model_access` in the hand-off,
  which model-selection read from the live Hub document, says whether the model is gated.
  model-selection `overview.md` Step 4a is the one definition of the `open`, `gated`, and
  `subscription` values and of the Hub document fields behind them.
- **Subscription models**: a `subscription` model is a SageMaker Marketplace model, and a
  subscription is necessary. This reference has no validated workflow for it, and model-selection
  stops before the hand-off. The template rejects `model_access` values other than `open` and
  `gated`.
- **First request shape**: Cell 6 sends the Hub document's `example_payload`. TGI and LMI text
  containers expect `{"inputs": ...}`, and OpenAI-compatible vLLM and SGLang containers expect
  `{"messages": [...]}`. A fixed payload fails on the other family. When `example_payload` is
  `null`, Cell 2 stops before the build and asks for a request from the model's `HubContentMarkdown`.
- **Request route**: some containers route on `CustomAttributes` (for example `route=/v1/videos/sync`).
  Cell 6 sends the `custom_attributes` of the `example_payload` with the request.
- **Endpoint mode**: an endpoint takes real-time requests or asynchronous requests, never the two. The endpoint
  configuration holds the mode, so Step 4 decides it before the deployment.

## Topology note (single-model endpoint)

`from_jumpstart_config(...).deploy(endpoint_name=...)` deploys a **single-model endpoint**. The
endpoint is real-time, or asynchronous with the `async_inference` block.
Inference-component (IC) packing is not part of this contract: adding it requires
a new field in the model-selection → deployment config (e.g. `endpoint_type` plus resource
requirements) so both references agree. Without that field, deploy the single-model endpoint as
above.

## Workflow

### Step 1: Confirm and validate the deployment config

You should already have the config dict from the model-selection reference (`model_id`,
`hub_name`, `hub_content_name`, `model_version`, `instance_type`, `inference_config_name`,
`model_access`, `license`, `example_payload`). Before generating any code, examine the
hand-off:

- It must contain a non-empty `model_id`, `hub_name`, `hub_content_name`, `model_version`, and
  `instance_type`.
- `model_access` must be `open` or `gated`. A `subscription` model has no validated workflow here:
  tell the user a SageMaker Marketplace subscription is necessary and offer best-effort guidance.
- `accept_eula`, if present, must be a boolean (not a string).
- `inference_config_name`, if present, must be a real name or `null` — never an empty string.
- `example_payload` must hold `content_type` and `body`. When the hand-off carries `null`, read the
  request format from the model's `HubContentMarkdown` and set it before you generate the notebook.

If the config is missing, not a dict, or missing a necessary field, do **not** generate a
deploy notebook. Go back to the model-selection reference to produce a valid config rather than
guessing values. The generated notebook also self-validates at runtime (see "Hardening the
hand-off" above), but catching it here avoids emitting a notebook that will fail.

### Step 2: Verify IAM Role

`role_arn` is owned by this reference, not model-selection, and a JumpStart base deploy has no training
job to extract it from. Use the IAM execution role from the conversation or `sdk-getting-started`; if neither has one,
list the roles that trust SageMaker (`aws iam list-roles --query "Roles[?contains(to_string(AssumeRolePolicyDocument), 'sagemaker.amazonaws.com')].Arn"`) and ask the user to choose one, or for another
role if none is listed or listing is denied. State it; the configuration step below confirms it.

### Step 3: Confirm Region

Take the region from the conversation, `sdk-getting-started`, or
`python -c "import boto3; print(boto3.session.Session().region_name)"`; ask the user only if none
gives one. State it; the configuration step below confirms it.

### Step 4: Confirm Configuration

**An instance type or family the user names that is not `instance_type`** (e.g. `ml.g7`): run
`python model-deployment/scripts/list_hosting_configs.py --region <region> --base-instance-type <hand-off-instance-type> --published-instance-types <hand-off-fallback-instance-type> ... --instance-type <instance-type-or-family>`
in the `sdk-getting-started` environment; Cell 2 takes the values it prints. Step 4d of the main workflow reads the quota
headroom of the `DEPLOY_INSTANCE_TYPE` it prints (`endpoint-quota.md`). When that type does not fit, a published type
is one more way forward. If the run exits non-zero, tell the user its reason. If the reason starts with "The SageMaker Python
SDK in this environment lacks", do the "No module named 'sagemaker.core'" item of Common Issues in
`deploy-oss-sagemaker.md` and run the script again; otherwise offer a published type, another type, or a re-run once
they grant a denied `ec2:DescribeInstanceTypes`; never substitute a type.

Recommend fallback instance types as Step 4c of the main workflow says; with a `DEPLOY_INSTANCE_TYPE`,
set `fallback_instance_types` to `[]` instead.

**Endpoint mode.** The endpoint is real-time, and `async_inference` stays `None`, unless one of these
conditions holds:

- `async_inference_recommended` is `true` in the `get_model_details.py` output that Step 4 of `../overview.md` read,
  and the model is not a text generation or chat model. The agent determines that from `task` in the same output.
- The user asks for an asynchronous endpoint.
- The user describes a request for which `async-inference.md` § _Real-Time or Asynchronous_ says that
  asynchronous is necessary.

`async_inference_recommended` is a hint, as `async-inference.md` § _Real-Time or Asynchronous_ says. A caller
usually waits for the reply of a text generation or chat model. Thus the hint alone is no condition for such
a model, and its target stays real-time. For such a model with the hint, say in the setup below that the Hub
document has the hint. In the same setup, ask the user to confirm that each request ends before the real-time
limit of that section, or streams. If the user says that a request does not, the third condition holds.

When one condition holds, read `async-inference.md` and follow its § _Deploy a JumpStart Base Model to an
Asynchronous Endpoint_. That section gives the S3 checks to do at this step and the `async_inference` block.
It also gives the lines to add to the setup below.

Show the user the deployment setup and ask them to approve it. It must state:

- Target: SageMaker real-time endpoint | SageMaker asynchronous endpoint, with the reason
- JumpStart model: [model_id] (hub [hub_name], content [hub_content_name], version [model_version])
- Access: [model_access] — license [license]
- Inference config: [inference_config_name, or "SDK top-ranked default"]
- Instance types: [in priority order, the chosen one marked, with tradeoffs as Step 4c of the main workflow (`fallback-instance-types.md`) says | `DEPLOY_INSTANCE_TYPE`, which runs `instance_type`'s container unvalidated, so it can fail to deploy]; [instance_count] instance(s) in total
- Endpoint: `[endpoint_name]`; model: `[model_name]`
- First request: [example_payload content_type and body, and custom_attributes when it has one]
- Reserved capacity: training plan [name], ends [end]; if the plan has no free instance, the deploy fails and nothing runs on demand | ML reservation [name]; if SageMaker can't place an instance on it, that instance runs on on-demand capacity, billed per instance-hour | none (on-demand capacity)
- Trace capture: on, [n]% sampling, request and response payloads (customer prompts and responses) | off (the user opted out)
- Tracing prerequisites: as Step 4b of the main workflow says
- Endpoint quota: as Step 2 of `endpoint-quota.md` says
- Autoscaling: only when the user raised scaling or traffic, or a target exists, as `autoscaling.md` § During a Deployment says
- IAM role: [role_arn]
- Region: [region]
- Cost: the endpoint bills per instance-hour until it is deleted; traces bill as CloudWatch Logs ingestion and storage
- Undo: delete it as Cleanup in the Post-Deployment Summary describes; traces already captured stay in CloudWatch Logs and bill until deleted

⏸ Wait for user approval.

### Step 5: Generate Code

Read `../references/code_output_guide.md` for output format rules.

If a project directory already exists (from earlier in the workflow), use it. Otherwise, load
the **directory-management** reference to set one up.

The project directory is `./<project-name>/` under the working directory, never `~` or `/tmp`:
`code_output_guide.md` § _Project Directory_ has the rule.

## Code Structure

### Markdown Header

Begin the notebook with a markdown cell whose only content is the title
`# Deploy a JumpStart Foundation Model to SageMaker`.

### Cells

Each cell's content comes from `../code_templates/deploy-jumpstart-sagemaker.py`, split on the
`# Cell N:` comments. Each marker starts a new notebook cell.

- **Cell 1**: Setup (installs nothing; see SDK Version)
- **Cell 2**: Configuration and validation (the config dict from model-selection + deployment-owned
  fields, plus `validate_deployment_config` which runs before the build)
- **Cell 3**: Build the model via `from_jumpstart_config`, with the ARN of `CONFIG["hub_name"]` as `hub_name`
- **Cell 4**: Deploy and wait for InService (trace capture per `TRACE_CAPTURE_ENABLED`). With a
  `capacity_reservation`, the same `deploy()` call runs with a botocore handler that adds
  `CapacityReservationConfig` to the endpoint config's production variant (with
  `CapacityReservationPreference: capacity-reservations-only` for a training plan, which
  SageMaker requires)
- **Cell 5**: Verify Trace Capture (reads `EndpointConfig.get(...).tracing_config`; warns, without raising, if it was requested and is off; prints the instance types the endpoint runs on; with a
  `capacity_reservation`, reads the variant's live `capacity_reservation_config` and warns when the
  endpoint is not running on the reservation)
- **Cell 6**: Test Inference
- **Cell 7**: Record the Deployment (one run-log entry with the endpoint, model, instance, fallback instance types as `fallback_instance_types` and their Models as `instance_pool_model_names`, the trace-capture setting, and `capacity_reservation` with `on_reservation`)
- **Cell 8**: Wait for the Result of the First Request (for an asynchronous endpoint, and only when the user chose the wait)
- **Cells 9–13** (only when the user turned autoscaling on): Cells 1–5 of `../code_templates/endpoint-autoscaling.py`, as `autoscaling.md` § During a Deployment says

**Endpoint mode.** Cell 5 prints the mode of each endpoint, as the endpoint configuration reads it. With an
`async_inference` block, five cells do more:

- Cell 4 writes the first request below a prefix of its own in `<s3_uri>/input`, before the deployment. Thus
  a later run of the cell does not replace a request that waits in the queue. Then it passes
  `inference_config=AsyncInferenceConfig(...)`, with the output path and the failure path, to the same `deploy()` call.
- Cell 5 warns, without raising, when the endpoint is real-time.
- Cell 6 calls `endpoint.invoke_async` on that request and records the request in the run log.
- Cell 7 records the block as `async_inference` in the run-log entry.
- Cell 8 does not wait, by default. With `WAIT_FOR_ASYNC_RESULT = True`, it waits for the result object or the
  failure object, and records which one shows. It saves the result below `<project-dir>/async-results/`.

Cell 7 records the deployment before the wait of Cell 8. Thus the run log holds the entry of the deployment
when Cell 8 raises. Cell 8 raises when the model writes a failure object for the first request. It also
raises when the wait ends with no result.

### Placeholders

The `CONFIG` dict fields (from model-selection):

- `[MODEL_ID]` → public JumpStart model id (for example `huggingface-reasoning-qwen3-06b`)
- `[HUB_NAME]` → the Hub model-selection selected the model from: `SageMakerPublicHub`, or the
  private Hub's name
- `[HUB_CONTENT_NAME]` → the model's name in that hub (equals `[MODEL_ID]` in the public hub)
- `[MODEL_VERSION]` → the resolved `HubContentVersion` model-selection read (for example `3.14.0`)
- `[INSTANCE_TYPE]` → the instance type model-selection resolved, or Step 0B of the main workflow set, or, with fallbacks, priority 1 of the order the
  user confirmed in this reference's Step 4, or the `CONFIG["instance_type"]` Step 4's `--instance-type` run printed
  (e.g., `ml.g4dn.xlarge`)
- `[MODEL_ACCESS]` → `open` or `gated`, from the Hub document
- `[LICENSE]` → a bare literal: the Hub document `License` string in quotes (`"Apache 2.0"`), or `None` when the document has none
- `[EXAMPLE_PAYLOAD]` → a bare literal: the `{"content_type": ..., "body": ...}` example request from the Hub document, as a dict, with its `custom_attributes` when the hand-off has one
- `fallback_instance_types` (a field, not a placeholder) → the fallbacks the user confirmed in this reference's Step 4, in
  priority order (Step 4c of the main workflow), e.g. `["ml.g6.xlarge", "ml.g5.xlarge"]`; `[]` for none
- `capacity_reservation` (a field, not a placeholder) → the block `references/reserved-capacity.md`
  recorded, or `None` for on-demand capacity
- `async_inference` (a field, not a placeholder) → `None` for a real-time endpoint, or the block that
  `async-inference.md` gives (for example
  `{"s3_uri": "s3://amzn-s3-demo-bucket/async-inference/openfold3-endpoint", "invocation_timeout_seconds": 3600}`)

Leave `inference_config_name` (`None` → SDK top-ranked, or a name from model-selection),
`instance_count`, and `env_vars` as model-selection provided them.

Deployment-owned fields:

- `[REGION]` → AWS region (e.g., `us-west-2`)
- `DEPLOY_INSTANCE_TYPE` (a setting, not a placeholder) → `None`, or the value Step 4's `--instance-type` run printed
- `INSTANCE_PROVISION_TIMEOUT_SECONDS` (a setting, not a placeholder) → `1200`, or the number of seconds the user asks
  for, within the range in Step 4c of the main workflow (`fallback-instance-types.md`)
- `[ROLE_ARN]` → IAM execution role ARN (e.g., `arn:aws:iam::111122223333:role/SageMakerExecutionRole`)
- `[ENDPOINT_NAME]` → name for the endpoint; the agent proposes one (e.g., `qwen3-06b-endpoint`)
- `[MODEL_NAME]` → name for the model resource; the agent proposes one (e.g., `qwen3-06b-model`)
- `TRACE_CAPTURE_ENABLED`, `TRACE_SAMPLING_PERCENTAGE` (settings, not
  placeholders) → `True`, `100`, as Step 4b of the main workflow describes;
  `TRACE_CAPTURE_ENABLED = False` only when the user asks to deploy without trace capture
  (Step 4b of the main workflow, or Common Issues)
- `WAIT_FOR_ASYNC_RESULT`, `WAIT_SECONDS`, `POLL_SECONDS` (settings, not placeholders) → `False`, `None`, `15`.
  They set the wait of Cell 8 for the first request of an asynchronous endpoint. `async-inference.md` gives
  `WAIT_FOR_ASYNC_RESULT` in its deployment section, and the two others in its Step 2.
- `[PROJECT_DIR]` → local project directory whose `run-log.jsonl` records the deployment (Step 5), e.g., `./my-project`
- `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` → as `../../directory-management/overview.md` § _Run Log_ describes them; Cell 7 records the deployment as one `artifact` entry with status `deployed`

`accept_eula` is a config field (not a `[...]` placeholder): it defaults to `False`, which is the
safe default and correct for open models — leave it as-is for them. Set it to `True` ONLY
after the user explicitly accepted the license terms of a gated model in Step 4 of the main workflow,
which shows an `open` model's license and continues without a pause. A model is gated when
`model_access` in the hand-off is `gated` (the model-selection `overview.md` Step 4a rule), whatever
its vendor or name. The gate is a property of the Hub document, not the vendor or the model name.
Never auto-accept, and never infer the gate from a table or a name.

### Step 6: Set the `accept_eula` flag in the generated code (gated models)

The license gate is Step 4 of the main `model-deployment` workflow, before Step 5 generates any code.
This subsection is **not** another gate: it only sets the `accept_eula` flag in the template that
Step 5 generated. Set it from `model_access` in the hand-off:

- **`open`**: leave `accept_eula=False`. This is the default, and no change is necessary. Step 4
  showed the license and asked for no acceptance.
- **`gated`**: set `accept_eula=True` only once the user accepted the license terms at the Step 4
  gate. If they did not accept, leave it `False` and tell them deployment cannot continue without
  license acceptance. The template's validator rejects a `gated` config with `accept_eula=False`,
  so the notebook stops before `CreateModel` instead of failing there.

For a `gated` model, Step 4 of the main workflow says why a "proceed" instruction is not license
acceptance. Without an explicit acceptance, keep `accept_eula=False`, present the license, and wait.

### Step 7: Provide Run Instructions

Tell the user how to run the cells:

- Cell 1 — setup note; the SageMaker SDK comes from `sdk-getting-started`, so nothing to install
- Cell 2 — configuration (the model-selection config dict + role/region/names)
- Cell 3 — build the model from the JumpStart config
- Cell 4 — deploy (waits for the endpoint to be InService, ~10-15 min)
- Cell 5 — verify trace capture and print the instance types the endpoint runs on
- Cell 6 — test inference with the Hub document's example request
- Cell 7 — record the deployment in the project's run log; it prints the entry's `id`
- Cell 8 — for an asynchronous endpoint, wait for the result of the first request, when the user chose the wait
- Cells 9–13 — with autoscaling on, turn it on once the endpoint is InService and print what was set

For an asynchronous endpoint, also say that Cell 4 writes the first request to S3 before the deployment.
Cell 6 prints the input location, the inference ID, the output location, and the failure location. It also
records the request in the run log. Cell 8 does not wait for the result, and Step 3 of `async-inference.md`
reads the result later. With `WAIT_FOR_ASYNC_RESULT = True`, Cell 8 waits for the result, for `WAIT_SECONDS`
at most.

Cell 4 waits on AWS (Running a Deployment in `code_output_guide.md`); name the endpoint. Check later
with
`aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --query "[EndpointStatus, FailureReason]"`. Once it is InService, run Cells 5–8 (5–13 with autoscaling on). If it is `Failed` because SageMaker could not provision the instances (`InsufficientInstanceCapacity`), stop there and follow `capacity-error.md` before anything else: no deletion, retry, pricing or other lookup first. On a reservation, follow `reserved-capacity.md` Step 4 instead.

## Common Issues

- **A `TracingConfig` error at Cell 4**: handle it as the
  matching item in the Common Issues of `deploy-oss-sagemaker.md` says, with this template's cells:
  to deploy without trace capture, set `TRACE_CAPTURE_ENABLED = False` and re-run Cells 2 and 4,
  which reuse Cell 3's Model; when Cell 3 must re-run too (in a script, or after a kernel restart),
  first delete that Model with `aws sagemaker delete-model --model-name <model-name>` once the user
  confirms (permanent; Cell 3 rebuilds it).
- **Cell 5 warns "Trace capture is not on"**: handle it as that item in the Common Issues of
  `deploy-oss-sagemaker.md` says, deleting with this reference's Cleanup.
- **Cell 4 printed `Fallback Models:` other than `{}`, then raised**: handle it as the `Merged Model:` or
  `Fallback Models:` item in the Common Issues of `deploy-oss-sagemaker.md` says, checking with this
  reference's check-later command (Step 7) and deleting with this reference's Cleanup.
- **`ValueError` from `validate_async_inference`**: the `async_inference` block has a wrong `s3_uri` or
  `invocation_timeout_seconds`, and the message names the field. A bucket alone is a wrong `s3_uri`. Set the
  block as `async-inference.md` gives it, with the values the user confirmed in Step 4.
- **`ValueError` that names `RUN_LOG_ITERATION`, `WAIT_FOR_ASYNC_RESULT`, `WAIT_SECONDS`, or `POLL_SECONDS`**:
  the value is wrong, and nothing was created. Set it as § Placeholders gives it.
- **Cell 4 raises an S3 error before the deployment** (`AccessDenied`, `NoSuchBucket`), with an
  `async_inference` block: Cell 4 did not write the first request, and no endpoint exists. Report the error.
  Give the user the fix for the bucket, or for the caller's permissions, to run themselves (`async-inference.md`).
  Then re-run Cells 2 and 4, which reuse Cell 3's Model, as the `TracingConfig` item above says.
- **Cell 5 warns "is not an asynchronous endpoint"**: the endpoint exists and bills as a real-time endpoint.
  Cell 6 sends it a real-time request, and the run-log entry records `async_inference` as `None`. Never
  report it as asynchronous. Tell the user that a request longer than the real-time limit fails on it. Ask the user to
  choose: keep the endpoint, or delete it with Cleanup (permanent) and deploy again. The new endpoint bills
  per instance-hour. ⏸ Wait for the user's choice.
- **Cell 8 raises `RuntimeError` "Asynchronous inference ... failed"**: the model wrote a failure object. The
  message names the object and holds no text of it. The endpoint exists and bills, and Cell 7 recorded it.
  Step 3 of `async-inference.md` says how to report the failure and when to read its text.
  Correct the request, not the endpoint. Steps 2 and 3 of `async-inference.md` send the next request.
- **Cell 8 raises `TimeoutError` "No result or failure"**: neither object was there in time. The endpoint
  exists and bills, and Cell 7 recorded it. The request can still be in the queue. Read its result later, or
  find the request in the endpoint's log group, as Step 3 of `async-inference.md` says. After a wait
  longer than the invocation timeout, read the metrics of that reference (the last row of its § _Queue and
  Health of an Asynchronous Endpoint_).
- **`ModelError` with `Your invocation timed out while waiting for a response from container`**, at Cell 6 or
  on a later request: the request is longer than the real-time limit. Follow `async-inference.md`.
- **`ValidationError` with `does not support this inference type`**: the request went through the API of the
  other mode. Step 1 of `async-inference.md` reads the mode of the endpoint.
- **`ValueError` from `validate_deployment_config`**: the config dict from model-selection is
  missing a field or has a wrong type (e.g. `accept_eula` as a string, an empty
  `inference_config_name`, a non-positive `instance_count`). The message names the offending field.
  Report it to the user, and fix it in model-selection's output (for `fallback_instance_types`, in the
  list the user confirmed in this reference's Step 4) rather than editing the value by hand in the notebook.
- **`ValueError` from `validate_hub_access`**: `model_access` is not `open` or `gated`, a `gated`
  model has `accept_eula=False`, or `example_payload` has an empty `content_type` or `body`. A
  `custom_attributes` of `example_payload` that is not a non-empty string is one more cause. Go back to the
  Step 4 license gate or to model-selection Step 5A. Do not edit `model_access` by hand.
- **`ValueError` from `validate_hub_access`, "The Hub document has no example request"**: the model
  document has no `DefaultPayloads`, so Cell 2 stops before Cell 4 deploys an endpoint. Read the
  request format from the model's `HubContentMarkdown`
  (`aws sagemaker describe-hub-content --hub-name <hub> --hub-content-type <hub_content_type> --hub-content-name <hub_content_name> --query HubContentMarkdown`,
  with the `hub_content_type` and `hub_content_name` from the model-selection Step 5A output: a
  private hub stores a curated public model as `ModelReference`, and `Model` returns `ResourceNotFound`)
  and set `CONFIG["example_payload"]`.
- **`accept_eula must be set to True to deploy this model`** from the SDK: the Hub document has a
  `HostingEulaUri`, so the model is gated, and the hand-off `model_access` must be `gated`. Go back
  to model-selection Step 4a and read the document again, then obtain acceptance at the gate.
- **`Cannot get details for <model> in Hub <arn>`** from the SDK: `hub_content_name` does not exist
  in `hub_name` as a `Model` or `ModelReference`, or the caller lacks `sagemaker:DescribeHubContent`
  on that hub. Compare the hand-off with the model-selection Step 5A output.
- **"No module named 'sagemaker.jumpstart'"** or **`JumpStartModel` not found**: v2 imports on the
  v3 SDK — deploy via `ModelBuilder.from_jumpstart_config(...)`, not `JumpStartModel`.
- **`inference_config_name` rejected in `from_jumpstart_config`**: the name isn't one of the
  model's configs. It should have come from model-selection's `get_config_names`. Report the error,
  and ask the user whether to go back to model-selection for a valid config or to use the SDK's
  top-ranked default (`None`), which may pick a different configuration than the one they confirmed.
- **Cell 3 raises "No inference ECR configuration found"**: the model has no image for
  `instance_type`, and nothing was created. Ask the user whether to go back to model-selection to
  re-resolve the pair.
- **Cell 4 raises because the endpoint fails its health check on `DEPLOY_INSTANCE_TYPE`**: offer a
  published type, which first deletes the failed endpoint with Cleanup (permanent); once the user
  confirms, do that, set `DEPLOY_INSTANCE_TYPE = None`, and confirm Step 4 again.
- **Capacity error on a scarce GPU instance** (with fallbacks, every type failed): follow
  `capacity-error.md`, which offers every way forward in one reply. On a reservation, follow
  `reserved-capacity.md` Step 4 instead: a reservation deploy never switches instance types.
- **Cell 4 or the check-later command reports `ResourceLimitExceeded`**: a quota does not cover the
  endpoint. Follow the rule for that error in Step 1 of `endpoint-quota.md`.

## Post-Deployment Summary

After the notebook runs successfully, tell the user:

- **Endpoint**: `[ENDPOINT_NAME]` is now InService, running `[MODEL_ID]` on the instance types Cell 5 printed.
- **How to invoke**: use the SageMaker runtime `InvokeEndpoint`. When Cell 5 printed
  `Endpoint mode: asynchronous`, give Steps 2 and 3 of `async-inference.md` instead. Report the first
  request as item 8 of its deployment section says.
- **Capture**: trace capture on or off as Cell 5 read it, and the sampling percentage.
- **Billing**: this endpoint is billed by the hour while running, even when idle. Delete it when
  you're done testing.
- **Cleanup**: read the configuration name first
  (`aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --query EndpointConfigName`),
  then `aws sagemaker delete-endpoint --endpoint-name <endpoint-name>`, then
  `aws sagemaker delete-endpoint-config --endpoint-config-name <endpoint-config-name>`, then
  `aws sagemaker delete-model --model-name <model-name>`, then delete the fallback Models as
  the single-model Cleanup of `new` in `deploy-oss-sagemaker.md` says. Offer to delete captured traces
  as step 6 of the `new` Cleanup in `deploy-oss-sagemaker.md` describes. When autoscaling is on, read `autoscaling.md` § Common Issues (Deleting the endpoint) first.
  For an asynchronous endpoint, `async-inference.md` gives the offer for the request, result, and failure objects in S3.
- **Autoscaling**: when Cells 9–13 ran, the bounds and policy they printed. Otherwise offer it as a next step (`autoscaling.md`): it needs a maximum instance count and a target, and with no benchmark yet, a benchmark first (Step 0A of the main workflow) measures the target. Turn nothing on until the user says yes.
- **Monitoring**: as Step 6b of the main workflow says; the deployment's run-log entry is the one
  whose `id` Cell 7 printed.
