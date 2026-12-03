# Data and Artifact Contracts

## SFT Input

Use validated conversational JSONL or a reviewed dataset source. Each example must contain `messages` or `conversations`, with ordered role/content objects.

The generated loop must:

- Tokenize with the tokenizer returned by the Training Session.
- Shift tokens into input and target sequences.
- Apply loss only to assistant response tokens.
- Skip examples with no trainable assistant tokens.
- Reject or deliberately truncate examples beyond the configured maximum length.
- Keep evaluation data separate from trained batches.

The SFT service datum contains one encoded-text `modelInput.chunks` entry plus `lossFnInputs.target_tokens` (`int64`) and `lossFnInputs.weights` (`float32`) tensors. The canonical SFT template builds these datums itself with the session tokenizer's own chat template and trains only on the final assistant reply, because the pinned cookbook's built-in SFT loader always renders the Qwen3 chat layout. A tokenizer without a chat template, or one whose rendered reply does not extend the rendered prompt, blocks the run.

## Custom RL Input

The prompt dataset must be JSONL or Parquet with a documented schema. The canonical custom environment expects each row to identify the prompt/task and the information required to calculate a reward.

Each rollout transition records:

- Observation tokens.
- Action tokens.
- Behavior-policy log probabilities.
- Reward.
- Terminal state.
- Environment type.
- Calculated advantage.
- Sampler policy version.

RL training datums add `logprobs` and `advantages` tensors to the SFT datum shape. Prompt positions have zero training weight; sampled action positions carry the configured weight.

## Custom Environment Contract

Each environment instance is stateful and must be created fresh for each concurrent rollout. It implements:

```python
def assign_problem(self, *args, **kwargs) -> None: ...
def reset(self, seed=None) -> tuple[str, dict]: ...
def step(self, action: str) -> tuple[str, float, bool, bool, dict]: ...
```

For async tools or graders, use the cookbook's supported async environment path. Never call an untrusted tool or execute generated code without an explicitly approved sandbox boundary.

## Persisted Run Folder

Every run folder contains:

- `config.json` — resolved inputs, hyperparameters, dependency revisions, and run provenance.
- `metrics.jsonl` — one record per completed training step.
- `checkpoints.jsonl` — append-only checkpoint records. A resumed run's file starts with the source checkpoint record (`resumed_from` names the source session).
- `training.log` — status, progress, warnings, and service failure reason.
- `resume_provenance.json` — in a resumed run only: the source session, state checkpoint and step.
- `cleanup.json` — canonical final lifecycle evidence containing `verified`, `training_session_name`, `action` (`deleted` after success or `stopped` after failure), and the canonical concrete outcome (`Deleted` or `Stopped`). If this evidence is missing, invalid, mismatched, or contains another outcome, the project manifest records `SucceededCleanupUnverified` or `FailedCleanupUnverified` rather than claiming cleanup completed. A failed resume keeps this evidence; retry under a distinct new session name.
- Optional validation examples or rollout traces when enabled. These files contain user prompts and model responses; keep recording disabled by default, review the data classification before enabling it, and store the run folder with appropriate access controls.

### Checkpoint records

Each record in `checkpoints.jsonl` holds:

- `name` and `step`, plus optional loop cursor fields. Steps and cursors are non-boolean, non-negative integers; zero is valid.
- `state_path` (the state checkpoint) and, when one was saved, `sampler_path` (the weight snapshot). Artifact paths are non-empty strings. State-only rolling checkpoints omit `sampler_path`.
- Optional `status`, `optimizer_state_saved` and `final`. The pinned cookbook appends a record only after each save returns its model-package ARN, and writes no `status`.

A record is resumable SFT state when it has a non-empty `state_path` and a non-negative `step`, a `status` of `Completed` or `Succeeded` if it has one, and no `optimizer_state_saved: false`. Without a batch cursor, the next batch is `step + 1`, the position the pinned cookbook resumes from.

Every resumable run, a resumed run included, writes `config.json` with its session name, account, Region, execution role and base-model Hub content ARN. Its final checkpoint records the cursor after continuation, not the source cursor.

A correct future custom RL resume must also persist the dataset cursor, rollout-group cursor, sampler version and random seeds. The canonical custom RL template saves none of these, so custom RL resume has no validated workflow.

### Manifest status

After the cookbook's teardown, the new-run templates confirm with `DescribeTrainingSession` that the session is deleted (success) or stopped (failure), and write the result to `cleanup.json`.

| Status | Meaning |
|---|---|
| `Succeeded` | The last checkpoint record has `final: true`, a state checkpoint, a weight snapshot and a step, and `cleanup.json` verifies the deletion. |
| `SucceededCleanupUnverified` | The run succeeded, but `cleanup.json` is missing, invalid or mismatched. |
| `SucceededManifestIncomplete` | The paid run returned successfully, but the final checkpoint evidence is missing or corrupt. The available data and error are persisted before the validation error surfaces, so the run stays discoverable. Combined with `CleanupUnverified` when that also applies. |
| `FailedCleanupUnverified` | The run failed, and the stop is not verified. |

## Manifest and Provenance

The project-level `manifests/training-session-<name>.json` is stored outside the run folder. It records the session name, Region, status, run-folder path, and final state checkpoint and weight snapshot ARNs.

The generated project must make it possible to identify the real service resources without parsing console text. At minimum, persist:

- Training session name.
- Region.
- Base-model Hub content ARN.
- Model-package-group ARN.
- S3 output path.
- State checkpoint and weight snapshot (`sampler_path`) ARNs.
- Last completed step.
- Whether success cleanup deleted the session or failure cleanup stopped it.
