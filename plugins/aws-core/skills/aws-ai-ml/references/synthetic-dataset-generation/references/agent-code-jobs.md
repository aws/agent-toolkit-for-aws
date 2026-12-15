# Caller-supplied code (CodeArtifacts jobs)

A plan or another reference that writes its own `generation.py` and `verifiers.py` (the caller) runs each job through the [synthetic-dataset-generation workflow](../overview.md) under this file. The Steps and Cells it names are the overview's.

## When this applies

The caller supplies the job's code instead of a spec, so every submission's `DatasetSpecification` is `CodeArtifacts`, never `SpecS3Uri`. The caller's approvals are the user's: each is a gate ⏸ the calling plan asks, or one its recorded go-ahead stands in for, never the agent's own decision. They replace these parts of the overview:

- **Step 0 to Step 2 dialogs:** no spec is authored, and the caller sets the Step 1 parameters. The thinking-capture probe, the training-volume minimum, the large-request confirmation, the Step 1b tabular preparation and the Step 2 notebook do not run.
- **Step 1c delivery mode:** script delivery, run by the agent without waiting (`WAIT = False`). Each job is collected later by re-attaching to its ARN (`DataPreparer.attach`). The Step 1c question and the Step 1d project offer are replaced by the caller's approval of the job ([Sample, gate, full](#sample-gate-full)). Notebook delivery has no validated workflow for caller-supplied code.
- **Pre-Cell-4 project context and Step 1e's MLflow resolution:** `PROJECT_ID` is the active SageMaker Project, or `None` without one, never asked. `MLFLOW_CONFIG` is the app Step 1e resolves and checks, an active project's usable `MlflowAppArn` first, else an app `manage-mlflow/references/app-discovery-workflow.md` finds, with the experiment and run names that step names. When no usable app is found (none, or the lookup failed), `MLFLOW_CONFIG` is `None`, nothing is asked, and the caller's next approval states that the jobs run untracked. This overrides Step 1e's question, because the caller's approval of its jobs covers the tracking choice.
- **Cell 6 refinement:** none. The caller changes its own code and launches a new job ([Reusing pinned code](#reusing-pinned-code)).

## The function contract

The service resolves both files into one namespace and calls three module-level functions:

- `prepare_batch(batch_size, generator_llm, input_data)`, once. It returns the auxiliary datastore every other call reads. `input_data` is a local path (§ *Input Data Arrives as a Path* of `references/execution-environment.md`). `generator_llm` is a live model client here, as it is in `generator`.
- `generator(auxiliary_datastore, generator_llm)` for sampling, or `generator(auxiliary_datastore, generator_llm, *, item_index: int)` for indexed mode. In indexed mode the keyword-only `item_index` makes the service dispatch one call per item, and `prepare_batch` sets `auxiliary_datastore["__sample_count__"]`.
- `verify_sample(sample_content, auxiliary_datastore)` for a deterministic verifier, or `verify_sample(sample_content, auxiliary_datastore, verifier_llm)` for an LLM-assisted one. Both forms return a 3-tuple `(passed, feedback, modified_sample)`, never a bare `bool`:
  - `passed`: `True` keeps the sample. `False` fails it, and the service delivers no row for it in `output/output_samples.jsonl`.
  - `feedback`: why the sample failed; it may be `""` on a pass.
  - `modified_sample`: on a pass, the sample as a JSON string (`json.dumps(s)`), because the service's display path calls `json.loads` on it. On a fail, `None`: no row is delivered, so the value is unused.

  `sample_content` arrives as a dict or as a JSON string. Parse it with `s = sample_content if isinstance(sample_content, dict) else json.loads(sample_content)` inside a `try` that catches `(TypeError, ValueError)`, and return `(False, "<reason>", None)` instead of raising when it does not parse.

The service runs indexed calls in parallel, and they share the datastore. Two of its methods are atomic across those calls: `setdefault(key, value)` keeps the first value written and returns it to every later call, and `atomic_increment(key)` updates a shared counter and returns its value before the increment (0 the first time), with an optional step (`atomic_increment(key, n)`). Never update a shared counter with a read and a write (`d[key] = d[key] + 1`): parallel calls lose updates.

Rules that hold for a local runner but not in the service:

- Joining paths with `os.path.join`: `os` imports in the service, but it is outside the documented allow-list of § *Allowed Modules* of `references/execution-environment.md`, so join paths with string operations.
- `sqlite3`: it is not in that allow-list, and the service refuses it.
- `modified_sample` on a fail: in the service the value is unused, so `None` is enough (above).

The allowed modules are in § *Allowed Modules* of `references/execution-environment.md`, the restricted builtins in § *Restricted Builtins* of `references/execution-environment.md`. What a delivered row keeps of the verifier's work is in [Outputs and collecting](#outputs-and-collecting).

## Indexed or sampling

Use indexed mode when the job writes one output per input item. `NumSamples` is the number of items `prepare_batch` dispatches, and in indexed mode `batch_size` equals it. The input may hold more lines than items, as when one item stands for several input lines. `prepare_batch` sets `__sample_count__` to `NumSamples`: any other count fails the job right after `prepare_batch`, with an `InternalServerError` failure reason and a `RuntimeError` in `_run_phase2_indexed` in the job log. Otherwise use sampling: `generator` picks its own item and `prepare_batch` does not set `__sample_count__`.

## Deterministic and LLM components

- **A zero-LLM job:** `generator` makes no model call, `verify_sample` takes 2 arguments, and the submission sends no `ModelConfig`. The job logs `No generation model configured` and a default model it never calls, and its `token_usage_report.json` shows 0 tokens.
- **An LLM job:** `generator` makes 1 to 3 `generator_llm` calls per sample, and `ModelConfig` names the generation model (`SampleGenerationModelConfig`). A verifier that judges the output calls `verifier_llm`: `SampleVerificationModelConfigs` then names one verification model, other than the generation model. The two roles have separate allow-lists (`references/supported-models.md`). A job takes one verification model (observed, liable to change). `CodeGenerationModelConfig` is left out, because only a spec submission takes it.
- **A mixed job:** an LLM job whose items need not all call a model. An item whose `generator` makes no `generator_llm` call and whose 3-argument `verify_sample` leaves `verifier_llm` unused completes like any other item, and its row is delivered byte for byte as a zero-LLM job delivers it. The job's `ModelConfig` serves the items that do call, and its `token_usage_report.json` counts only the calls made, with no per-item split (observed, liable to change).

## Upload

- The objects are named exactly `generation.py` and `verifiers.py` (§ *Code-artifacts mode (iteration)* of `references/api-reference.md`).
- Upload one self-contained module under both names, or two files in which no module-level name is bound two different ways, because both resolve into one namespace and the binding in `verifiers.py` wins (§ *The two genuine failure shapes* of `references/reading-synthetic-dataset-generation-job-logs.md`, the per-file check paragraph).
- The local files, not a spec, are the source of truth. Once they pass [Check before upload](#check-before-upload), bind them with `directory-management/scripts/run_log.py` (`write --bind`, § *Run Log* of `directory-management/overview.md`): `code=<file>` for one module uploaded under both names, `code_gen=<generation.py>` and `code_ver=<verifiers.py>` for two files. The binding entry is an `artifact` entry (`--status created`) at the job's step and iteration, unless the caller's run-log catalog names the step and entry that bind its code.
- Then upload exactly the bound files with `aws s3 cp <local file> <code-prefix>generation.py` (and `verifiers.py`), under a prefix no earlier job ran from. Every launch from the prefix, the first one included, follows [Reusing pinned code](#reusing-pinned-code).

## Launch, record and re-attach

- Write the script as a copy of `synthetic-dataset-generation/code_templates/code_artifacts_job.py`, one copy per job, with every placeholder filled from the table below. It submits a `DatasetSpecification` of `CodeArtifacts` (`GenerationCodeS3Uri`, `VerifiersCodeS3Uri`) under the exact `JOB_NAME`, handles CreateJob's refusals as the bullets below say, and prints the job's name and ARN, then with `WAIT` `True` its status and DataSet.

  | Placeholder | Value | Example |
  |---|---|---|
  | `[REGION]` | the run's region | `"us-west-2"` |
  | `[ROLE_ARN]` | the execution role | `"arn:aws:iam::111122223333:role/sdg-exec"` |
  | `[JOB_NAME]` | the job's name, holding its `attempt` (next bullet) | `"evalset-r3-a1"` |
  | `[DATASET_NAME]` | the DataSet it registers; `JOB_NAME` unless the caller names another | `"evalset-r3-a1"` |
  | `[CODE_S3_PREFIX]` | the prefix the bound files were uploaded under, ending in `/` | `"s3://bucket/run/code/v2/"` |
  | `[INPUT_DATA_S3_URI]` | the input prefix, quoted, when the job reads input; else `None` | `None` |
  | `[OUTPUT_S3_URI]` | the job's output prefix | `"s3://bucket/run/jobs/"` |
  | `[NUM_SAMPLES]` | the input item count for indexed code; the sample count for sampling code ([Indexed or sampling](#indexed-or-sampling)) | `120` |
  | `[GENERATION_MODEL]`, `[VERIFICATION_MODEL]` | the model ID, quoted, when `generator` or `verify_sample` calls a model; else `None` | `None` |
  | `[WAIT]` | `True` when the next step reads the job at once; else `False` | `True` |
  | `[ATTACH_JOB_ARN]` | `None`, or the ARN a `WAIT` `False` copy printed, to collect that job with `WAIT` `True` | `None` |
  | `[PROJECT_ID]` | the active SageMaker Project's ID, quoted; else `None` | `None` |
  | `[TAGS]` | a list of `Tag(key=..., value=...)` objects: the caller's own tags, `[]` for none | `[]` |

- Give each job an explicit `job_name` that holds its `attempt` (Step 2's *Record each job in the run log*, unless the caller's run-log catalog counts it another way), so that a rerun of the same launch reproduces the name and a resubmit, which counts `attempt` up, takes a new one. The template passes it to `preparer.generate(config, wait=False, job_name=JOB_NAME)`.
- **A zero-LLM job sends no `ModelConfig`.** When `generator` makes no model call ([Deterministic and LLM components](#deterministic-and-llm-components)), the submission omits `ModelConfig` entirely (the template does when both model placeholders are `None`); the service then logs `No generation model configured` and calls no model.
- botocore retries throttling of that call. A taken name raises a `botocore.exceptions.ClientError` with the code `ResourceInUse`: a job of that name exists, so the template attaches to it by its `JobArn` (the one `aws sagemaker describe-job --job-name <job_name> --job-category SyntheticDataGeneration --region <region>` returns) and never submits it again. A refusal at the job limit prints a `limit_exceeded` line and re-raises ([Limits](#limits)).
- Record each job as Step 2's *Record each job in the run log* says, with `spec` the code-artifacts prefix and `code_entry` the `id` of the entry that binds its code.
- A failed job is triaged with `references/reading-synthetic-dataset-generation-job-logs.md`. Rungs 2 and 3 of its remedy order (resubmit from the spec, fix the spec) do not apply, because there is no spec: the caller fixes its own code instead, as a new code version ([Reusing pinned code](#reusing-pinned-code)). Every resubmit, of the same code or of new code, is a new billed job under a new `job_name`, and goes through the same approval as the job it replaces.

## Sample, gate, full

Each job bills the account and Amazon Bedrock from launch and cannot be undone.

- Code that calls a model runs first as a sample job on a few items: for indexed code, an input file that holds only those items, with `NumSamples` their count ([Indexed or sampling](#indexed-or-sampling)); for sampling code, a small `NumSamples`. The caller approves the sample's code, parameters and cost before it is submitted ⏸.
- The caller's gate then shows the sample's rows and its token usage (`token_usage_report.json`, § *Signals you may act on* of `references/reading-synthetic-dataset-generation-job-logs.md`). The full job runs only after that gate approves it ⏸, from the sample's uploaded code ([Reusing pinned code](#reusing-pinned-code)).
- Zero-LLM code may skip the sample: then the caller's approval of the full job's code, parameters and cost comes before the full job is submitted ⏸.

## Reusing pinned code

A job launches from an uploaded prefix only when `run_log.py verify --project-dir <project-dir> --entry <id of the binding entry>` reports `match`: no bound file changed after it was bound, so the objects are the bound files. A later job reuses the objects on the same check. A changed file is a new code version: bind it in a new entry, upload it under a new prefix, and run a new sample first when it calls a model.

## Check before upload

Before every upload, run [lint_job_code.py](../../eval-dataset-construction/scripts/lint_job_code.py) with `--kind sdg` on the job's files (one module once, or `generation.py` and `verifiers.py` together). It checks the code against [The function contract](#the-function-contract): its signatures, and the allowed modules and restricted builtins it cites; `--help` lists its rules. A finding at error level blocks the upload. A code defect fails a billed job, because a `CodeArtifacts` job runs `phase2_only`,
with no self-repair (§ *Which mode ran, and which mode self-corrects* of `references/reading-synthetic-dataset-generation-job-logs.md`).

## Limits

The input files' count, size and formats are in § *Contextual data (CDG)* of `references/api-reference.md`, and the `NumSamples` range in § *Parameter constraints (enforced client-side by the dynamic Pydantic model)* of `references/api-reference.md`. These were measured on `CodeArtifacts` jobs; no API reports them, Service Quotas does not list the first, and they may change; check the account's current limits against [SageMaker AI quotas](https://docs.aws.amazon.com/sagemaker/latest/dg/regions-quotas.html):

- An account runs at most 3 SDG jobs at once. Beyond that, CreateJob refuses with `ResourceLimitExceeded` before it checks the job name. The refused call started no job, so its relaunch is not a resubmit: it keeps its `job_name` and `attempt` and runs under the same approval, when the caller's plan says.
- A job's Executing phase takes about 3 minutes, mostly fixed overhead. A validation failure (an input type the service does not accept, missing code objects) comes within seconds, a PDF or DOCX extraction failure in about 1.5 minutes, and staging 300 MB of input adds under a minute.
- A `prepare_batch` that reads about 300 MB of JSONL and keeps every parsed row completes, and rows up to 6 MB are delivered intact. `/proc` and `/sys` are refused, so the code cannot read its own memory use.

## Outputs and collecting

- `output/output_samples.jsonl`, under the job's output root, holds flat rows in index order, one per index that passed. A failed index, where `generator` raised or `verify_sample` returned `passed` False, has no row. The job lists it in `job_metadata/failed_indices.json`, which it writes only when an index fails, and still ends `Completed`, with SecondaryStatus `PartialGeneration` and `"warning": "partial_generation"` in `report.json`. That is the service's marker of a failed index, not the overview's *partial generation* of its *Post-completion record verification*, a count below 80% of `NumSamples`.
- A delivered row carries no field that `verify_sample` added to the sample it returned (observed in indexed mode, liable to change: the service strips them), so no step relies on a verifier's edits.
- Every row carries an id the code writes, the input item's id for indexed code. Collect rows by that id, never by position.
- Check that the output's line count plus the number of failed indices equals `NumSamples`.
- The job's log shows the mode and the count: `MODE 1: Customer-provided code`, `Detected generation_mode=indexed`, `Indexed mode: dispatching N items`, one `Indexed item k/N processed` line per item, and `Partial generation:` when an index failed.
- The job's DataSet is the versioned `DatasetArn` in the `JobConfigDocument` that `describe-job` returns. A later job with the same `DatasetName` adds a version to that DataSet, and a lookup by name returns the newest version, so never find a job's DataSet by its name.
- A `phase2_only` job writes no `generation_code/`: the code it ran is the uploaded prefix.
