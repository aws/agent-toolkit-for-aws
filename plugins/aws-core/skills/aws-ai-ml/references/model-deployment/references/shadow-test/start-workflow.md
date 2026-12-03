# Start a Shadow Test

Adds a shadow model to an existing endpoint as its shadow variant, and scores each variant with its own model-monitoring configuration. The shadow gets a copy of production requests; customers get only production's responses. The test runs until the user stops it. The same steps replace the shadow model of a running test (Replace Mode, below).

## Scope

- **Production endpoint:** a single-model real-time endpoint, `InService`, with one production variant, one container and no shadow variant (`ModelBuilder.deploy(shadow=True)` mirrors one production model); Step 2 finds and checks it. In Replace Mode it has the running test's shadow variant.
- **Shadow model:** an OSS model LoRA fine-tuned with SageMaker Serverless Model Customization (training job or model package; Step 1 of `../../overview.md`), whose training wrote merged weights, or a JumpStart base model (by its JumpStart model ID): a different model from production's, or production's own model on another published instance type. `../../code_templates/shadow-start.py` builds it, a JumpStart base model in its JumpStart mode (Step 8).
- **Shadow traffic rate:** the share of production's requests copied to the shadow, 1% to 100%; 100% by default, so both variants are scored on the same requests.
- **Monitoring:** always part of the start: one configuration per variant, with the same criteria, schedule and sampling (Step 6). The user approves the shadow and its monitoring in one plan (Step 7).

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- A fine-tuned Nova model, or a model package whose `ManagedStorageType` is `Restricted`, as the shadow model: the SDK refuses both as a shadow variant
- A shadow model of another kind: an existing SageMaker Model, or the user's own container image and artifacts
- A Bedrock model, as production or as the shadow model: Bedrock models are not hosted on SageMaker and do not use the SageMaker inference API
- A production endpoint whose Model runs in a VPC or with network isolation
- A production endpoint with data capture configured, on or off: the shadow configuration cannot keep it beside the trace capture this workflow turns on for both variants
- A production variant with SSM access on (`EnableSSMAccess`): the SDK cannot send it back in the shadow configuration
- A production endpoint whose endpoint configuration or production Model was deleted
- A fine-tuned shadow model whose training wrote no merged weights
- A shadow test without trace capture, or without a monitoring configuration for each variant
- A test of production's own model on production's instance type (another instance count or `Environment` only)
- A shadow model on an instance type it does not publish: for a fine-tune, a type its recipe does not publish (the deployment reference's `INSTANCE_OVERRIDE`); for a JumpStart base model, a type outside its `SupportedInferenceInstanceTypes`
- Autoscaling the shadow variant (registering it with Application Auto Scaling; a stop or a promotion then needs it deregistered)
- A shadow variant on reserved capacity (a training plan or an ML reservation): the template puts the shadow on on-demand capacity
- A shadow test that ends at a set time (an inference experiment on a schedule, from one hour to 30 days)

## Suggest, Then Ask

For each choice the request leaves open (the production endpoint, the shadow model, the instance type, the shadow traffic rate, the monitoring values), propose one value with its reason, and let the user confirm it or choose another. Never act on a value the user has not confirmed. A step that stops for a choice, such as the shadow model in Step 3, needs the user's reply at that step: showing the proposal in the plan (Step 7) does not replace that reply. The plan asks for one go-ahead, and its adjustable values are the user's choices.

## Workflow

### Step 1: Identify the Request

Take from the request what it names:

- An endpoint: it is production. Step 2 checks it, and Step 3 suggests the shadow model.
- A fine-tuned model, by its training job or model package ARN: the shadow model.
- A JumpStart base model, by its JumpStart model ID or its hub-content ARN, `arn:<partition>:sagemaker:<region>:aws:hub-content/SageMakerPublicHub/Model/<model-id>/<version>`, whose segment after `Model/` is the JumpStart model ID: the shadow model. The ARN carries the region; for a model ID, take the region from the project or the session (below).

When the request names a model and no endpoint, and does not say whether to host the model or to shadow test it on an existing endpoint, ask the user which, as the first question of the reply and before any other value or check ⏸.

- **Host it:** first check whether the model already runs on an endpoint. Run `python ../../scripts/find_model_endpoint.py --region <region> --model-source <model-package-arn | jumpstart-model-id>` in the `sdk-getting-started` environment. It finds only the endpoints that the SageMaker Python SDK deployed, and prints one line:
  - `endpoint: <name>` or `creating: <name>`: before anything else, tell the user that the model already runs on that endpoint, or that SageMaker is creating that endpoint for it, and ask whether to host the model again ⏸.
  - `none: first tagged endpoint <name> is <status>`: the first endpoint with the model's tag does not serve the model (it is `Failed` or `OutOfService`, for example). Tell the user that endpoint's name and status before you propose a new deployment. The check looks only at the first endpoint with the model's tag.
  - `none`: no endpoint has the model's tag, so the SDK found no endpoint that it deployed for the model.
  - `not checked: <error code>`: tell the user that the check did not run, and why.
  - An error and a non-zero exit: the SDK is missing or below the `sdk-getting-started` baseline. Do the "No module named 'sagemaker.core'" item of Common Issues in `../deploy-oss-sagemaker.md`.

  Then hand the model over to the deployment workflow, below.
- **Shadow test it:** the model is the shadow model. The start builds it and adds it to the production endpoint as its shadow variant, so it needs no endpoint of its own. Step 2 suggests production.

A request to update or change a running test goes to Update the Test in `manage-workflow.md`. Otherwise, take the endpoint, and the shadow model if named, from the conversation.

Identify a named fine-tuned model as Step 1 of `../../overview.md` does (training job or model package, and model ID), and a JumpStart base model by its JumpStart model ID. Keep the eval criteria ARN if the request or the conversation names one. Confirm the shadow model in Step 7. If Out of Scope lists it, say this workflow has no validated path for it, make no change to the endpoint, and offer best-effort guidance.

Take the region as Step 4 of `../deploy-oss-sagemaker.md` describes: the region of a named model package or hub-content ARN is in the ARN; else take the active project's `ProjectArn`, else the session region that `sdk-getting-started` verified. Production and the shadow model must be in that region. Take the IAM role as Step 3 of `../deploy-oss-sagemaker.md` describes, once the shadow model is known; for a JumpStart base model, as for a model package.

**Hand-off to the deployment workflow** (a model to host, and in Step 2 an endpoint that is gone or no endpoint for the test): deploy with Steps 1 to 6b of `../../overview.md`. For a fine-tuned OSS model, propose a single-model real-time endpoint in its Step 3, not the Multi-Adapter Endpoint it recommends by default, and say why: a Multi-Adapter Endpoint uses inference components, so no shadow test can run on it later. A JumpStart base model deploys to a single-model real-time endpoint. When a shadow test is to follow, start it only once the new endpoint is `InService`.

### Step 2: Find and Check the Production Endpoint

**With no endpoint named** (for example, a request that names only the model, which the user chose to shadow test), suggest one. List the endpoints with one call, `aws sagemaker list-endpoints --status-equals InService --sort-by CreationTime --sort-order Descending --max-results 100`, and describe none of them. Show each endpoint's name, status and creation time. Suggest the one whose name best fits the shadow model (best effort), and ask the user to confirm it or choose another ⏸. If the list is empty, a shadow test has no production to copy: say so, and offer to host the model instead (Step 1) ⏸.

**Check the endpoint** that the request named or the user chose. Run the eligibility script in the `sdk-getting-started` environment, as `python ../../scripts/list_shadow_eligibility.py --region <region> --endpoint-name <endpoint-name>`. It prints the endpoint as `eligible`, `shadow test running: <variant>`, `not eligible: <reason>` (a SageMaker limit), `no validated workflow: <reason>` (a limit of this workflow) or `not checked: <error code>`, from the SDK's check and the refusals Cell 3 repeats:

- `eligible`: production is the model on this endpoint. Read it as below.
- `shadow test running: <variant>`: expected in Replace Mode. Otherwise, do Update the Test in `manage-workflow.md`: a new shadow model replaces the running one in Replace Mode.
- `not eligible: not InService (<status>)`: tell the user the endpoint's status, make no change, and stop. The endpoint can be checked again when it is `InService`.
- `not eligible: has inference components` (a Multi-Adapter Endpoint, for example): tell the user that SageMaker does not take a shadow variant on an endpoint with inference components. Make no change, and stop.
- Another `not eligible` reason (more than one production variant, or a serverless endpoint, for example): SageMaker takes no shadow variant on that endpoint. Tell the user the reason, make no change, and stop.
- `no validated workflow: <reason>` (data capture configured on or off, SSM access on, or a Model in a VPC or with network isolation): tell the user the reason, make no change, give best-effort guidance, and stop.

For an endpoint that the user chose from the list, an outcome that stops does not end the start: tell the user why the endpoint cannot take the test, and ask them to choose another ⏸.

If `list-endpoints` or the script fails, or the script prints `not checked: <code>`, do the matching item of the common issues in Step 9.

SageMaker also refuses AWS Marketplace containers at the update, which no check shows. If SageMaker's answer differs from a check ([shadow variants](https://docs.aws.amazon.com/sagemaker/latest/dg/shadow-tests.html)), report its answer.

Then read what the next steps use: `aws sagemaker describe-endpoint --endpoint-name <endpoint-name>` (`EndpointConfigName`, the production variant's `CurrentInstanceCount`, and `LastDeploymentConfig`), `aws sagemaker describe-endpoint-config --endpoint-config-name <endpoint-config-name>` (the production variant's `VariantName`, `InstanceType`, `ModelName` and `CapacityReservationConfig`, and `TracingConfig` with `EnableTracing` and `InitialSamplingPercentage`), and `aws sagemaker describe-model --model-name <model-name>` (the container's `Image` and artifacts: `ModelDataUrl`, or `ModelDataSource.S3DataSource.S3Uri`).

**Production's base model**, for Step 3: read the production Model's tags with `aws sagemaker list-tags --resource-arn <model-arn>`. Its `sagemaker.amazonaws.com/model-source` tag names a model package, whose `BaseModel.HubContentName` is the base model. Without that tag, its `sagemaker-sdk:jumpstart-model-id` tag names a JumpStart model ID, which production runs itself. With neither tag, a `/<hub-content-name>/` segment in its artifacts' S3 URI names it (the JumpStart cache layout), and production runs that base model itself. Else it is unknown.

**Monitoring.** Read the endpoint's monitoring configurations as Steps 2 and 3 of `../model-monitoring/status-workflow.md` do. Keep each one's name, status, criteria ARN, schedule, sampling, role, and the variant its `MonitoringSource` names: Step 6 plans the monitoring from them. A configuration that names no variant scores every trace of the endpoint: after the update, its results mix the two models. Check each configuration's alarms as `../model-monitoring/quality-alarm-details.md` § Check alarms before changing monitoring does, and keep each alarm's name.

### Step 3: Choose the Shadow Model

If Step 1 found the shadow model, skip to the checks at the end of this step: **Different models**, and **Request format** for a JumpStart base model.

List the fine-tuned models from SageMaker Serverless Model Customization, newest first, keeping only OSS models: classify each candidate's model ID as Step 1 of `../../overview.md` does (a fine-tuned Nova model is Out of Scope).

- The project's fine-tunes: `run_log.py list --project-dir <project-dir> --kind job --status completed`, keeping the entries with a `model_package`, and its deployed fine-tunes: the same command with `--kind artifact --status deployed`, keeping the entries with a `model_package_arn` (`../../../directory-management/overview.md`)
- Model packages: `aws sagemaker list-model-package-groups --sort-by CreationTime --sort-order Descending --max-results 20`, then `aws sagemaker list-model-packages --model-package-group-name <group-name>` for a group of a fine-tune
- Training jobs: `aws sagemaker list-training-jobs --status-equals Completed --sort-by CreationTime --sort-order Descending --max-results 20`, keeping only jobs for which `aws sagemaker describe-training-job --training-job-name <training-job-name> --query OutputModelPackageArn` returns an ARN (Serverless Model Customization registers a model package; Cell 4 refuses a job without one)

Then the JumpStart base models: production's base model (Step 2), when it is known and production does not run it itself. If the user wants another JumpStart base model, take the one they name, or shortlist candidates as Step 3B of `../../../model-selection/overview.md` does. Identify each by its JumpStart model ID (its `HubContentName` in `SageMakerPublicHub`).

Propose the newest fine-tune of production's base model (Step 2), the project's own first; with none, propose production's base model from JumpStart; with neither, propose none. Show the proposal with its reason, and the other candidates, the project's first; label the others as from the account, outside the project, and tell the JumpStart base models from the fine-tunes. With the proposal, show the eligibility verdict and what production runs (its Model, instance type and count); report Step 2's other reads (trace capture, data capture, the deployment configuration, the image and artifacts) only when one blocks the test, changes its cost, or the user asks. The shadow model is the user's decision, and Steps 4 to 7 depend on it: stop for the user to confirm the proposed shadow model or choose another (with no proposal, to choose one) ⏸. Propose the values that depend on it after this stop: the shadow's size and traffic rate in Step 4, and the monitoring values in Step 6.

Identify the choice as Step 1 does. If the user has none of these, or wants another kind of model, say this workflow has no validated path for other models, make no change to the endpoint, and offer best-effort guidance.

**Different models.** Compare the shadow model's artifacts with the artifacts production serves now (`describe-model` in Step 2); instance type, count or `Environment` do not make a different model. If they are equal, the shadow model is production's own model, and the test compares instance types (Step 4). Cell 4 repeats this check in code, with the images the two variants serve. The shadow model's artifacts are what the shadow serves: a LoRA fine-tune's merged weights under `checkpoints/hf_merged/` (the adapter is under `checkpoints/hf/`). Read a model package with `aws sagemaker describe-model-package --model-package-name <model-package-arn> --query "InferenceSpecification.Containers[0]"`. For a training job, first get its model package ARN with `aws sagemaker describe-training-job --training-job-name <training-job-name> --query OutputModelPackageArn`; with no ARN, it is not a Serverless Model Customization fine-tune: say this workflow has no validated path for it, make no change to the endpoint, and offer best-effort guidance. A JumpStart base model is production's own model when production runs that base model itself (Step 2).

**Request format** (a JumpStart base model). The shadow gets production's request bodies unchanged. Read the model's Hub document with `aws sagemaker describe-hub-content --hub-name SageMakerPublicHub --hub-content-type Model --hub-content-name <model-id>`: its `HubContentVersion` is the latest version, which Cell 4 builds, and its `HubContentDocument` (a JSON string) has the fields that this check and Step 4 read. Compare the image repository of production's container (its `Image`, Step 2) with the repository of the model's `HostingEcrUri`. If both are the same serving container family (for example, both `djl-inference` for LMI and vLLM, or both `huggingface-pytorch-tgi-inference` for Hugging Face TGI), go on. If the families differ, tell the user that the shadow may fail every copied request, and ask the user to go on or choose another model ⏸.

### Step 4: Size the Shadow

The agent proposes production's instance type and `CurrentInstanceCount`; for a JumpStart base model, its default type (below). For production's own model (Step 3), the type is what the test compares: show its other published configurations as Step 2 of `../deploy-oss-sagemaker.md` does (for a JumpStart base model, its other supported types), recommend one with its reason, and ask the user to choose ⏸. If production's type is the only one published, a test of this model has no validated path here: tell the user, make no change to the endpoint, give best-effort guidance, and offer another shadow model. This workflow gives the shadow a fixed count: production's autoscaling policy does not apply to it.

For a fine-tune, check that the type is a published hosting configuration of the shadow model with `../../scripts/list_hosting_configs.py`, as Step 2 of `../deploy-oss-sagemaker.md` describes. If it is not, a shadow on that type has no validated path here: say so, show the shadow model's published configurations as that step does, recommend the Default, and confirm. For a JumpStart base model, take the types from its `HubContentDocument` (Step 3): propose its `DefaultInferenceInstanceType`, and offer only the types in its `SupportedInferenceInstanceTypes`. When you offer a type other than production's, say that promoting the shadow model in place on it has no validated path here (`promote-workflow.md`).

The agent proposes a shadow traffic rate of 100%: the shadow gets every request production gets, so both configurations judge the same requests. A lower rate copies fewer requests: the shadow's instances cost the same, its traces and judge calls cost less, and the two models are scored on similar traffic, not on the same requests.

The agent determines the shadow variant's name: `shadow-` and the shadow model's model package group name and version, its training job name, or its JumpStart model ID. It must differ from production's variant name and have at most 63 letters, digits and hyphens, with a letter or digit at each end; to shorten it, shorten the group name, job name or model ID, and keep the version.

### Step 5: Display License Agreement

Follow Step 4 of `../../overview.md` for the shadow model's model ID: a fine-tune's model ID (Step 1), or the JumpStart model ID in `SageMakerPublicHub`. For a JumpStart base model whose Hub document has `HostingEulaUri`, that step shows the license link, and only the user's explicit acceptance sets `[ACCEPT_EULA]` to `True` (Step 8). Without that acceptance, the test does not start.

### Step 6: Trace Capture and Monitoring

**Trace capture.** The new endpoint configuration turns on trace capture for both variants: 100% sampling, requests and responses. Each variant writes traces with its Model's execution role. Run the Checks of `../../../endpoint_tracing_prerequisites.md` in the region from Step 1 for the shadow model's role (Step 1) and for production's role (find it as that file's `<execution-role-arn>` says for an existing endpoint), once if they are the same. Report each item for each role as Step 4b of `../../overview.md` says. The payloads are customer prompts and responses: give the advice that step gives for them.

**Monitoring.** A shadow test is pointless if nothing scores the two models, so the plan always includes one configuration per variant, as `../model-monitoring/create-workflow.md` Step 1 does for an endpoint with a shadow variant. The shadow variant exists only after the update: take its name from Step 4. Each configuration gets:

- **Criteria:** the same fully versioned monitoring criteria ARN for both: the shadow model's eval criteria (Step 1); else the criteria of the endpoint's configurations (Step 2), and if they use different versions, the one the user chooses (below); else the one Step 6 proposes (below). Apply the eligibility test of `../model-monitoring/create-workflow.md` Step 1 to the ARN; one it finds not eligible counts as not carried, and the plan says why
- **Schedule:** the `cron()` expression of the configuration scoped to production's variant, if one exists; else `cron(0 * * * ? *)`
- **Sampling:** 100%, with no `MaxRecords`: at a 100% shadow traffic rate both variants serve every request, so both configurations judge the same requests
- **Monitoring role:** the role of the endpoint's configurations, else the one Step 6 proposes (below)
- **Name:** `<endpoint-name>-<variant-name>-quality`, shortened as `../model-monitoring/create-workflow.md` § Requirements says

Take the ProjectId and ProjectArn as `../model-monitoring/create-workflow.md` Step 1 does. Then check the endpoint's configurations for these criteria (any version) that are not `Deleting`:

- **One scoped to production's variant:** keep it, and plan no new one for that variant. If its schedule, sampling or criteria version differs from the plan, the plan updates it with `../model-monitoring/change-workflow.md`. If it is not `Active`, act on its status as `../model-monitoring/create-workflow.md` Step 1 says.
- **One that names no variant:** an update cannot add a variant, so the plan creates one scoped to production's variant. If the unscoped one is `Active`, the plan also pauses it while the test runs (`../model-monitoring/change-workflow.md`); the user can keep it running.

**Values with no source.** Propose each as a value that the plan (Step 7) shows for the user to change:

- **Criteria**, only when neither the shadow model nor the endpoint's configurations carry one: discover the candidates as `../model-monitoring/create-workflow.md` Step 1 does under "The criteria, when nothing carries an eligible one", propose one that judges the response alone (below), and name the others. If there is no candidate, offer to author one with `../../../eval-criteria/overview.md` first: the start waits for it.
- **Monitoring role**, only when the endpoint has no monitoring configuration: propose the execution role of production's Model (`describe-model` in Step 2), labelled as such: it is only a candidate (`../model-monitoring/create-workflow.md` Step 1).

**Criteria that needs a reference answer.** Apply the reference-answer check of `../../code_templates/monitoring-create.py` (`GROUND_TRUTH_HINTS` in `check_criteria`) to the criteria's scorers and per-sample conditions, from the read that the eligibility test makes. When it would warn, handle the warning as the reference-answer row of `../model-monitoring/create-workflow.md` Step 4 says, at the plan (Step 7): show the warning with the criteria, and name the candidates that judge the response alone, or authoring one with `../../../eval-criteria/overview.md`, as the other choices.

Ask for a value that has no candidate, and for the criteria version when the endpoint's configurations use different ones ⏸.

### Step 7: Confirm the Shadow Test

Show one plan, the shadow and its monitoring together, and ask for one approval. Sort it into three parts:

**The user's choices**, each with its proposed value, which the user can change before the approval:

- The shadow model, and the production endpoint `<endpoint-name>` when Step 2 proposed it
- The shadow's instance type and instance count (Step 4)
- The shadow traffic rate, 1% to 100% (Step 4)
- The monitoring criteria (by name and version), schedule and sampling, in the user's words (`../model-monitoring/schedule-and-sampling.md`), and the monitoring role (Step 6)
- What the checks of `../../../eval-criteria/references/monitoring-criteria-schema.md` § Checks Before the Summary find for the criteria, with their recommendation
- Each existing monitoring configuration the plan updates or pauses (Step 6), as current → new, with keeping it as it is as the other option

**The headline**: the shadow model runs as `<shadow-variant-name>` beside production `<variant>` on `<endpoint-name>`, customers get only production's responses, the shadow costs `<cost per day>` until the test stops, and the one approval also creates the monitoring configurations and, when the plan has any, makes the changes to the endpoint's existing ones.

**The detail**, after the headline:

- Shadow model: training job `<training-job-name>` or model package `<model-package-arn>`, or JumpStart base model `<model-id>` at version `<version>`, the latest (Step 3; say so when the hub-content ARN of Step 1 names another version), with its license (Step 5); eval criteria `<eval-criteria-arn>` or none; how its artifacts differ from production's, or, for production's own model, that the test compares instance types; for a JumpStart base model of another serving container family than production's (Step 3), that the shadow may fail every copied request
- Shadow variant: a fixed count; production's autoscaling does not cover it. On a type other than production's, or when production's variant has a `CapacityReservationConfig` (reserved capacity, which the shadow does not use), promoting the shadow model in place has no validated path here
- Shadow traffic rate: production weight 100, shadow weight the percent; SageMaker copies shadow ÷ production of the requests, and production's weight changes no live traffic. Below 100%, the two models are scored on similar traffic, not on the same requests
- Trace capture for both variants: on, 100% sampling, requests and responses (Step 6). Name each production setting this changes from its `TracingConfig`: capture turned on, which records customer prompts and responses, or sampling raised to 100%. Tracing every request can lower throughput
- Update: SageMaker moves the endpoint to a new endpoint configuration in place, with no downtime; production keeps its current instance count. During the update, the old production instances, the new ones and the shadow's run together, each billed per instance-hour: at the peak, 2 × production's count on production's type, plus the shadow's count on its type (3 instances for one production instance and one shadow instance of the same type). Capacity and quota must cover that. When `LastDeploymentConfig` (Step 2) is null, they run together for a short time, and the update takes 5 to 15 minutes. When it is set, SageMaker applies its rollout (traffic shifting, waits, auto-rollback alarms), so old and new production instances can run and bill together for up to its `MaximumExecutionTimeoutInSeconds`
- Monitoring: each configuration to create, with its name, variant, criteria ARN, role, and the tags and project link that `../model-monitoring/create-workflow.md` Step 2 states; they are created after the update, when the shadow variant exists. Each configuration the plan updates or pauses, with the change as `../model-monitoring/change-workflow.md` Step 2 shows it, its alarm check included: name each alarm Step 2 found on it, or say they were not fully checked; for a schedule or criteria change, offer the Step 7G replace that step offers; for a pause, say what § When scoring stops says; a change to an alarm is a separate offer. An unscoped configuration that the user keeps running: from the update on, its results mix the two models, and a `pass-rate` alarm on it (name each one) evaluates the mixed rate and can go to `ALARM` and send a notification that cannot be recalled
- Cost: the shadow's instances, per instance-hour, with or without requests, from when the update starts until the test stops (read the hourly price as Step 4c of `../../overview.md` does, in `../fallback-instance-types.md`); the extra production instances while the update runs; each scheduled monitoring run judges every sampled trace with the criteria's evaluator, so with no `MaxRecords` the cost grows with traffic and has no cap per run, and the configurations' costs add up; trace ingestion and storage in CloudWatch Logs, for both variants
- Duration: until the user stops the test; no schedule stops it
- Undo: stopping the test (`manage-workflow.md`) returns the endpoint to its original configuration and production's monitoring to its state before the test; deleting or pausing a configuration stops its runs, and scores already written stay; captured traces stay in CloudWatch Logs and bill until deleted
- IAM role and region

The approval of this plan is also the approval that Step 2 of `../model-monitoring/create-workflow.md` and of `../model-monitoring/change-workflow.md` asks for, for each configuration in the plan: the plan shows what those summaries show. Do not ask again. If the user changes a choice, show the plan again with the change.

⏸ Wait for user approval.

### Step 8: Generate Code

Read `../code_output_guide.md` for the output format. Use the project directory, or set one up with the **directory-management** reference.

Start the notebook with a markdown cell that contains only `# Start a Shadow Test on a SageMaker Endpoint`. Make each cell from `../../code_templates/shadow-start.py`, split at its `# Cell N:` comments:

- **Cell 1**: Setup (installs nothing; the SDK comes from `sdk-getting-started`)
- **Cell 2**: Configuration
- **Cell 3**: Check the Production Endpoint (read-only; the SDK's eligibility check and the checks of Step 2)
- **Cell 4**: Build the Shadow Model (creates a Model; refuses a training job without a model package, or a shadow model with production's image and artifacts on production's instance type). In JumpStart mode, it builds the Model from `JUMPSTART_MODEL_ID` at `JUMPSTART_MODEL_VERSION`, with `ACCEPT_EULA`, and only the second refusal applies.
- **Cell 5**: Add the Shadow Variant (`ModelBuilder.deploy(shadow=True)`: a `-merged` Model for a LoRA fine-tune, the shadow endpoint configuration, and the update, waiting until `InService`). In JumpStart mode it creates no `-merged` Model.
- **Cell 6**: Record the Shadow Test (run-log entry, status `running`, with the shadow model's source as `model_package_arn` and `training_job_name`, or as `jumpstart_model_id` and `jumpstart_model_version`; in Replace Mode also a `replaced` entry for the test it replaces)
- **Cell 7**: Set the Shadow Traffic Rate (production weight 100, shadow weight the percent)
- **Cell 8**: Verify the Shadow Test (warns without raising; records what it read in a second run-log entry)

Placeholders, Cell 2:

- `[REGION]` → the region from Step 1 (e.g., `us-west-2`)
- `[TRAINING_JOB_NAME]`, `[MODEL_PACKAGE_ARN]` and `[JUMPSTART_MODEL_ID]` → set exactly one, and the others to `None` (unquoted); Cell 2 checks it. A fine-tune sets the training job name or the model package ARN, as in `../deploy-oss-sagemaker.md`. A JumpStart base model sets its JumpStart model ID (Step 1; e.g., `huggingface-reasoning-qwen3-06b`), which turns on JumpStart mode
- `[JUMPSTART_MODEL_VERSION]` → for a JumpStart base model, the `HubContentVersion` that Step 3 read, which the plan names (e.g., `2.0.0`); else `None` (unquoted). Cell 2 checks it
- `[EVAL_CRITERIA_ARN]` → as in `../deploy-oss-sagemaker.md`, or `None` (unquoted) if not known
- `[ROLE_ARN]` → the IAM execution role from Step 1 (e.g., `arn:aws:iam::111122223333:role/SageMakerExecutionRole`)
- `[ENDPOINT_NAME]` → the production endpoint (e.g., `support-assistant`)
- `[SHADOW_INSTANCE_TYPE]`, `[SHADOW_INSTANCE_COUNT]`, `[SHADOW_VARIANT_NAME]` → from Step 4 (e.g., `ml.g6.12xlarge`, the integer `1`, `shadow-support-lora-3`)
- `[SHADOW_PERCENT]` → the approved shadow traffic rate, an unquoted whole number from 1 to 100 (e.g., `100`)
- `[ACCEPT_EULA]` → `True` only after the user explicitly accepts the license in Step 5; else `False`, and a gated model cannot build
- `[REPLACE_SHADOW]` → unquoted `False`; `True` only in Replace Mode
- `[ORIGINAL_CONFIG_NAME]`, `[CURRENT_SHADOW_VARIANT_NAME]`, `[REPLACES_ENTRY_ID]` → unquoted `None`; in Replace Mode, the running test's values (Replace Mode, below)
- `[PROJECT_DIR]`, `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` → as `../../../directory-management/overview.md` § _Run Log_ describes them
- `PROJECT_ID` (a setting) → the active `ProjectId`, as the Project tag propagation in Step 5 of `../../overview.md` says, or `None` with no active project; the tag goes on what Cell 5 creates, and the endpoint keeps its project association

Cell 5 tags the shadow endpoint configuration, and a `-merged` Model, with `created-by: sagemaker-agent-skill` and `created-by-workflow: shadow-test`, which mark what this workflow created, and with `shadow-test-original-endpoint-config`, the configuration before the test, which `manage-workflow.md` reads when it has no run-log entry. Cell 4 passes `build()` no tags, so its Model carries only the tags the SDK sets itself. The tag that names the model is `sagemaker.amazonaws.com/model-source` for a fine-tune, and `sagemaker-sdk:jumpstart-model-id` for a JumpStart model.

The monitoring code comes from `../model-monitoring/create-workflow.md` and `../model-monitoring/change-workflow.md`, after the update (Step 9).

### Step 9: Run It

Cell 5 waits on AWS for 5 to 15 minutes when `LastDeploymentConfig` is null, and longer when it is set (Step 7). Submit it and end the turn, as Running a Deployment in `../code_output_guide.md` says for a submit; this step does not offer that section's choice to run it now. In the reply that submits it:

- Tell the user the endpoint and the shadow variant, and name what was submitted (`../code_output_guide.md`): the shadow model, its instance type and count, the shadow traffic rate, the monitoring configurations the plan creates, updates or pauses, and in Replace Mode what it deletes.
- Say that the endpoint shows `Updating` until the update finishes (the time above), and that the shadow variant appears on it only after that.
- Tell the user that the test is finished when the user comes back to this conversation once the endpoint is `InService`: the cells that did not run (the shadow traffic rate, the check and the run log), the monitoring of the plan, and in Replace Mode the clean-up. Until then nothing scores the shadow, and a configuration the plan pauses keeps mixing the two models, its alarms included.

To check later: `aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --query "[EndpointStatus, EndpointConfigName, ShadowProductionVariants[0].VariantName, FailureReason]"`. In notebook mode, once `describe-endpoint` shows `InService` on the new configuration, run Cells 6 to 8, or have the user run them. A submitted script runs Cells 6 to 8 itself: once it has exited, read its output, and run only the cells that did not run. Either way, skip Cell 6 if the run log has a `running` start entry for this shadow configuration (step 1 of Find the Test in `manage-workflow.md` lists them).

Do not run the script again after Cell 5 starts, and do not change it to pass Cell 3's check on the new shadow variant: a second run of Cell 5 replaces the running shadow. This does not apply when Cell 5 added no shadow variant: the Cell 5 items of Common Issues say when to run it again. If a run stops after Cell 5 starts, read the endpoint with the command above. While it shows `Updating`, wait and read it again. For `Failed` or `UpdateRollbackFailed`, report its `FailureReason`, say which configuration the endpoint is on, and stop. When it is `InService` on the configuration it had before Cell 5, SageMaker rolled the update back: handle it as the Cell 5 "failed while updating" item says. When it is `InService` on the new shadow configuration, run Cell 2, set these values from the lines the earlier cells printed, and run Cells 6 to 8:

- `ORIGINAL_CONFIG_NAME`, `PRODUCTION_VARIANT_NAME` (Cell 3)
- `SOURCE_MODEL_PACKAGE_ARN` (`None` in JumpStart mode) and `BUILT_MODEL_NAME` (Cell 4; set it after Cell 2, which makes a new one)
- `SHADOW_CONFIG_NAME`, `MERGED_MODEL_NAME` (Cell 5; `None` where it printed `None`)

If Cell 6 already ran (it printed its run-log entry, or the run log has a `running` entry for this shadow configuration), run only Cells 7 and 8, with `START_ENTRY_ID` set to that entry's `id`. Until Cell 7 runs, SageMaker copies 1.0 ÷ production's old weight of the requests: 100% when that weight is 1.0 or less.

**Monitoring.** Once Cell 8 has run, make the monitoring changes of the plan with the values the user approved in Step 7: each new configuration with Steps 3 and 4 of `../model-monitoring/create-workflow.md`, then each update or pause with Steps 3 and 4 of `../model-monitoring/change-workflow.md`. Report each one as its Step 4 says. If one fails, the shadow still runs and bills, and the variant it was to score is not scored until it is fixed. Then record what was made, with the run-log writer: `--kind decision --status monitoring-set-up`, the start entry's step and iteration, `--field start_entry_id=<id>`, and `--field created=<names>`, `--field aligned=<names>` and `--field paused=<names>`, each a comma-separated list of configuration names, or `none`. The stop and the promotion read it.

**Common issues:**

- **`list-endpoints` or the eligibility script fails, or the script prints another `not checked: <code>`** (Step 2): report the error, and make no change. If `list-endpoints` is denied (`AccessDeniedException`), ask the user to name the endpoint ⏸. For a credentials or connection error from `list-endpoints` or in `not checked: <code>` (such as `NoCredentialsError`, `ExpiredTokenException` or `EndpointConnectionError`), ask the user to refresh the AWS credentials or check the region, then run the call again. For "cannot deploy a shadow variant", do the item of that name below.
- **The eligibility script prints `not checked: ValidationException`** (Step 2): read the endpoint, its configuration and its production Model with `describe-endpoint`, `describe-endpoint-config` and `describe-model` (the reads of Step 2). If the endpoint is not found ("Could not find endpoint"), do the "Endpoint gone" item; for an endpoint that the user chose from the list, tell the user, and ask them to choose another ⏸. Else name the resource SageMaker cannot find, make no change, and give best-effort guidance (Out of Scope).
- **Endpoint gone** (Step 2): the endpoint was deleted, so a shadow test has no production to copy. Offer to deploy a production model first, as the hand-off to the deployment workflow in Step 1 says. The request names only the endpoint, so the user chooses the model. Deleting an endpoint keeps its endpoint configurations and Models, so first look for the model that one of them was built from (best effort): find a configuration with `aws sagemaker list-endpoint-configs --name-contains <endpoint-name> --sort-by CreationTime --sort-order Descending`, read its production variant's `ModelName` with `describe-endpoint-config`, and read that Model's tags with `aws sagemaker list-tags --resource-arn <model-arn>`. Its `sagemaker.amazonaws.com/model-source` tag names a model package ARN. Without that tag, its `sagemaker-sdk:jumpstart-model-id` tag names a JumpStart model ID. Then ask the user which model to deploy, with the model found, if any, as the suggestion ⏸.
- **Cell 2 raises "cannot deploy a shadow variant"**, the eligibility script (Step 2) exits non-zero with it, or the SDK is missing: the installed SDK has no shadow deployment (it is missing or below the `sdk-getting-started` baseline). Do the "No module named 'sagemaker.core'" item of Common Issues in `../deploy-oss-sagemaker.md`.
- **Cell 3 raises about the endpoint** ("cannot take a shadow variant", "takes no shadow variant", a shadow variant, data capture, SSM access, containers, a VPC): the endpoint changed after Step 2; nothing was created. Tell the user the reason Cell 3 printed. For a running shadow test outside Replace Mode, do Update the Test in `manage-workflow.md`. For a limit of this workflow (data capture configured on or off, SSM access on, a VPC or network isolation), say this workflow has no validated path for it, make no change to the endpoint, and give best-effort guidance, as Step 2 does.
- **Cell 2 or 3 raises "SHADOW_VARIANT_NAME must ..."**: choose another name as Step 4 says, and run Cells 2 and 3 again.
- **Cell 3 raises `ValidationException` "Could not find endpoint configuration" in Replace Mode**: the running test's original configuration was deleted, and nothing was created. Neither a replacement nor a stop can return the endpoint to it (the stop's Common Issues in `manage-workflow.md`): tell the user, make no change to the endpoint, and give best-effort guidance.
- **Cell 4 raises "N deployment configs match"**: more than one published configuration offers `SHADOW_INSTANCE_TYPE`, and nothing was created. Show the configurations that offer it, as `../../scripts/list_hosting_configs.py` prints them, recommend the one marked Default if it is among them, and ask the user to choose ⏸. Then add `config_name="<DeploymentConfigName>"`, the name of the chosen configuration, to Cell 4's `set_deployment_config` call, keep its `instance_type`, and run Cells 2 to 4 again.
- **Cell 4 raises "registered no model package"**: not a Serverless Model Customization fine-tune; nothing was created. Say this workflow has no validated path for it, and offer best-effort guidance.
- **Cell 4 raises "No deployment config published for instance type"**: the shadow model's recipe publishes no hosting configuration for that type, and nothing was created. Show the published types the message lists, recommend the Default, and ask the user to choose ⏸, as Step 4 does; then confirm the plan again as Step 7 does.
- **Cell 4 raises "same model"**: the endpoint did not change. The shadow model is production's model on production's instance type, so the two variants would be the same. Tell the user, and offer another published type (Step 4), which changes the plan as the `ResourceLimitExceeded` item says, or another shadow model, which starts again at Step 3 and goes through Steps 4 to 7, its license included. Offer to delete the Model Cell 4 built, as the "No merged weights" item says.
- **Cell 4 raises while it builds a JumpStart base model** (JumpStart mode): the build created no Model, and the endpoint did not change. Report the error. If it is about the EULA (a `ValidationException` from `CreateModel`), the license was not accepted: do Step 5, and run Cells 2 to 4 again only after the user accepts it. If it names the instance type, offer the model's supported types as Step 4 does, confirm the plan again as Step 7 does, and run Cells 2 to 4 again. Otherwise, make no change to the endpoint, and give best-effort guidance.
- **Cell 5 raises "No merged weights"**: the training wrote no merged weights, which has no validated path here: tell the user, and give best-effort guidance. No endpoint configuration was created, and the Model of Cell 4 does not bill. Offer to delete it with `aws sagemaker delete-model --model-name <built-model-name>`; deletion is permanent ⏸.
- **Cell 5 raises "cannot take a shadow variant: not InService"**: Cell 5 does the eligibility check of Cell 3 again before it creates anything, and the endpoint went to `Updating` after Cell 3 (an autoscaling action, for example). Cell 5 did not change the endpoint; only the Model of Cell 4 exists, and it does not bill. Report the error, and wait until `describe-endpoint` shows `InService`. Then run Cells 3 and 5 again; in script mode, offer to delete that Model as the "No merged weights" item says, then run the script again.
- **Cell 5 raises "failed while updating from endpoint config" or "did not move to shadow endpoint config"**: report it, and read `aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --query "[EndpointStatus, EndpointConfigName, FailureReason]"`. For a capacity or quota reason in the message or the `FailureReason`, do the next item instead. If the endpoint is `InService` on the configuration it had before Cell 5, SageMaker rolled back and the endpoint serves as before (in Replace Mode, the running test goes on); the Models and shadow endpoint configuration Cell 5 printed do not serve or bill. Offer to delete them: the Models as the "No merged weights" item says, and the shadow endpoint configuration with `aws sagemaker delete-endpoint-config --endpoint-config-name <shadow-endpoint-config-name>`; deletion is permanent ⏸. Otherwise, report what the endpoint shows, and stop. Create no monitoring configuration: the new shadow variant does not exist.
- **Cell 5's update fails or rolls back for capacity**: Cell 5 raises "failed while updating from endpoint config" or "did not move to shadow endpoint config", and the message or the endpoint's `FailureReason` names `InsufficientInstanceCapacity`, "Unable to provision requested ML compute capacity" or `ResourceLimitExceeded`. Read the endpoint as the "failed while updating" item says. If it is not `InService` on the configuration it had before Cell 5, report what the endpoint shows, and stop. Else SageMaker rolled back: tell the user that production is unaffected and serves as before (in Replace Mode, the running test goes on), and what the start created: the Model of Cell 4, and the shadow endpoint configuration and any `-merged` Model that Cell 5 printed, which do not serve or bill. Say which type failed, and make no capacity claim, as Step 2 of `../capacity-error.md` says. Then ask the user to choose: the shadow model's next published type that has not failed (recommended, preferring one whose endpoint-usage quota covers the update's peak on that type, with the plan and its cost as Step 7 shows them), or a retry later. In the same question, ask whether to delete what the next run does not reuse; deletion is permanent ⏸. Take the published types as Step 4 does (for a fine-tune, from `../../scripts/list_hosting_configs.py`), and read each quota as Step 2 of `../deploy-oss-sagemaker.md` describes. For `ResourceLimitExceeded`, also offer the increase that the `ResourceLimitExceeded` item offers. For another type, run Cells 2 to 5 again; a retry later runs Cells 3 and 5 again when the user asks, or the script in script mode. Delete what the user chose to, as the "failed while updating" item says.
- **`ValidationException` ... not allowed to use TracingConfig**: the service refused trace capture for this account (the item of that name in Common Issues of `../deploy-oss-sagemaker.md`); a shadow test without trace capture has no validated workflow here: tell the user, and give best-effort guidance. Offer to delete the Models of Cells 4 and 5, as the "No merged weights" item says.
- **Cell 5 raises `Unknown parameter in input: "TracingConfig"`**: the call raised an unknown-parameter error for `TracingConfig`: the installed botocore predates it. Cell 5 created no endpoint configuration, and the endpoint did not change; only the Model of Cell 4 exists, with the `-merged` Model of a LoRA fine-tune if Cell 5 printed one, and they do not bill. Do only two parts of the `Unknown parameter in input: "TracingConfig"` item of Common Issues in `../deploy-oss-sagemaker.md`: the upgrade it asks the user about, and the kernel restart. Its deletion of Cell 3's Model, its cells and its `Merged Model:` item are for that template. Then run Cells 2 to 5 again, or the script; Cell 4 builds a new Model, so offer to delete the first one, and a printed `-merged` Model, as the "No merged weights" item says.
- **Cell 5 raises `ResourceLimitExceeded`**: a quota does not cover the update, and the endpoint did not change. Tell the user the quota and the numbers the message names. Offer an increase to cover them, as `../../../quota_increase_request.md` describes, with the quota that the message names and the endpoint's region. Also offer a smaller shadow count, or, for an instance-type quota, another published type (Step 4). A smaller shadow count or another type changes the plan: confirm it and its cost as Step 7 does, then run Cells 2 to 5 again. The Models and shadow configuration Cell 5 printed do not serve or bill: offer to delete them, as the "failed while updating" item says; deletion is permanent ⏸.
- **Cell 7 raises**: the shadow traffic rate is not set, and the shadow gets the share this step gives above; Cell 6 recorded the test. Report the error, and run Cells 7 and 8 again when the endpoint is `InService`.
- **Cell 8 warns**: report each warning, and the shadow traffic rate and trace capture only as Cell 8 read them. The shadow variant runs and bills either way.

### Step 10: Summary

Tell the user:

- **What runs**: the endpoint, the shadow variant and its instances, and the shadow traffic rate and trace capture as Cell 8 read them
- **Monitoring**: each variant's configuration with the status it read back (Step 9). No scores exist until the first scheduled run
- **Cost**: as Step 7 gave it; the shadow's instances bill per instance-hour until the test stops
- **Results**: callers get only production's responses; both variants' requests and responses go to the endpoint's CloudWatch Logs as traces, and each variant's configuration scores its own
- **Type test**: for production's own model, scores compare the model with itself. The comparison is each variant's serving metrics (latency, errors, utilization), which have no validated workflow here (`manage-workflow.md` Out of Scope): give best-effort guidance from CloudWatch, by `EndpointName` and `VariantName`: latency and errors in `AWS/SageMaker`, instance utilization in `/aws/sagemaker/Endpoints`
- **Later**: check, update or stop the test with `manage-workflow.md`, or promote the shadow model with `promote-workflow.md`, in place or on a new endpoint; stopping returns the endpoint to its original configuration with no downtime

## Replace Mode

Update the Test in `manage-workflow.md` comes here when the user changes a running test's shadow model (a fine-tune or a JumpStart base model), or the shadow's instance type or count. Cell 5 puts the new shadow variant in place of the running one, under a new name. It takes Step 1's region and role, runs Step 2 with the endpoint named (where `shadow test running: <variant>` is expected), skips the choice of Step 3 (the shadow model is the one Update the Test took) but not its checks, and runs Steps 4 to 10, with these differences:

- **Values:** each proposal is the running test's value (its shadow model, instance type, count, shadow traffic rate and monitoring), with the user's change applied.
- **Name:** the new shadow variant needs a name the endpoint does not use: Cell 2 refuses the running shadow's name, and Cell 3 production's. For another shadow model, Step 4's name; for the same shadow model on another type or count, the running shadow's name with `-r2` (then `-r3`, and so on).
- **Monitoring (Step 6):** a configuration for the new shadow variant, with the running test's criteria, schedule and sampling; the running shadow's configuration is deleted after the update (with `../model-monitoring/change-workflow.md`, as Stop step 2 of `manage-workflow.md` shows a delete), since its variant is gone; production's stays.
- **Plan (Step 7):** each change as current → new; the running shadow ends when the update completes. The running shadow serves until the new one does, so the update's peak is 2 × production's count plus the running shadow's count plus the new shadow's (4 instances for one of each); capacity and quota must cover it. The running test's Models are deleted after the update, permanently: `built_model_name` and `merged_model_name` of its start entry, except one that production uses; with no start entry, name the running shadow's Model (from its shadow configuration), and delete it only if the user confirms it in the plan, as Stop step 2 of `manage-workflow.md` does.
- **Code (Step 8):** `[REPLACE_SHADOW]` → `True`; `[ORIGINAL_CONFIG_NAME]` → the running test's `original_endpoint_config_name` (its start entry, else its shadow configuration's `shadow-test-original-endpoint-config` tag), so a later stop still returns to the configuration before the first test; `[CURRENT_SHADOW_VARIANT_NAME]` → the running shadow's variant name; `[REPLACES_ENTRY_ID]` → the running test's start entry `id`, or `None` with no entry. Cell 3 refuses the replacement if the endpoint's shadow variant is not that one, or production's Model differs from the original configuration's.
- **Run (Step 9):** only when the user is back and `describe-endpoint` shows `InService` on the new shadow configuration with the new shadow variant (Cell 8 only warns), delete the running test's Models with `aws sagemaker delete-model --model-name <model-name>`, then make the monitoring changes; otherwise report what the endpoint shows, and delete nothing. Record `monitoring-set-up` for the new start entry with what production's monitoring carries from the replaced test, so a later stop or promotion can put it back: `created` is the new shadow's configuration plus the production configurations the replaced test's decision lists as created, and `aligned` and `paused` are that decision's.
