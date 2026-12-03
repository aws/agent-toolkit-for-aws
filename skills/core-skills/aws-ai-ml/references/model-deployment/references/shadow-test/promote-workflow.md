# Promote the Shadow Model of a Shadow Test

Promotion ends the shadow test, in one of two ways the user chooses (Step 3): the shadow model replaces production in place, under production's variant name, or it moves to a new endpoint of its own while production stays as it was. Both ways apply to a fine-tuned and to a JumpStart shadow model. In place, it then cleans up the test (the shadow endpoint configuration, the shadow's monitoring configuration and a Model nothing serves) and keeps the original configuration and production Model for an undo; when the user no longer needs the undo, they can be deleted too (Step 7).

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Promoting a shadow model in place when its instance type differs from production's (the shadow model was built for its own type); a new endpoint takes it on its own type
- Promoting to a share of traffic below 100% (a canary or A/B split between the two models)
- Promoting on an endpoint with more than one production variant
- Promoting a test whose shadow variant is registered with Application Auto Scaling (deregistering its scalable target)
- Promoting in place when production's variant runs on reserved capacity (a training plan or an ML reservation): the shadow variant has no capacity reservation, so the promoted variant would run on on-demand capacity
- Promoting the shadow model with production's model settings (download and startup timeouts, volume size, AMI version) or its SSM access
- Promoting a test whose original configuration is not recorded (no start entry and no `shadow-test-original-endpoint-config` tag) or was deleted: there is no configuration to return to

## Workflow

### Step 1: Find the Test

Do Find the Test and its drift check in `manage-workflow.md`. Promotion needs the start entry's `id`, `original_endpoint_config_name`, `shadow_endpoint_config_name`, `production_variant_name`, `shadow_variant_name` and `built_model_name`. With no start entry, take them from what Find the Test read, and set no `id` and no `built_model_name`; this needs the `shadow-test-original-endpoint-config` tag for the original configuration. A test without it, or whose original configuration SageMaker cannot find (`aws sagemaker describe-endpoint-config --endpoint-config-name <original-endpoint-config-name>`), has no validated promotion here: tell the user, make no change to the endpoint, and give best-effort guidance. Note for Step 3 whether the shadow's instance type differs from production's (the shadow configuration shows both, as Find the Test reads it), and whether production's variant there has a `CapacityReservationConfig` (`aws sagemaker describe-endpoint-config --endpoint-config-name <shadow-endpoint-config-name> --query "ProductionVariants[0].CapacityReservationConfig"`): either one rules out a promotion in place.

### Step 2: Show the Results So Far

Before the user decides, show the scores of each variant: run the results check of the model-monitoring sub-workflow (Step 7E of `../../overview.md`) for each variant's configuration. If a variant has no configuration, or no run scored it yet, say so: the decision then does not rest on this test's scores.

### Step 3: Choose How to Promote

In the first sentence of the reply, say that promotion ends the shadow test. Then ask how ⏸. Propose in place unless Step 1 ruled it out:

- **Replace production in place:** the shadow model serves every request to the endpoint, under production's variant name, on production's instance type and count: the shadow variant's Model becomes production's, and the caller's endpoint stays the same. Steps 4 to 7.
- **Host the shadow model on a new endpoint:** production stays as it was on its endpoint, and callers move to the new one themselves. Do it in two parts, each with its own approval:
  1. Stop the test as Stop the Test in `manage-workflow.md` does: the shadow goes, the test's Models and the shadow's monitoring configuration are deleted, and production's monitoring goes back to its state before the test.
  2. Deploy the shadow model to a new single-model endpoint, the shape the test measured, on the shadow's instance type, with Steps 1 to 6b of `../../overview.md`. For a fine-tune (`new`, its model package), propose the single-model endpoint rather than the Multi-Adapter Endpoint that overview recommends by default. For a JumpStart model, its model ID and `jumpstart_model_version` from the start entry, the version the test ran, go to the JumpStart path of that overview, which deploys a single-model endpoint. The new endpoint starts with one instance, as the deployment templates set: say so when the shadow had more. Carry the criteria ARN of the test's monitoring configurations into that deployment, so its Step 6b monitoring offer uses it.

  Steps 4 to 7 do not apply.

### Step 4: Confirm the Promotion

Tell the user what promotion does, and ask them to confirm. This one confirmation covers each item below, the clean-up included: it is the Step 2 approval of `../model-monitoring/change-workflow.md` (Step 7D of `../../overview.md`) for the monitoring changes. Sort it as Step 7 of `start-workflow.md` does: a headline (the shadow model serves every request under `<production-variant>`, the shadow stops billing, and what is deleted), the user's choices (the sampling production's configuration goes back to; delete or pause the shadow's configuration), and the items below as the detail.

- The shadow model `<shadow-model>` serves every request to `<endpoint-name>`, under production's variant name `<production-variant>`, on production's instance type and current instance count, with production's routing, core-dump and instance-provisioning-timeout settings. The update is in place, with no downtime; a scaling policy on that variant stays, since SageMaker allows a model change on an autoscaled variant
- The promoted variant does not keep production's model settings or its SSM access: name each of `ModelDataDownloadTimeoutInSeconds`, `ContainerStartupHealthCheckTimeoutInSeconds`, `VolumeSizeInGB`, `InferenceAmiVersion` and `EnableSSMAccess` that production's variant has (`aws sagemaker describe-endpoint-config --endpoint-config-name <shadow-endpoint-config-name> --query "{production: ProductionVariants[0], shadow: ShadowProductionVariants[0]}"`). The promoted variant keeps the model settings that the shadow model ran with in the test: name each of the four model settings above that the shadow variant has. The SDK cannot send `EnableSSMAccess`
- The shadow variant ends, and its instances stop billing when the update completes. Production's cost per instance-hour stays the same: the instance type and count do not change. At the peak of the update, these instances run together: 2 × production's count plus the shadow's count, all of production's type. So capacity and quota must cover production's count more than now. In every other way, the update runs and bills as the start's update does (the Update item of Step 7 of `start-workflow.md`)
- Trace capture: the promoted configuration keeps the test's, not the original configuration's. Read both with `describe-endpoint-config` and name the test's settings and each difference from the original's `TracingConfig` (`aws sagemaker describe-endpoint-config --endpoint-config-name <original-endpoint-config-name> --query TracingConfig`). Traces bill as CloudWatch Logs ingestion and storage, and the payloads are customer prompts and responses: give the advice Step 4b of `../../overview.md` gives for them
- Monitoring: each configuration scoped to the shadow variant is deleted after the update, as Stop step 2 of `manage-workflow.md` says: name its alarms as that step does, since a `no-scoring` alarm on it can fire and notify after the promotion. The configuration scoped to `<production-variant>` stays: it now scores the shadow model. One the start aligned gets its values from before the test back (its restore payload; the test's `monitoring-set-up` decision names it, as Stop step 2 reads it), and one the start created gets the usual sampling of `../model-monitoring/create-workflow.md` § Requirements; the user can keep 100% with no cap, whose cost grows with traffic. A configuration that names no variant and that the start paused stays paused, so production is not scored twice: say so, and that it can be resumed or deleted later. For each change, show what `../model-monitoring/change-workflow.md` Step 2 shows for it, its alarm check included
- Clean-up after the update, permanent: the shadow endpoint configuration `<shadow-endpoint-config-name>`, which then serves nothing, is deleted, and so is the Model `<built-model-name>` (`built_model_name` of the start entry), unless it is the shadow variant's `ModelName`, as it is for a JumpStart shadow model: the promoted variant serves that Model, so it stays
- Undo: the original configuration `<original-endpoint-config-name>` and the original production Model stay. `aws sagemaker update-endpoint --endpoint-name <endpoint-name> --endpoint-config-name <original-endpoint-config-name> --retain-all-variant-properties` (with `--retain-deployment-config` when Stop step 3 of `manage-workflow.md` adds it) returns the endpoint to the original production Model

⏸ Wait for user approval.

### Step 5: Generate Code

Read `../code_output_guide.md` for the output format. Start the notebook with a markdown cell that contains only `# Promote the Shadow Model of a Shadow Test`. Make each cell from `../../code_templates/shadow-promote.py`, split at its `# Cell N:` comments:

- **Cell 1**: Setup (installs nothing)
- **Cell 2**: Configuration
- **Cell 3**: Check the Shadow Test (read-only; the drift check, and the instance-type and reserved-capacity checks of Step 1)
- **Cell 4**: Create the Promoted Endpoint Configuration (one production variant that runs the shadow model; trace capture, metrics and encryption from the shadow configuration, and no data capture, which SageMaker rejects beside trace capture)
- **Cell 5**: Update the Endpoint (waits until `InService`, then raises if the endpoint is not on the promoted configuration with no shadow variant)
- **Cell 6**: Record the Promotion (one run-log entry, status `promoted`; with no start entry, it also records the original configuration for the undo)

Placeholders, Cell 2:

- `[REGION]` → the region of the test's endpoint (e.g., `us-west-2`)
- `[ENDPOINT_NAME]`, `[ORIGINAL_CONFIG_NAME]`, `[SHADOW_CONFIG_NAME]`, `[PRODUCTION_VARIANT_NAME]`, `[SHADOW_VARIANT_NAME]` → from the start entry: `endpoint_name`, `original_endpoint_config_name`, `shadow_endpoint_config_name`, `production_variant_name`, `shadow_variant_name`; with none, from Step 1. With no start entry, Cell 6 records the original configuration, so the undo still has it once the clean-up deletes the shadow configuration and its tag
- `[START_ENTRY_ID]` → the start entry's `id`, or unquoted `None` with no start entry (Cell 6 then records `endpoint_name`)
- `[PROJECT_DIR]`, `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` → as `../../../directory-management/overview.md` § _Run Log_ describes them; the step and iteration are the start entry's, or the current ones with no start entry
- `PROJECT_ID` (a setting) → the active `ProjectId`, or `None` with no active project

### Step 6: Run It

Cell 5 waits on AWS for 5 to 15 minutes when `LastDeploymentConfig` is null, and longer when it is set (the Update item of Step 7 of `start-workflow.md`): run it as Running a Deployment in `../code_output_guide.md` says, now, or submitted with the turn ended. On a submit, tell the user the endpoint and the promoted configuration Cell 4 printed. In notebook mode, run Cell 6, or have the user run it, once `describe-endpoint` shows `InService` on the promoted configuration with no shadow; a submitted script runs it itself, so read its output once the script has exited. Skip Cell 6 if the run log already has a `promoted` entry that names the start entry, or, with none, the endpoint. Do not run the script again after Cell 5 starts: Cell 3 stops it, because the endpoint is no longer on the shadow configuration. If a run stops after Cell 5 starts, read `aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --query "[EndpointStatus, EndpointConfigName, ShadowProductionVariants, FailureReason]"`. While it shows `Updating`, wait and read it again. When it is `InService` on the promoted configuration with no shadow, record the promotion with the writer's CLI, as Cell 6 does; when it is `InService` on the shadow configuration, SageMaker rolled the update back: handle it as the Cell 5 "not on the promoted configuration" item says. For `Failed` or `UpdateRollbackFailed`, report its `FailureReason`, say which configuration the endpoint is on, and stop.

**Clean up.** Only once `describe-endpoint` shows `InService` on the promoted configuration with no shadow, do the clean-up of Step 4: `aws sagemaker delete-endpoint-config --endpoint-config-name <shadow-endpoint-config-name>`, `aws sagemaker delete-model --model-name <built-model-name>` when Step 4 named that Model, and the monitoring changes with Steps 3 and 4 of `../model-monitoring/change-workflow.md`. Report what each deleted, or the error it returned: an error leaves that resource, and the promotion stands.

**Common issues:**

- **Cell 2 raises "cannot carry trace capture"**: the installed SDK reads no trace capture from an endpoint configuration, so the promoted configuration would lose the test's; nothing was changed. Do the "No module named 'sagemaker.core'" item of Common Issues in `../deploy-oss-sagemaker.md`.
- **Cell 3 raises**: the endpoint changed after Step 1; nothing was created. Tell the user what Cell 3 printed. For a limit of a promotion in place (the shadow model on another instance type, or production on reserved capacity), make no change to the endpoint, and offer a new endpoint, as Step 3 does.
- **Cell 5 raises that the endpoint is not on the promoted configuration**: report the error. If the endpoint is `InService` on the shadow configuration, SageMaker rolled the update back, and the test runs as before: do no clean-up. The promoted endpoint configuration serves and bills nothing. Offer to delete it with `aws sagemaker delete-endpoint-config --endpoint-config-name <promoted-endpoint-config-name>`; deletion is permanent ⏸.
- **Cell 5 raises `FailedStatusError`**: the update ended in `Failed` or `UpdateRollbackFailed`. Read `describe-endpoint` as Step 6 does, report the `FailureReason` and the configuration the endpoint is on, and make no further change.
- **Cell 5 raises `ResourceLimitExceeded`**: a quota does not cover the update. The endpoint did not change: the test runs and bills as before. Offer a quota increase as the Cell 5 `ResourceLimitExceeded` item of `start-workflow.md` does.
- **Cell 5 raises `ValidationException`: "Cannot update in-progress endpoint"**: the endpoint went to `Updating` after Cell 3 (an autoscaling action, for example), and SageMaker refused the update. The endpoint did not change: the test runs and bills as before, and the promoted endpoint configuration serves and bills nothing. Report the error, and wait until `describe-endpoint` shows `InService`. Then run Cells 3 and 5 again (Cell 5 uses the configuration Cell 4 created), or offer to delete that configuration as the Cell 5 "not on the promoted configuration" item says. In script mode, offer that deletion, then run the script again: the endpoint is on the shadow configuration, so Step 6's rule against a second run does not apply.
- **`ValidationException`: ... "must be deregistered as scalable targets with Application Auto Scaling" ...**: do the item of that name in the stop's Common Issues in `manage-workflow.md`. In a promotion, the promoted endpoint configuration that Cell 4 created serves and bills nothing: offer to delete it as the Cell 5 "not on the promoted configuration" item does.

### Step 7: Summary

Tell the user:

- **What runs**: the endpoint, the shadow model as `<production-variant>`, and its instances
- **Cost**: production's instances as before; the shadow's instances stopped; the test's trace capture goes on, billed as CloudWatch Logs
- **Scoring**: the monitoring configurations that still run, from Step 4
- **Cleaned up**: what Step 6 deleted, and anything it could not delete
- **Undo**: the `update-endpoint` command from Step 4; its configuration is the start entry's `original_endpoint_config_name`, or, with no start entry, the `promoted` entry's
- **When the undo is no longer needed**: the original configuration and the original production Model can be deleted. When the user says they will not undo the promotion, offer to delete them, permanently ⏸: `aws sagemaker delete-endpoint-config --endpoint-config-name <original-endpoint-config-name>`, and `aws sagemaker delete-model --model-name <model-name>`, where `<model-name>` is the production variant's `ModelName` in the original configuration, read with `describe-endpoint-config` as step 2 of Find the Test in `manage-workflow.md` reads the shadow configuration. Before the offer, check that no other endpoint uses them: for each other endpoint of `aws sagemaker list-endpoints`, read its configuration with `describe-endpoint`, and that configuration's Models with `describe-endpoint-config`. Keep one that another endpoint uses, and say so
