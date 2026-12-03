# SageMaker Training Sessions

This is a routed sub-workflow of the `finetuning` skill. It guides users through generating, reviewing, running, monitoring, stopping, and resuming custom training loops on SageMaker Training Sessions.

## Routing Boundary

Use this workflow when at least one of these is true:

- The user explicitly asks for SageMaker Training Sessions.
- The user needs a user-authored operation sequence.
- The user needs custom evaluation or checkpoint timing inside the loop.
- The user needs to control the RL algorithm itself: sampling, advantages, loss, policy refresh, or rollout staleness.
- The user asks for status, stop, cleanup, or resume of an existing Training Session.

Return to the parent `finetuning` workflow's managed path when a supported SFT, DPO, RLVR, or RLAIF trainer satisfies the request. A request to "fine-tune" by itself is not enough to select Training Sessions, and neither is a custom reward function: a reward that scores a single response is managed RLVR unless the user also needs to change the algorithm.

RFT is a separate managed experience and must not be presented as Training Sessions. Estimator, BYOC, HyperPod, server-ful, traditional ML, CPT, and full-rank requests route to the appropriate managed or generic Training Job guidance.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Resuming a custom RL run (the canonical template does not restore the rollout cursor, sampler version, or random seeds).
- DPO, RLAIF, CPT, or full-parameter training inside a Training Session.
- Deploying a Training Sessions `sampler_path` (`model-deployment` assesses compatibility only).
- Estimator, BYOC, HyperPod, or other server-ful training jobs.

## User-Facing Terminology and Availability

- Use **SageMaker Training Sessions** in every user-facing response and artifact. Do not output internal implementation names, including when one appears inside a discovered role or resource name; describe the resource generically or request its ARN without echoing the internal name.
- Skill activation is an intent decision, not proof that execution is available. Before execution, verify account access, supported Region, supported model and technique, exact SDK availability, IAM permissions, and required inputs as §2 describes.
- Execution requires confirmed account access. Never infer access from the user's phrasing, an attached managed policy, or successful skill activation.
- If account or Region availability cannot be verified, generation/review may continue after generation confirmation, but execution is `BLOCKED`.
- Generation-only mode must not install packages, execute or import generated code, byte-compile it, or call AWS APIs.

## Intent Modes

Classify the request before asking planning questions:

1. **Generate** — create a reviewable script or notebook without starting a session.
2. **Run** — generate or use existing code and execute paid operations.
3. **Status** — inspect an existing session or its checkpoints.
4. **Stop** — stop a live session while preserving its record and checkpoints.
5. **Cleanup** — after explicit confirmation, delete a successful session or stop a failed/live session while preserving checkpoint model packages.
6. **Resume** — create a new session from a resumable state checkpoint.

Status, stop, cleanup, and resume requests go directly to the requested operation. Do not force a complete model-customization plan for these one-off operations.

## Required Inputs

For generation, resolve and record:

- Technique: SFT or custom RL.
- Output mode: Jupyter notebook or Python script.
- Base-model SageMaker Hub content ARN.
- AWS Region.
- Execution-role ARN.
- Model-package-group ARN.
- S3 output path.
- Dataset location and validated schema.
- LoRA rank and alpha.
- Explicit model-license acceptance and account-access confirmation.
- Exact released Training Sessions SDK installation spec.
- Exact cookbook source revision used by the generated code.

For custom RL, also resolve:

- Base-model name used for cookbook prompt-template selection.
- Supported chat-template selector.
- Held-out validation dataset location and validated schema.
- Environment reset and step contract.
- Reward calculation.
- Grouped or Monte Carlo advantages.
- Loss: PPO, importance sampling, or CISPO.
- Sampling parameters and policy-refresh cadence.
- Rollout concurrency and maximum turns.
- Tool declarations and tool-result behavior, when applicable.
- Policy-staleness limit and stale-rollout behavior.

Use existing conversation context and read-only discovery before asking the user. Show missing inputs as `BLOCKED` with the exact value or decision needed.

All SageMaker resources must be in the same Region. Never invent model compatibility, resource ARNs, SDK versions, or package locations.

## Dependency Rules

- Do not install packages while generating code.
- Do not use an unpinned VCS branch or an open-ended dependency range.
- Replace `[SAGEMAKER_TRAIN_INSTALL_SPEC]` with an exact compatible `sagemaker-train` version from PyPI (for example `sagemaker-train==1.25.0`). Cookbook revision `6801edd4d39ecd6357e5710d4721f23b196410cb` imports `sagemaker.train.training_session`, which is first published in `sagemaker-train` 1.25.0, and is tested here with `sagemaker-train==1.25.0`; older SDK versions are `BLOCKED`. The SFT template also pins `datasets`, which the cookbook's SFT data loader imports but does not declare.
- Treat the pinned GitHub cookbook dependency as an intentionally reviewed Rule 31 non-AWS source because no approved released artifact is available. Do not unpin it or substitute another source; select a newer revision only after review.
- If the SDK distribution or compatible version cannot be verified, leave execution `BLOCKED`; the generated artifact may still be produced for review.
- If installation reports `No matching distribution found`, do not lower or remove the pin. Report that the pinned `sagemaker-train` version is unavailable and keep execution blocked until it can be installed from PyPI.

## Workflow

### 1. Confirm the Execution Path

If the user has not explicitly selected Training Sessions, explain the relevant paths briefly:

- **Supported managed serverless trainer** — the simplest option for standard techniques.
- **Custom SageMaker Training Sessions loop** — direct control of training, sampling, evaluation, rewards, and checkpoints.
- **Generic server-ful Training Job or HyperPod path** — Estimator, BYOC, full-rank, distributed, HyperPod, or traditional ML guidance; not a validated Training Sessions workflow.

Record the confirmed technique, execution path, and reason. Do not over-trigger this workflow for ordinary fine-tuning. For SFT, managed defaults select the supported trainer, while direct operation control selects custom LoRA SFT through Training Sessions. If the SFT request is ambiguous, ask whether managed defaults are sufficient or direct operation control is required.

#### Change the Execution Path

Re-evaluate the route whenever the user adds or removes direct-control requirements. Before any job or session starts, update the plan and regenerate only after confirmation; do not create, stop, or delete resources merely because the selected path changed.

After execution starts or completes, there is no in-place conversion between managed serverless training, Training Sessions, and generic server-ful Training Jobs. Preserve the existing resource and lineage, verify the completed output, and treat the destination as a new run. The canonical Training Sessions templates require a supported base-model Hub content ARN; do not assume a managed-training model package can replace it. Likewise, do not assume a Training Sessions `sampler_path` package is accepted by a managed trainer. If destination compatibility is not explicitly verified, report the transition `BLOCKED` rather than fabricating a conversion.

### 2. Validate Prerequisites

1. Verify Training Sessions account access and Region availability: run `aws sagemaker list-training-sessions --region <region> --max-results 1`. A successful response confirms both for that account and Region; an access-denied or unknown-operation error means they are unverified. If the probe cannot run, ask the user to confirm account access. If either is unverified, mark execution `BLOCKED`; do not claim Training Sessions execution is available.
2. Confirm the base model and technique. Use `model-selection` and `finetuning-technique` when either is unresolved. Follow the parent fine-tuning EULA workflow: show the model's license and require explicit acceptance for gated models. Do not open a session until model access is confirmed.
3. Confirm the exact Training Sessions SDK environment through `sdk-getting-started` before any AWS call.
4. Verify `AmazonSageMakerTrainingSessionAccess` or equivalent least-privilege permissions, including a role passable to `training-session.sagemaker.amazonaws.com` and scoped S3, model-package, and KMS access.
5. Validate the dataset through `dataset-quality`; route format changes through `dataset-transformation`.
6. Validate that the Region embedded in every ARN and S3 location agrees with the configured supported Region.
7. For custom RL, validate the environment and reward contract before treating code as runnable.
8. Read `references/data-and-artifacts.md` and apply its data and checkpoint contracts.

Read-only discovery is allowed before confirmation. Creating a session, sending a training or sampling operation, stopping a session, deleting a session, or deleting a rolling checkpoint is a mutation.

### 3. Confirm Before Generation

Summarize the resolved technique, output mode, Region, model, role, model-package group, S3 output, dataset, LoRA settings, license status, dependency revisions, and remaining blocked inputs. Ask the user to approve writing the notebook or script, and wait for approval. This approval authorizes artifact generation only; it does not authorize dependency installation or paid operations.

### 4. Generate the Project

Read `../../../code_output_guide.md` and `references/placeholders.md`, then select the canonical template. For **Generate** intent, the no-install rule in this workflow overrides the shared script-mode instruction to install dependencies before writing code: record the exact dependencies in the artifact, but do not install them until **Run** intent after explicit execution confirmation.

Select the canonical template:

- SFT → `../../code_templates/training_sessions_sft.py`
- Custom RL → `../../code_templates/training_sessions_custom_rl.py`

Generate exactly one requested output mode. Preserve the template's operation order, imports, lifecycle, and cleanup behavior. Replace every bracketed placeholder that is required for the selected workflow, including `[RUN_ENTRYPOINT]`:

- Notebook mode → `await run_notebook_mode()`
- Script mode → `run_script_mode()`

Do not treat an artifact containing unresolved runnable placeholders as executable.

The project must persist:

- Resolved configuration.
- Per-step metrics.
- `checkpoints.jsonl` with separate `state_path` and `sampler_path` values.
- Training logs.
- The session name and final artifact references.

For custom RL, replace the example environment with the user's environment and reward behavior. Do not silently substitute a toy reward for the user's reviewed reward contract.

The reward environment is a user-editable file at `<project-dir>/scripts/user_environment.py`. In notebook mode, emit the `%%writefile <project-dir>/scripts/user_environment.py` cell AND write the file to disk so the user can edit it in place before execution. In script mode, write the file to disk directly. The generated run code imports `UserEnvironment` from that file rather than defining it inline.

### 5. Review Before Execution

Present:

- The generated file paths.
- Resolved Region, base model, role, model-package group, and S3 output path.
- Model license/access confirmation; never set the generated acceptance gate to `True` without explicit user consent.
- Technique, loss, checkpoint cadence, and estimated operation sequence.
- Remaining blocked inputs.

Generation does not authorize execution. Ask for explicit confirmation immediately before the first paid operation, and say in that step that the session bills for GPU capacity and processed tokens from the moment it opens until it is stopped or deleted, and that checkpoint model packages and S3 artifacts remain and keep their storage cost afterwards. Confirmation for one run does not authorize later retries or a second session.

### 6. Execute and Monitor

After confirmation:

1. Open the session and wait for it to become live.
2. Use the tokenizer returned by the training client.
3. Start the session watchdog before awaiting operations.
4. Execute the selected SFT or RL sequence.
5. Report session status, current step, key metrics, and newest durable checkpoint.
6. Never silently replay a forward/backward, optimizer, sampling, or checkpoint operation after an ambiguous failure.

Offer the user a choice between waiting in the conversation and starting the run without waiting. To start without waiting, run the script mode artifact in the background with output redirected to a log file, report the session name, run folder, and log path, and end the turn. Later progress comes from §7 Check Status and the run folder's `training.log` and `metrics.jsonl`, not from the earlier turn.

Read `references/lifecycle.md` for operation ordering, watchdog states, and teardown requirements.

### 7. Check Status

For a status-only request:

1. Take the session name from the conversation, `PLAN.md`, config, logs, or manifests. Otherwise run `aws sagemaker list-training-sessions --region <region>` and offer the recent sessions to choose from instead of asking for a name.
2. Run `aws sagemaker describe-training-session --training-session-name <name> --region <region>` as described in `references/lifecycle.md`.
3. Report the human-readable status and `FailureReason` when present.
4. Report the newest state checkpoint and weight snapshot from `checkpoints.jsonl` when available.
5. Do not start, stop, delete, or resume anything.

### 8. Resume

SFT resume opens a new Training Session from a state checkpoint (`state_path`) and continues where the source run stopped; it does not attach to a running session.

1. Find the source run folder (conversation, `PLAN.md`, or `manifests/`). The template picks its newest state checkpoint.
2. Confirm with the user: a distinct new session name, the checkpoint and its step, and `MAX_STEPS_OVERRIDE` if the run should train past the source's `MAX_STEPS`. Say that the resume opens a new paid session that bills until it is deleted, and that the source run and its checkpoints are kept.
3. Generate the run from `../../code_templates/training_sessions_resume_sft.py`. It takes the account, Region, role, base model, dataset and batch settings from the source `config.json`, so the resumed run rebuilds the same batches, and it refuses a checkpoint it cannot resume.
4. Run it after explicit execution confirmation, as §6 describes, and report the session, the steps trained, the final state checkpoint and weight snapshot, and the cleanup result. The run folder's `resume_provenance.json` names the source.

If the run fails, keep its run folder for investigation and retry under another new session name.

Custom RL resume has no validated workflow: the pinned cookbook does not restore the dataset/rollout cursor, sampler version, and random seeds. Tell the user so, offer a fresh run from the same base model or best-effort guidance from general knowledge, and do not restart from step zero under a continued counter or claim a correct resume.

A `sampler_path` weight snapshot is also not resumable SFT state: it lacks optimizer state and the recorded batch cursor. Reject attempts to use it with `create_training_client_from_state_with_optimizer`. An independent session from the same base model is a new lineage, not a resume. For every session-to-session transition, verify completed checkpoint status, account and Region consistency, model compatibility, execution role, new session name, and explicit confirmation; preserve the source session and manifest.

### 9. Stop or Clean Up

- **Explicit stop:** before asking, say that a stopped session cannot be restarted (continuing needs a new session from a `state_path`) and that its completed checkpoints remain and keep their storage cost. After confirmation, run `aws sagemaker stop-training-session --training-session-name <name> --region <region>`, confirm `Stopped` with `describe-training-session`, and preserve its record and checkpoints.
- **Explicit cleanup:** before asking, say that deletion removes the session record permanently while checkpoint model packages remain. After confirmation, stop the session first if it is not `Stopped`, then run `aws sagemaker delete-training-session --training-session-name <name> --region <region>` and confirm that `describe-training-session` returns `ResourceNotFound`.
- **Success:** save the permanent final state checkpoint and weight snapshot (`sampler_path`), verify their ARNs, then delete the session with stop-if-active.
- **Failure or cancellation:** stop the session but do not delete its record or completed checkpoints.
- Cleanup must run synchronously in the final failure path so ordinary task cancellation cannot interrupt the stop.
- A cleanup error must never replace the original training error.

### 10. Evaluate Between Sessions

Training Sessions supports user-authored in-loop evaluation logic and cadence as part of the custom loop. Post-training model evaluation is a separate workflow that starts only from a final completed, compatible `sampler_path` model-package ARN:

- **LLM-as-Judge** — requires a completed compatible final weight snapshot (`sampler_path`), an evaluation dataset, and a supported judge model.
- **Custom Scorer** — requires a completed compatible final weight snapshot (`sampler_path`), an evaluation dataset, and a confirmed compatible scorer.

Route these through `model-evaluation`; do not implement a hand-written inference loop. Missing evaluation data, an incomplete or incompatible model package, or an unavailable scorer is `BLOCKED` until the user selects a compatible alternative. Evaluation does not mutate, resume, stop, or delete the source session.

After evaluation, record the source `sampler_path`, evaluation type, dataset, metrics, and result. Results may inform another training round, but never start one automatically. Re-run technique and execution-path selection, preserve the prior session lineage, and obtain separate generation and execution confirmations for any new session or managed job.

## Completion Report

Report:

- Session name and final status.
- Steps completed.
- Metrics and log paths.
- Final `state_path` and `sampler_path` model-package ARNs.
- Whether cleanup was independently verified from `cleanup.json`. Report `SucceededCleanupUnverified` or `FailedCleanupUnverified` with a warning when the runner did not prove successful-session deletion or failed-session stop, and offer the §9 cleanup for that session.
- Any retained rolling checkpoints or cleanup warnings.

Do not suggest deployment until a final weight snapshot exists and the user asks to continue. If asked, hand the manifest's `sampler_path` model-package ARN to `model-deployment` for compatibility assessment. Do not present the checkpoint as a managed training job or copy the cookbook's raw deployment notebook into the user project.

## References

- `references/lifecycle.md` — operation order, watchdog, checkpoint, resume, and teardown contracts.
- `references/data-and-artifacts.md` — SFT/RL data contracts and persisted artifacts.
- `references/custom-rl.md` — environment, rollout, advantage, loss, staleness, and tool requirements.
- `../../../code_output_guide.md` — shared notebook and script generation rules.
- `references/placeholders.md` — expected format and examples for every template placeholder.
- `../../code_templates/training_sessions_resume_sft.py` — SFT resume from a source run's state checkpoint.
- `../../code_templates/training_sessions_sft.py` — canonical SFT workflow.
- `../../code_templates/training_sessions_custom_rl.py` — canonical custom RL workflow.
