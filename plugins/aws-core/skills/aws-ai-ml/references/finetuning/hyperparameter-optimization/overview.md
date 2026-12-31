# Hyperparameter Optimization

Searches for better fine-tuning hyperparameters. Each trial is one serverless
fine-tune plus one evaluation of its model package, whose score is the objective; a
Bayesian searcher proposes each candidate from results so far. The sweep runs as a
SageMaker Processing job, started through the SDK's `HyperparameterOptimizer`
(`sagemaker.train.hyperparameter_optimization`): launch it once, check on it only
when the user asks. This reference **continues the finetuning flow** (technique,
base model and dataset settled).

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Tuning fine-tunes that do not run as serverless model customization jobs
- Searching ranges or hyperparameters other than the technique's default search
  space in `references/search_space_defaults.md`
- Optimizing several metrics at once, or a pass/fail gate, instead of one metric

Give that guidance outside this sweep's scripts; do not edit or bypass them to cover
these cases.

## Workflow

### 0. Check that this flow fits

Use it when the user wants to know *which* values to use: "optimize hyperparameters" or "find the best learning rate" without listing candidate values or saying how many to try. A "grid search" request that gives no values also comes here. The sweep takes no values from the user. Trials the user fixes, each scored and the best picked, are a pipeline sweep, even when the user calls it a grid search, as `../../pipelines/references/wiring.md` § Deciding to compose defines it. Route them to `../../pipelines/overview.md`. Do not write an interactive trainer and evaluator script for them. If the user lists values or holds some fixed but does not want each trial scored and the best picked, say the sweep searches only its own space, and offer the sweep as it is or `finetuning` with their values. If they already know the values, load `finetuning` and pass them as overrides.

It searches serverless fine-tunes over the technique's default search space
(`references/search_space_defaults.md`); for anything listed in Out of Scope,
follow that section. For requests outside the sweep, load the skill that owns them:

- Comparing the winner against the untuned base model: `model-evaluation`.
- Deploying the winning model: `model-deployment`.

#### Prerequisites

Everything in `finetuning/overview.md` "Prerequisites", plus:

1. SDK setup preflight exits zero. Carry its Region into `sweep_target.json` (Step 3a).
2. The user has named the account and an execution role with the permissions in 3d;
   do not assume the ambient credentials.
3. The objective is settled (Step 1a).
4. The user has agreed to spend on a multi-trial sweep (Step 1b).
5. Run finetuning's step 1.2.1 for the base model and technique (`SFT`, `DPO`,
   `RLVR`, or `RLAIF` for both `rlaif_*`; training type `"LORA"`). No recipe for
   the technique: go back to `model-selection`. Any other error: stop and report
   it. A tuned knob (`references/search_space_defaults.md`) missing from the
   result, other than `lora_rank` on a Nova model, which the sweep drops: stop and
   tell the user; do not omit it.

### 1. Settle the objective, then confirm the cost

Two conversations, in this order: what the sweep optimizes, then what it costs.
They lead to a single pause at the end, where the user confirms the objective and
agrees to pay for the sweep together — choosing an objective is not yet agreeing to
spend on it, and both are settled before anything is generated.

#### 1a. What the sweep optimizes

The objective is fixed for the whole sweep; do not silently accept the default.

`ft_loss` reads a metric the fine-tune logs, which differs by the model's trainer
(`references/metric_sources.md`). Only some models report a held-out loss; for SFT
on a verl-trained model (the Nemotron models, for example) or a Nova model it is
the training loss, which favours longer runs, so say so and offer `eval_score`. The
sweep refuses `ft_loss` at start-up for Nova DPO.

**Does the project already declare what it grades on?** If
`specs/evaluation_criteria_v*.json` exists (from `eval-criteria`), load it through
Step A of `model-evaluation/references/eval-criteria-input.md`, not by reading the
JSON (the authoritative copy is in Hub), and pre-fill:

| From the criteria | Pre-fills |
| --- | --- |
| its versioned Hub ARN | `evaluation.evaluation_criteria` |
| metric names its pass conditions and aggregations reference | `evaluation.objective_metric`, except for a built-in judge, which ranks on `<task>_mean` (`references/metric_sources.md` § *Finding the number*) |
| the metric's aggregation `Direction`, or the comparison (`accuracy_mean >= 0.85`: higher is better) | a **proposed** `evaluation.maximize` |

Confirm each pre-fill. Three things never come from the bar:

- **How much of the evaluation to run.** A criteria never sets how many rows each
  evaluation scores, which decides whether an evaluation outcosts the fine-tune. Always ask.
- **The direction for a criteria without pass conditions.** Read the scorer's
  `OutputMetrics` `Direction` when it declares one; otherwise an error score is minimized.
  Propose; do not assume.
- **Which metric, when the gate covers several.** A searcher cannot optimize
  `accuracy_mean >= 0.85 && critical_miss_rate <= 0.015`. Ask.

If the user picks a metric the bar omits, say so once and take their answer.

**The criteria decides what is scored.** Every trial's evaluation runs one registered
evaluation criteria, and its versioned Hub ARN goes in `evaluation.evaluation_criteria`.
No criteria yet? Create and register one with
[eval-criteria](../../eval-criteria/overview.md) first (registration is its Step 6): an
`eval_score` sweep cannot run without one. It must be registered in the sweep's own
account; an
`ft_loss` sweep has neither limit. Then ask in this order:

- **The dataset.** `evaluation.dataset` is the S3 dataset every evaluation scores, as
  in [model-evaluation](../../model-evaluation/overview.md).
- **How much of it.** Every trial pays for a full evaluation.
  `evaluation.sampling_config` caps the rows scored per evaluation (`{"MaxRecords": <1 to 50>}`); left
  out, the whole dataset is scored. For what to tell the user instead of a figure, see
  `references/metric_sources.md` § *What one evaluation costs*.
- **The judge.** Only for a criteria whose evaluator is a built-in judge (`Builtin.*`):
  `evaluation.judge_model`.
- **Which metric, and which way is better.** `evaluation.objective_metric` names it
  exactly as it appears in the evaluation's scores; when several tasks report the same
  name, use the `<task>_<metric>` form. `evaluation.maximize` is required because
  **nothing in the API says which way is better**: maximizing `Harmfulness` would search
  for the worst model.

Carry the settled objective into 1b; the single Step 1 pause comes after its cost.

#### 1b. What it will cost

Tell the user, in plain terms:

- **How many trials** (`budget.n_trials`, default 15), how
  many at once (`budget.max_concurrent_trials`, default 3), and jobs per trial: two
  in `eval_score` mode, one in `ft_loss`. If the user set a time limit for the run,
  choose `n_trials` and `max_concurrent_trials` so the sweep fits it, from the
  wall-clock duration of a fine-tune and an evaluation already recorded
  in the project's run log for this data when there is one, and show that duration
  arithmetic in place of the defaults. Concurrency changes how soon the sweep
  finishes, not what each trial costs. The default of 3 finishes about three times
  sooner than one at a time while each new candidate still misses at most two
  running scores, and every trial in flight holds its own fine-tune or evaluation
  job against the account's quotas. If the user asks for more than 3 at once, say
  that it finishes sooner at the same cost, but each new trial is picked without
  the scores of the ones still running, so the search learns less per trial.
- **What is searched**, from `references/search_space_defaults.md`. A winner at a
  range edge is worth a second sweep with the range widened. `max_epochs` runs 1
  to 10, so one trial can cost up to about 10x another.
- **The objective and its cost per trial.** Name the criteria, the metric, and how
  many rows each evaluation scores. Give magnitudes, not token counts
  (`references/metric_sources.md`); the sweep logs a measured projection after the
  first trial.
- **What failures cost.** A failed trial is retried up to
  `budget.max_retries_per_trial` times (default 2), and **every retry is billed**.
  The sweep caps all attempts, retries, failures and early stops included, at
  `n_trials * (1 + max_retries_per_trial)` (45 with the defaults), counted over
  the whole sweep, relaunches included. The cap cannot be set. A trial stopped
  early counts toward `n_trials`, so fewer than `n_trials` trials may score. A
  trial out of retries halts the sweep.
- **The orchestration job.** One `ml.m5.large` Processing job runs for the life
  of the sweep, billed on top of the trials. Its runtime is capped at 5 days. The
  SDK fixes both; neither can be set. If the launch fails with
  `ResourceLimitExceeded`, the account's Processing-job runtime quota is below 5
  days; the user must raise it before the sweep can run.
- **Where models go:** a model package group created for this sweep
  (`hpo-<sweep_id>`), one version per trial.

Confirm the objective settled in 1a and this cost together before generating anything.

⏸ Wait for the user.

### 2. Set up the project directory

Identify it from context. If unclear, ask; if none exists, load the
**directory-management** reference.

### 3. Copy the code

First, in the `sdk-getting-started` environment, try the released SDK:

```bash
python -m pip install 'sagemaker==3.31.0' -q
```

- **It installs.** The job installs the same SDK versions from PyPI. Copy no wheels:
  run the copy block below without its last line, so `<project-dir>/scripts/wheels/`
  is empty.
- **pip finds no `sagemaker==3.31.0`** (`No matching distribution found`). Keep the
  installed SDK, and run the whole copy block below, wheels included.
- **pip finds no `sagemaker==3.31.0` and `../../sdk-getting-started/beta-artifacts/`
  holds no wheels.** STOP. Tell the user the sweep needs SageMaker Python SDK 3.31.0
  or newer.
- **Any other pip failure.** Follow *If install fails* in
  `../../sdk-getting-started/references/sagemaker-python-sdk-setup.md`.

Read `../../code_output_guide.md`, then copy these files from this skill's `scripts/` and `code_templates/`,
and the wheels from `sdk-getting-started/beta-artifacts/`,
into `<project-dir>/scripts/`. None of them is edited, except `JOB_NAME` in
`sweep_status.py` (Step 6); every setting comes from `<project-dir>/sweep_config.json`
and `<project-dir>/sweep_target.json` (Step 3a). They keep their names, because the
launcher and status import `check_sweep_config.py` by name. The sweep itself is SDK
code that the launcher hands to the job.

| File | Role |
|------|------|
| `scripts/check_sweep_config.py` | checks both sweep files, offline then with `validate()`, and prints the hash to approve; holds the hash and target rules the other two import |
| `code_templates/sweep_launcher.py` | holds the launch gate; loads the config and calls `optimize()` |
| `code_templates/sweep_status.py` | one-shot status report |
| `wheels/*.whl` | the SageMaker Python SDK wheels the job installs, passed as `optimize(sdk_wheels=...)`; empty when 3.31.0 came from PyPI |

**Copy with `cp`; do not open the files** (no edits except `JOB_NAME`). Overwrite existing copies so
all of them come from the same skill version. `<this-reference-dir>` is the
absolute path of the directory holding this file:

```bash
mkdir -p "<project-dir>/scripts/wheels" && cd "<this-reference-dir>"
cp -f scripts/check_sweep_config.py code_templates/sweep_launcher.py \
  code_templates/sweep_status.py "<project-dir>/scripts/"
rm -f "<project-dir>/scripts/wheels/"*.whl
cp -f ../../sdk-getting-started/beta-artifacts/*.whl "<project-dir>/scripts/wheels/"
```

Copy every wheel in `beta-artifacts/`: they are one SDK build and are installed
together. The `rm` keeps wheels from an older skill version out of the job.

The launcher derives every local path from where `check_sweep_config.py` sits: the
project is the parent of `scripts/`, and the wheels are `scripts/wheels/`. Nothing
points at another directory.

The launcher, status and check run with the Python of the `sdk-getting-started`
environment, because they import the SageMaker Python SDK.

### 3a. Write `sweep_config.json` and `sweep_target.json`

Write both files in `<project-dir>/` with your file write tool, from the values
settled in Steps 1a and 1b. With `launch_approval.json` (Step 4) they are the only
files the agent writes for the sweep.

`sweep_config.json` holds the arguments of `HyperparameterOptimizer`, under the same
names, in the shape `HyperparameterOptimizer.from_config_file()` reads. An SFT sweep
scored by a registered criteria:

```json
{
  "project_name": "custsupport",
  "base_job_name": "custsupport-sft",
  "account_id": "123456789012",
  "role": "arn:aws:iam::123456789012:role/SageMakerExecutionRole",
  "mlflow_resource_arn": "arn:aws:sagemaker:us-west-2:123456789012:mlflow-app/app-A1B2C3D4E5F6",
  "tags": [],
  "finetune": {
    "technique": "sft",
    "model": "meta-textgeneration-llama-3-2-1b-instruct",
    "training_dataset": "s3://my-sagemaker-bucket/datasets/train.jsonl",
    "s3_output_path": "s3://my-sagemaker-bucket/hpo-finetune/",
    "accept_eula": true
  },
  "evaluation": {
    "evaluation_criteria": "arn:aws:sagemaker:us-west-2:123456789012:hub-content/<hub-name>/JsonDoc/custsupport-bar/1.0.0",
    "dataset": "s3://my-sagemaker-bucket/datasets/eval.jsonl",
    "s3_output_path": "s3://my-sagemaker-bucket/hpo-eval/",
    "sampling_config": {"MaxRecords": 50},
    "objective_metric": "exact_match",
    "maximize": true
  },
  "budget": {"n_trials": 15, "max_concurrent_trials": 3, "max_retries_per_trial": 2}
}
```

`sweep_target.json` says where the sweep runs. The config has no key for it:

```json
{"region": "us-west-2"}
```

**Where each value comes from:**

| Field | Value |
|-------|-------|
| `sweep_target.json` `region` | the Region `sdk-getting-started` Step 2 found |
| `account_id` | the 12-digit account the jobs run in, from the user. Always write it: left out, the SDK takes the caller's account, and the job's account check then guards nothing |
| `role` | the execution role ARN (Step 3d). Always write it: left out, the SDK takes the caller's own identity, which is often not a SageMaker execution role |
| `project_name` | names the sweep's S3 prefix; one S3 key segment, no `/` or `..` |
| `base_job_name` | short legible label, e.g. `custsupport-sft`; the sweep id is minted from it, need not be unique. Left out, `project_name` |
| `project_id` | the active SageMaker `ProjectId` (set earlier in the session by `CreateProject` / `DescribeProject`, or from the `PLAN.md` header). Set it whenever one is active, so the sweep tags its jobs `sagemaker:project-id` and Lineage associates them (`projects/references/resource-association.md`). Leave it out only when no project is active |
| `tags` | the tags to add to every job the sweep creates (the sweep job, each trial's fine-tune and evaluation, and the model package group), as `[{"Key": ..., "Value": ...}]`. Put every tag here that you would add to a resource you create yourself, and any the user asks for. Each key once, and none the sweep sets itself (`hpo:sweep-id`, `hpo:trial-index`, `sagemaker:hpo-sweep-label`, `sagemaker:project-id`) |
| `mlflow_resource_arn` | an `mlflow-app` ARN that every trial's fine-tune and evaluation logs to. Always write it, for `eval_score` and `ft_loss` alike: fill it as [model-evaluation](../../model-evaluation/overview.md)'s `[MLFLOW_APP_ARN]` row says. Left out, `optimize()` would reuse the account's default app or create one |
| `mlflow_experiment_name` | optional; left out, `project_name` |
| `finetune.technique` | `sft`, `dpo`, `rlvr`, `rlaif_builtin`, or `rlaif_custom_prompt` |
| `finetune.model` | exact SageMaker Hub model name from `model-selection` |
| `finetune.training_dataset` | registered DataSet ARN, or an S3 URI |
| `finetune.s3_output_path` | fine-tune output, e.g. `s3://bucket/hpo-finetune/` |
| `finetune.model_package_group` | leave it out so the sweep creates `hpo-<sweep_id>`. Do not reuse the finetuning flow's group, which would gain a version per trial |
| `finetune.accept_eula` | `true` only after the user accepts the base model's license terms in the conversation, else leave it out (`false` is refused). `eval_score`: ask for every base model, open or gated, because every evaluation job declares the license accepted; show the terms as [model-evaluation](../../model-evaluation/overview.md)'s *Confirming the model's license* says. `ft_loss`: only a gated base model (`model_access` is `gated` in the `get_model_details.py` output, model-selection Step 4a) needs it: follow the finetuning reference's Step 4 EULA flow |
| `evaluation` | `eval_score` only; leave the whole block out for `ft_loss` (Step 1a). Required: `evaluation_criteria` (the criteria's versioned Hub ARN, `.../JsonDoc/<name>/<version>`, in the sweep's account), `dataset` and `s3_output_path` (S3 URIs of the evaluation data and the evaluation output), `objective_metric` (a metric name from the evaluation's scores, Step 1a), `maximize`. Optional: `sampling_config` (`{"MaxRecords": <1 to 50>}`; absent scores the whole dataset), `judge_model` (only for a criteria with a built-in judge), `role` (the role the evaluation jobs run as; absent means the top-level `role`) |
| `budget` | Whole numbers: `n_trials` (at least 1, default 15), `max_concurrent_trials` (1 to 8, default 3), `max_retries_per_trial` (0 or more, default 2), from Step 1b. There is no other budget field |

**Reward fields by technique.** "Absent" means left out; any other value, `""`
included, is refused.

| Technique | `finetune.custom_reward_function` | `finetune.reward_model_id` | `finetune.reward_prompt` |
|-----------|-----------------------------------|----------------------------|--------------------------|
| `sft`, `dpo` | absent | absent | absent |
| `rlvr` | required: Hub Evaluator ARN, `arn:aws:sagemaker:<region>:<account>:...`; if none, create one with the finetuning reference's RLVR flow | absent | absent |
| `rlaif_builtin` | absent | required: the Bedrock judge model id | required: `summarize`, `faithfulness`, `cot` or `evaluate` (any case, optional `Builtin.` prefix) |
| `rlaif_custom_prompt` | absent | required: the Bedrock judge model id | required: ARN of a reward prompt registered through the finetuning reference's RLAIF custom-prompt flow (`finetuning/references/rlaif_guide.md`) |

Also refused: unknown keys at any level, duplicate keys, and any `[UPPER_SNAKE]`
placeholder left in a string. The sweep sets the evaluated model (the base model
plus the trial's model package) and its own tags itself, so they have no key; other
tags go in `tags`. The search space, early stopping, the attempt cap and the sweep
job's instance and runtime are not fields.

### 3b. Check it

```bash
python <project-dir>/scripts/check_sweep_config.py <project-dir>
```

It submits nothing and creates nothing. It first checks `sweep_target.json` and
builds the optimizer from `sweep_config.json` offline, then runs
`HyperparameterOptimizer.validate()`, which makes read-only AWS calls with the
default credentials: the account, the role, the MLflow app, the model lookup, and
the EULA and reward checks. Exit 0 prints `OK sha256=<hex>`; the hash covers both
files. Exit 1 lists every problem in the first stage that fails; fix them and re-run
until it exits 0. Exit 2
is a usage error, a missing file, or invalid JSON.

### 3c. Every job says which sweep it belongs to

Trial jobs are named `hpo-<sweep-id>-tNN-<timestamp>` and tagged `hpo:sweep-id` and
`hpo:trial-index`; resume finds a trial's job by that prefix. The sweep's own
Processing job is named `hpo-sweep-<sweep-id>-<timestamp>`, with a long label
shortened but never the random part, and tagged `hpo:sweep-id` too. `optimize()`
mints `<base_job_name>-<8 random characters>` on first launch, writes it to the
`sweep_id` pointer in S3 before submitting anything, and reads it back on every
relaunch.
**Never ask the user for a sweep id or set one in config**, and never delete the
pointer: either silently starts a fresh sweep that pays for every trial again.

### Where the sweep writes

The job syncs its manifests to S3 every minute and at exit:

```
s3://<default-bucket>/<project_name>/tuning/
├── hpo/    sweep_id (resume pointer), sweep_<id>.jsonl (THE manifest),
│           sweep_<id>_config.json (launch settings), trials/tNN.json (derived)
└── hpo-jobs/                   the code and approved config each launch uploaded
```

Only `sweep_<id>.jsonl` is authoritative. `sweep_status.py` ranks every scored trial,
best first, each with its hyperparameters and model package ARN.

### 3d. Execution role

The Processing job and every trial run as `role`; SageMaker renews its
credentials. It must trust `sagemaker.amazonaws.com` and allow at least:

- **S3:** read and write on `tuning/hpo/` (the job syncs the manifests); read on
  `tuning/hpo-jobs/` (the job's code input); read and write on
  `finetune.s3_output_path` (the fine-tunes) and `evaluation.s3_output_path`
  (the evaluations write it, the sweep lists and reads it); read on the training
  dataset (the fine-tunes).
- **Fine-tunes** (each trial, early stops, and the sweep's model package group):
  create, describe, list and stop training jobs; add tags; create model package
  groups and register model packages.
- **Evaluations**: `sagemaker:CreateJob`, `sagemaker:DescribeJob`,
  `sagemaker:StopJob` and `sagemaker:AddTags`, plus `iam:PassRole` on the
  evaluation role (`evaluation.role`, else `role`). That role also needs what a
  fine-tuned model package candidate needs:
  [model-evaluation](../../model-evaluation/overview.md) § *Execution role permissions*, its *MLflow app* bullet applying to `mlflow_resource_arn`.
- **Logs:** write its own job logs, plus `logs:DescribeLogStreams` and
  `logs:GetLogEvents` (for `ft_loss`).
- **MLflow**: read the training runs' metrics (early stopping, always on).
- **Lineage**: `sagemaker:AddAssociation`, `sagemaker:CreateAction`,
  `sagemaker:DescribeAction`.
- **`iam:PassRole`** on itself, scoped to `sagemaker.amazonaws.com`, because each
  fine-tune and evaluation the sweep starts runs as this role.

The user's own credentials must make the read-only calls `validate()` makes (Step
3b); create, describe, list and tag Processing jobs, pass the role, and write the
default bucket's sweep prefixes (`sweep_launcher.py`); describe and list Processing
jobs and read those prefixes (`sweep_status.py`); and stop Processing jobs (Step 7).

### 3e. Notebook mode and script mode

Only `sweep_launcher.py` and `sweep_status.py` follow the mode;
`check_sweep_config.py` stays `.py`. In script mode the copied files run with
`python`. In notebook mode each `# Cell N:` marker starts a cell, and
the notebook runs in a kernel of the `sdk-getting-started` environment
(`finetuning/overview.md`) with `<project-dir>/scripts/`
as its working directory so `import check_sweep_config` finds the copy there. Ask
once, per `../../code_output_guide.md`.

### 4. The launch approval

Nothing is billed unless `<project-dir>/launch_approval.json` names the SHA-256 that
Step 3b printed for the exact `sweep_config.json` and `sweep_target.json` bytes the
launcher reads.

1. Show the user the Step 1b cost summary for the values in the checked config, the
   Region from `sweep_target.json`, and the `sha256` from the Step 3b
   `OK` line.
2. **Write the approval only after the user explicitly confirms, in this
   conversation, that they want the sweep to run and to spend.** Approval of the
   plan, the fine-tune or the evaluation is not approval to spend.
3. Write `<project-dir>/launch_approval.json` with your file write tool:

   ```json
   {"config_sha256": "<the 64 lower-case hex characters from the OK line>"}
   ```

   The launcher reads only `config_sha256` and refuses unless it equals the hash of
   both files as they are now. Approvals do not expire.

**Any edit to `sweep_config.json` or `sweep_target.json`, whitespace included,
cancels the approval.** That includes raising `budget.n_trials` to extend a sweep:
re-run Step 3b, show the new cost, get a new yes, and write the new hash. If the
user declines, write no approval and tell them the files are ready but the launcher
will refuse to submit until it exists.

### 5. Launch it

```bash
python <project-dir>/scripts/sweep_launcher.py
```

After the user approves the launch in Step 4, the agent runs it once. If the user
prefers to run it themselves, give them the command instead. It reads and hashes
both files, checks the approval and the Region, calls
`set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)`, and loads the config in the
same cell, so an edit made afterwards cannot reach the job. It then calls
`optimize()`, which runs
every `validate()` check again, refuses with `SweepAlreadyRunning` while another
sweep job on the same prefix is running or stopping, and otherwise starts the job
and returns at once with the job name. Tell the user the job name and that they can
ask for status any time.

Before any trial, the sweep applies one value per knob (range middle, integer low
end, first choice) to a throwaway trainer. It fails the job if a knob is not
settable, that value is rejected, or it is ignored (the `overrides=` trap in
`references/search_space_defaults.md`). Other rejected values fail only their trial.

### 6. Status, on demand only

Each time the user asks how the sweep is doing, run
`python <project-dir>/scripts/sweep_status.py` one time and answer from its output:
job state, scored, running and failed trials, the scored trials ranked best first, and data
freshness. It reads S3; there is no local manifest, and it needs no approval.
`JOB_NAME` is the only line in it that is ever edited: `None` reports the project's
newest sweep job; set a job name to report on another one.

For one fine-tune: `aws sagemaker describe-training-job --training-job-name NAME --region <region>`, with the Region from `sweep_target.json`.

### 7. When a trial fails

A failed trial is retried with the same candidate up to
`budget.max_retries_per_trial` times; the allowance resets on each launch, so a
relaunch can spend that many retries again. After that, no new trials start,
running ones finish and are recorded, and the job ends Failed. The sweep also stops
at the attempt cap (`n_trials * (1 + max_retries_per_trial)`, counted across
launches) or when too many attempts in a row fail to score.

`sweep_status.py` prints each failed trial's reason (the job's `FailureReason` is
generic). The full halt message ends the job's CloudWatch log
(`/aws/sagemaker/ProcessingJobs`, stream `<job-name>/...`).

Tell the user which trial failed and why, how many scored trials are preserved and
where, and that relaunching `sweep_launcher.py` resumes from the same manifests. An
evaluation can fail at model load for reasons unrelated to the candidate; then a
relaunch is the whole fix.

To stop early after confirmation: `aws sagemaker stop-processing-job --processing-job-name NAME --region <region>`. The sweep stops its in-flight trials; a relaunch adopts any it could not stop.

**Never delete the manifest** unless the user wants a fresh sweep: it is the only
record pairing each fine-tune with its evaluation. Full policy:
`references/resume_and_failure.md`.

#### 7a. Resume a sweep

When the user asks to resume, retry or continue a sweep, including in a new session:

1. Run `sweep_status.py` once. If the job is still running, there is nothing to
   resume (the launcher would refuse with `SweepAlreadyRunning`). If it finished,
   report per Step 8 instead of relaunching.
2. If the cause was permanent (permission, model ID, quota), have the user fix it
   first; a relaunch alone fails the same way.
3. Re-run the existing `<project-dir>/scripts/sweep_launcher.py` with
   `sweep_config.json` and `sweep_target.json` unchanged. Do not copy or regenerate
   files. The existing `launch_approval.json` still matches, so a relaunch of the
   unchanged files needs no new confirmation. A relaunch can stop at once if the
   attempt cap is already spent, because the cap counts across launches. Report the
   new job name and end the turn, as in Step 5.

To extend, raise `budget.n_trials`; the attempt cap rises with it. That edit
cancels the approval: get a new one per Step 4 before relaunching.

The resume refuses with `SweepConfigChanged` if any of the 18 frozen keys differs from
the launch that started the sweep:

| Frozen key | Config field |
|------------|--------------|
| `technique` | `finetune.technique` |
| `base_model` | `finetune.model` |
| `recipe_family` | derived from the base model's recipe |
| `training_dataset` | `finetune.training_dataset` |
| `search_space` | derived from `finetune.technique` |
| `objective_source` | `eval_score` with an `evaluation` block, else `ft_loss` |
| `eval_criteria` | `evaluation.evaluation_criteria` |
| `eval_dataset` | `evaluation.dataset` |
| `eval_judge_model` | `evaluation.judge_model` |
| `eval_s3_output_path` | `evaluation.s3_output_path` |
| `eval_role_arn` | `evaluation.role`, else the top-level `role` |
| `eval_options` | `evaluation.sampling_config`, with any other evaluator option set in the `evaluation` block, compared as one value |
| `eval_objective_metric` | `evaluation.objective_metric` |
| `maximize` | `evaluation.maximize`; under `ft_loss`, the scorer's direction (minimized for a loss, maximized for a reward) |
| `custom_reward_function` | `finetune.custom_reward_function` |
| `reward_model_id` | `finetune.reward_model_id` |
| `reward_prompt` | `finetune.reward_prompt`; for `rlaif_builtin`, by preset name, so `Builtin.COT` and `cot` match |
| `model_package_group_name` | `finetune.model_package_group` |

Changing `project_name` silently starts a fresh sweep under a new prefix. To search
different settings, start a fresh sweep under a new `project_name`.

### 8. Report the result

When the sweep has finished, report from `sweep_status.py` and the end of the job's
log (full report: per-trial table, tokens, projection):

- the **ranked trials**: every scored trial, best first, with its hyperparameters,
  objective, and model package ARN;
- **every attempt**, including failed, retried and pruned ones (they cost money);
- **spend against the first-trial projection**;
- **per-trial curves** in MLflow via each fine-tune job, following
  `finetuning/scripts/mlflow_reference.py`.

Before recommending the winner, check whether the objective moved across trials
(flat means the sweep found nothing) and whether the winner sits at a range boundary
(see `references/search_space_defaults.md`).

## References

- `references/search_space_defaults.md`: tuned hyperparameters per technique, ranges, and fixed values
- `references/metric_sources.md`: where the objective is read from; bad score vs broken one
- `references/resume_and_failure.md`: failure and retry policy, resume semantics
