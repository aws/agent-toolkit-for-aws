# Training Sessions Lifecycle

## Official API Names

Use the exact SageMaker API operation names when describing service calls:

- Lifecycle APIs: `CreateTrainingSession`, `DescribeTrainingSession`, `ListTrainingSessions`, `StopTrainingSession`, and `DeleteTrainingSession`.
- Training runtime: `ExecuteTrainingOperation` and `GetTrainingOperationResult`.
- Sampling runtime: `ExecuteSamplingOperation` and `GetSamplingOperationResult`.

The pinned Python SDK and cookbook expose higher-level snake_case wrappers. `ServiceClient.create_lora_training_client` creates the session through `CreateTrainingSession`; `forward_backward_async`, `optim_step_async`, and checkpoint methods submit and poll training operations; sampling methods submit and poll sampling operations. Use snake_case only when naming the concrete SDK method in code, not as the service API name.

## Session Setup

Create `ServiceClient` with the Region, execution role, model-package-group ARN, and S3 output path. Open a LoRA client with `create_lora_training_client`, then obtain the tokenizer with `training_client.get_tokenizer()`. The canonical calls live in `../../../code_templates/training_sessions_sft.py` and `../../../code_templates/training_sessions_custom_rl.py`.

The client creation call waits for the session to become usable. Always use the tokenizer returned by the training client.

## SFT Operation Order

For each batch:

1. Submit `forward_backward_async(batch, loss_fn=LossFunction.CROSS_ENTROPY)`.
2. Submit `optim_step_async(AdamParams(...))` immediately after it.
3. Await the forward/backward result.
4. Await the optimizer result.
5. Optionally run forward-only evaluation.
6. Persist metrics and checkpoint on the configured cadence.

The service sequences operations on the session. Do not reorder them and do not silently replay an operation after an ambiguous client failure.

## Custom RL Operation Order

For each policy step:

1. Refresh the sampler on the configured cadence by saving current weights and binding a sampling client to that checkpoint.
2. Collect rollout groups concurrently against the recorded sampler version.
3. Evaluate rewards through the user environment.
4. Compute grouped or Monte Carlo advantages.
5. Convert transitions into training datums containing target tokens, weights, behavior log probabilities, and advantages.
6. Submit forward/backward with PPO, importance-sampling, or CISPO loss.
7. Submit and await the optimizer operation in sequence.
8. Record rewards, lengths, loss, policy version, staleness, timing, and validation metrics.
9. Save periodic or rolling checkpoints.

A sampler refresh must explicitly bind requests to the saved weight snapshot (`sampler_path`). A weight save by itself is not proof that subsequent sampling uses those weights.

## Watchdog

For status, run `aws sagemaker describe-training-session --training-session-name <name> --region <region>`. Read `TrainingSessionDetail.TrainingSessionStatus` and `FailureReason`; `ResourceNotFound` means the session was deleted. If the installed AWS CLI has no `describe-training-session` command, upgrade the CLI rather than guessing; generated code checks status through the pinned SDK's `ServiceClient` instead. A failed describe means liveness is unknown, not that the session failed. See the [SageMaker API reference](https://docs.aws.amazon.com/sagemaker/latest/APIReference/Welcome.html) for the operations; they may change.

Poll `DescribeTrainingSession` while operations are pending.

Live `TrainingSessionStatus` values (service status `Blocked` is distinct from the workflow gate `BLOCKED`):

- `Pending`
- `Created`
- `Running`
- `Blocked`

If the session reaches another status, stop waiting for operation futures and surface the service's `FailureReason`. A failed status poll means liveness is unknown; it is not proof that the session failed.

## Checkpoint Types

| Artifact         | Contents                         | Use                                     |
| ---------------- | -------------------------------- | --------------------------------------- |
| State checkpoint | LoRA weights and optimizer state | Resume training in a new session        |
| Weight snapshot  | LoRA inference/sampling weights  | Sampling and supported deployment paths |

Both artifacts are SageMaker model packages. Record their ARNs separately as `state_path` and `sampler_path`.

### Periodic Checkpoint

A periodic checkpoint may save both a state checkpoint and a weight snapshot. Record step, epoch or rollout cursor, sampler version, and artifact ARNs.

### Rolling Checkpoint

A rolling checkpoint is state-only crash recovery. Save and verify the replacement before deleting the previous rolling model package. Keep a retention TTL as a safety net when supported.

### Final Checkpoint

The final checkpoint is permanent, has no TTL, and is written after all pending saves finish. It must be the last checkpoint record.

## Resume

SFT resume uses the pinned cookbook's resume: the new session opens from the state checkpoint (`create_training_client_from_state_with_optimizer`) under a distinct new session name, continues at `step + 1`, and skips the batches the source run already trained. The resume template seeds the new run folder with the source checkpoint record so the cookbook finds it.

Custom RL resume has no validated workflow until dataset/rollout cursor, sampler-version, and random-seed restoration are available.

## Teardown

### Success

1. Save and verify the permanent final state checkpoint and weight snapshot (`sampler_path`).
2. Record their model-package ARNs.
3. Delete the session with `stop_if_active=True`.

Checkpoint model packages remain after session deletion.

### Failure, Setup Failure, or Cancellation

1. Stop the training client.
2. Preserve the session record and completed checkpoints for investigation.
3. Re-raise the original error.

Cleanup is best effort, but cleanup failures must not mask the original error. The final stop must be synchronous so normal async cancellation cannot interrupt it and leave paid capacity running.

If the session is still neither `Stopped` nor deleted after the cookbook's cleanup, the template's cleanup check stops it and confirms `Stopped`. For a succeeded run it then deletes the session, since the final checkpoints are already saved, and confirms `ResourceNotFound`.
