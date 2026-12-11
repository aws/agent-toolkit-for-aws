> **Fine-tune and then evaluate or score?** Read `../pipelines/overview.md` before writing any code: the two run as one pipeline (§ *Fine-Tune and Evaluate Run as One Pipeline* below). Do not write a standalone train-then-evaluate script from this reference's templates.

# Prerequisites

Before starting this workflow, verify:

1. A `use_case_spec.md` file exists
   - If missing: Load the `use-case-specification` reference first, then resume
   - DON'T EVER offer to create a use case spec without loading the use-case-specification reference.

2. A fine-tuning technique (SFT, DPO, RLVR, RLAIF, or CPT/RFT (for Nova)) and base model have already been selected
   - If missing: Load the `model-selection` and/or `finetuning-technique` references to collect what's missing, then resume
   - Don't make recommendations on the spot. You MUST load the appropriate reference.

3. A base model name available on SageMakerHub has been identified
   - If missing: Load the `model-selection` reference to get it
   - **Important:** Only use the model name that `model-selection` retrieves, as it may differ from other commonly used names for the same model

4. The SDK environment has been verified (SDK version, region, execution role)
   - If not done: Load the `sdk-getting-started` reference first, then resume

5. A prepared compute config exists, and its `path` is set (serverless or serverful)
   - It is `compute_choice` from `references/compute-selection.md`, with `path` set by the customer's approval, or already `serverful` when `explicit_compute.met` is true (the customer named the instance or asked for their own instances, and it passed compute selection's checks). With `explicit_compute.met`, ask no serverless-or-serverful question: go to the training-job steps with this config. If it is missing, load compute selection first, then resume. Do not check the region, quota or training plans here: the region decides which options compute selection offers, and a region outside the serverless regions is not a reason to stop.

6. A training dataset that already matches the selected model and technique's required serialization and schema.
   - If the same request asks to convert or reshape the data, load `dataset-transformation` and complete that workflow first. Fine-tuning consumes its output dataset: normally use the transformed S3 location and let the fine-tuning workflow register it, or use the output DataSet ARN when the transformation explicitly created one. Never hand-write a conversion function or JSONL loop inside the fine-tuning artifact.
   - For SFT and DPO, the dataset must be a `.jsonl` file. The trainers read only JSONL, even when `DataSet.create` accepts another format. If the file is in another format, load the `dataset-transformation` reference to convert it, then resume

7. A training dataset uploaded to a bucket in the environment's default region.
   - If not met: Help the customer upload the dataset to the correct S3

---

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the customer's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Pre-training or creating a model from scratch
- Bring-your-own container/algorithm training
- HyperPod training
- Traditional ML training (XGBoost, scikit-learn, custom algorithms)
- Evaluating a job's LoRA adapter on the base model in place of the model package's merged checkpoint: an earlier saved step of an RLVR or RLAIF job, or a merged checkpoint whose verification is `structural` (Section 5)
- Continuing a fine-tuned model with MTRL, or with a new technique after a full (non-LoRA) fine-tune (Continuation Matrix in `references/continuous_customization.md`)

---

# Critical Rules

## Code Generation Rules

- ✅ Use EXACTLY the imports shown in each code template
- ❌ Do NOT add additional imports even if they seem helpful
- ❌ Do NOT create variables before they're needed in that section
- ✅ ALWAYS call `list_hyperparameters()` to validate HP names before using them in generated code. This is MANDATORY -- never use hyperparameter names from the template without first confirming they exist for the selected model via the discovery API.

## Customer Communication Rules

- ❌ NEVER offer to move on to a downstream reference while training is in progress
- ❌ NEVER set ACCEPT_EULA to True without explicit customer confirmation in the conversation
- ✅ If customer asks how to run (notebook): If `run_cell` is available, offer to run it. Otherwise, tell them to run cells one by one on a kernel of the sdk-getting-started environment (`python -m ipykernel install --user --name sagemaker` run with that environment's Python registers one).
- ✅ If customer asks how to run (script): Tell them to run with `python <script>.py` in the sdk-getting-started environment (`../sdk-getting-started/references/sagemaker-python-sdk-setup.md`)
- ✅ ALWAYS make the **HPO offer** at the compute choice, as `references/compute-selection.md` § The hyperparameter search option says. When no options screen was shown because a serverless pick was already recorded, make it before Section 1.6 and before the pipeline hand-off below, even when the customer already said to start. On the serverful path make no HPO offer (Step 5).

## Fine-Tune and Evaluate Run as One Pipeline

When the fine-tuned model is evaluated next, follow `../pipelines/references/wiring.md` § Deciding to compose, "A fine-tune and its evaluation". Use this reference for the trainer, its hyperparameters and the EULA, and `../model-evaluation/` for the evaluator. Tell the customer the fine-tune and evaluation run together as one pipeline. The compute choice, with its HPO search option, comes before this hand-off (Prerequisite 5). When the customer picks the sweep, run it in place of the pipeline fine-tune: its best trial is the trained model, so there is no fine-tune to compose, and that model is evaluated as a standalone job.

Trials the customer fixes, each scored and the best picked, are a pipeline sweep, as `../pipelines/references/wiring.md` § Deciding to compose, "A sweep" defines it. Route them to `../pipelines/overview.md`.

A fine-tune that is not evaluated next runs as a standalone job. A fine-tune on what an earlier stage writes, such as preprocessing or data generation output, is a chain. `../pipelines/overview.md` says when it belongs in a SageMaker Pipeline instead.

---

**Quota question:** The customer can ask whether the account's quota covers a fine-tuning job, with no job to start. Read `../training-jobs/references/training-quota.md`, then run its check and report the result. Run the serverless form, or the instance form with the instance types that the customer names. Of the Prerequisites, only the region is necessary for that question. The question is no step of the workflow below, and it changes no compute choice.

**HPO:** If the customer asks to resume, retry or check the status of an HPO sweep, follow `hyperparameter-optimization/overview.md`. With the Prerequisites above settled, if they ask to find or optimize hyperparameter values without giving them, follow it instead of the steps below. If they give the values to use, continue below. The sweep runs serverless fine-tunes only (check H in `references/compute-eligibility-checks.md`): when `compute_choice.path` is `serverful` and the customer asks for a search, offer to go back to the compute choice (`references/compute-selection.md`). Do not start a sweep on the serverful path.

# Workflow

## 0. Serverless or Serverful

compute selection decides what the customer is offered, and the customer decides (`references/compute-selection.md`); when `explicit_compute.met` is true, the customer's named compute is the decision and `path` is already `serverful`. This reference never decides it, and never re-runs one of its checks (region, quota, training plans, model and technique support, row length). Branch on `compute_choice.path` only:

- `serverless`: leave `COMPUTE_CHOICE = None` and use `compute_choice.serverless.config`.
- `serverful`: replace `COMPUTE_CHOICE = None` with the prepared config compute selection produced, pasted as given (a dict literal). The serverful helpers in the template's setup cell read the instance preference list (as given: order, counts, plans), `serverful.recipe` (passed as `recipe_name`, required, so the job runs that recipe and the hyperparameters are checked against its limits; the SDK never picks a recipe from the instance) and `recipe_length_is_ceiling` (passed as `enforce_sequence_length`) from it. Do not edit those values, and do not choose a recipe yourself.
- **No serverful script without a prepared config.** When the customer picked serverful (or named their instances) and no prepared config exists in this conversation, run compute selection (`references/compute-selection.md`) before writing the script. Never hand over a serverful script whose `COMPUTE_CHOICE` is `None` or a placeholder.
  - The list is final, and recipe families differ: `references/serverful-launch.md` § The instance list.

Both paths use the same v3 trainers (`SFTTrainer`, `DPOTrainer`, `RLVRTrainer`, `RLAIFTrainer`); the serverful branch adds `compute=`, `recipe_name` and `enforce_sequence_length` to the trainer call through the serverful helpers each of the four templates (`sft.py`, `dpo.py`, `rlvr.py`, `rlaif_builtin.py`) carries in its setup cell. Serverful RLAIF takes a builtin reward prompt only: this reference has no validated workflow for a custom judge prompt (`rlaif_custom_prompt.py`) on serverful compute, so it runs serverless.

> **Note:** `recipe=` and `overrides=` also work in serverless, but only a limited set of params is overridable there — unsupported params are silently dropped. Serverful unlocks the full parameter space. Setting hyperparameter values by hand (learning rate, batch size, epochs), on one run or between runs, works in both modes and does NOT by itself require serverful. A hyperparameter search (the HPO sweep) runs serverless only (check H in `references/compute-eligibility-checks.md`).

**Which serverful path.** A training job, where the request as first made names a recipe or the instance to run on, runs from the technique's template (`sft.py`, `dpo.py`, `rlvr.py` or `rlaif_builtin.py`) with `COMPUTE_CHOICE` set: it trains and creates no model package, because the ask was only to train. A compute decision, where the customer named neither, runs as the pipeline in `references/serverful-pipeline.md`, which trains, registers a model package and links lineage, so evaluation and deployment can use it.

**What a serverful run leaves behind:** tell the customer before approval, as `references/serverful-launch.md` § What the run leaves behind says.

**Do NOT use `sagemaker.estimator.Estimator`** — that is for traditional ML jobs (BYO container), not fine-tuning.

**Launch failures.** A quota rejection or `InsufficientCapacityError` follows `references/compute-prepared-config.md` § At launch; it does not change the path.

## 1. Code Generation Setup

### 1.1 Directory Setup

1. Identify project directory from conversation context
   - If unclear (multiple relevant directories exist) → Ask customer which folder to use
   - If no project directory exists → load the **directory-management** reference to set one up

⏸ Wait for customer.

### 1.2 Select Code Template

Read `../code_output_guide.md` for output format rules, then read the code template matching the finetuning strategy:

- SFT → `code_templates/sft.py`
- DPO → `code_templates/dpo.py`
- RLVR → `code_templates/rlvr.py`
- RLAIF with built-in rewards → `code_templates/rlaif_builtin.py`
- RLAIF with custom prompt → `code_templates/rlaif_custom_prompt.py`

The template is a Python file where each `# Cell N: Label` comment marks the start of a new section. Split on these markers — everything between one marker and the next becomes one unit of output.

### 1.2.1 Validate Hyperparameter Names

Before generating code, call `list_hyperparameters()` to validate that the hyperparameter names in the template are correct for this model:

```python
from sagemaker.train import list_hyperparameters
# list_hyperparameters(model_name, technique, training_type)
# technique: "SFT", "DPO", "RLVR", "RLAIF"
# training_type: "LORA"
hp_options = list_hyperparameters("meta-textgeneration-llama-3-2-1b-instruct", "SFT", "LORA")
```

The standalone templates and their `list_hyperparameters` validation run in the sdk-getting-started environment (`../sdk-getting-started/references/sagemaker-python-sdk-setup.md`): the templates' `train(on_submit=...)` and `get_metric_history` need the SDK version its Step 1 installs. The managed HPO sweep runs its trainers and `GenAIEvaluator` proxy evaluations in its own SDK environment (`hyperparameter-optimization/overview.md`).

This is an agent-side validation step -- the agent calls this internally before writing code. The generated user-facing code uses `trainer.hyperparameters.get_info()` instead (available on any constructed trainer object, no extra import needed).

Use the model name, technique, and training_type from the customer's request. The returned object has attribute access for each valid parameter name.

When generating the hyperparameters display and override sections:

- Only include `trainer.hyperparameters.<name>` references for parameter names that exist in `hp_options`
- If a template references a parameter name that does NOT appear in `hp_options`, omit that line from the generated code
- The template's HP names are guidelines for which params to highlight, not a fixed contract

This prevents breakage when recipe schemas rename parameters upstream.

**Serverful.** `list_hyperparameters()` describes the serverless recipe. A serverful job runs `compute_choice.serverful.recipe`, whose defaults and limits can differ (a verl recipe can allow only certain batch sizes), so read that recipe's options instead, before writing code:

```python
from sagemaker.train import SFTTrainer  # DPOTrainer, RLVRTrainer or RLAIFTrainer for the technique
recipe = compute_choice["serverful"]["recipe"]  # the recipe the serverful job runs, from the prepared config
options = SFTTrainer.get_serverful_hyperparameters(BASE_MODEL, recipe_name=recipe, training_type="LORA")
specs = {name: spec for name, spec in options.to_spec_dict().items() if spec.get("category") == "hyperparameter"}
```

`specs` gives each option's `default`, `type` and `min`/`max`/`enum`, and `options.sequence_length` the recipe's length. These are the values the serverful trainer holds and validates against, and the job runs. Use them as `hp_options` for the rules above, and take the summary's defaults from them. Show the customer only the options whose `category` is `hyperparameter`. Run it with `AWS_REGION` set to the job's region.

### 1.3 Generate Code

Before writing the file, summarize the configuration and get the customer's approval: the base model, the technique, the training data's S3 path, the model package group name and the MLflow app (Section 1.4), the hyperparameters, including the length budgets (Section 1.5) and the planned steps, epochs and time budget (Section 1.6), the compute (Section 0), and for RLVR or RLAIF the reward function or judge.

- **Hyperparameters.** Put every value you set in `HYPERPARAMETERS`, checked against the options of Section 1.2.1: a value outside its `min`/`max`/`enum` is rejected before the summary, with the allowed values and a proposed valid one. The summary lists the values you set and, for the rest it names, the defaults from those options. On dedicated instances: `references/serverful-launch.md` § Hyperparameters.
- **Approved values are launched values.** After the customer approves, do not change a hyperparameter. If a value has to change after approval (an error at launch, a new constraint), stop, show the error and the value you propose, and ask the customer to approve the new summary before anything starts. Never launch first and report the change afterwards.
- **Serverless:** unchanged. The summary adds no price line of its own, and the serverless price stays with `../pricing/overview.md`.
- **Serverful:** `references/serverful-launch.md` § The summary.

**Quota.** For a serverless job, before that summary, read `../training-jobs/references/training-quota.md`, then run the serverless form of its check. It reads the quota on the serverless fine-tuning jobs that run at the same time, which is no check of compute selection. The summary reports the result. When the quota does not fit, follow that reference before the summary. A serverful job gets no check here: compute selection read the quota of its instance types (Section 0).

1. Write the code from the template following the rules in `../code_output_guide.md`
2. Use same order, dependencies, and imports as the template. A pipeline or another script that launches this trainer keeps the `HYPERPARAMETERS` dict and the Hyperparameter Overrides loop from the template.
3. Read the base model's `model_access` from the `get_model_details.py` output that model-selection
   Step 4a produced for this model. If it is not in the conversation, run
   `python3 model-selection/scripts/get_model_details.py <hub-name> <base-model> <region>` now. If
   the script exits with an error, STOP and report the failed API, region, hub, model, and error
   code. Do not guess the access status from the model name. If `model_access` is `subscription`,
   STOP before you generate any code: tell the customer a SageMaker Marketplace subscription
   (`model_subscription_link`) is necessary for this model and that this reference has no validated
   fine-tuning workflow for it. Offer best-effort guidance instead of a template. If `model_access`
   is `open`:
   - Omit the `ACCEPT_EULA = False` line from the config cell
   - Omit the `accept_eula=ACCEPT_EULA,` line from the trainer call
   If `model_access` is `gated`, keep the two lines (the flag stays `False` until Step 4).
4. If the model is from the Nova family, omit any code containing `max_epochs` or `lr_warmup_steps_ratio` from the Configure Trainer section and the Hyperparameter Overrides section
5. **Project tag and MLflow app propagation.** Before writing the file, scan the conversation context for an active SageMaker `ProjectId` (established via `CreateProject` / `DescribeProject` earlier in the session, or loaded from the `PLAN.md` header by `directory-management` at session start). If a `ProjectId` is active, replace the `PROJECT_ID = None` assignment in the template with `PROJECT_ID = "<active-ProjectId>"`. Leave the assignment as `None` if no active project — the `if PROJECT_ID is not None:` guard prevents any tag from being added in that case. See `../projects/references/resource-association.md`. In the same pass, set `MLFLOW_APP_ARN` to the project's `MlflowAppArn` (`../projects/overview.md` § Cross-skill MLflow contract), so the job logs to the project's MLflow app rather than one the SDK picks or creates; with no project, to an app the customer named, if any; otherwise leave it `None` and give the contract's notice.

   For a serverful job, also set the scope tags and the MLflow app as `references/serverful-launch.md` § Tags and MLflow says.

### 1.4 Auto-Generate Configuration Values

**In the 'Setup & Credentials' cell, populate:**

1. **BASE_MODEL**
   - Use the exact SageMakerHub model name from context

2. **MODEL_PACKAGE_GROUP_NAME**
   - Generate from use case (read `use_case_spec.md` if needed)
   - Format rules:
     - Lowercase, alphanumeric with hyphens only
     - 1-63 characters
     - Pattern: `[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}`
     - Example: "Customer Support Chatbot" → `customer-support-chatbot-v1`

3. **Run-log placeholders** (`[PROJECT_DIR]`, `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]`, `[RUN_LOG_FIELDS]`): fill the first four wherever they appear (`[PROJECT_DIR]` also in the Start Training cell, where the training manifest is written) as `../directory-management/overview.md` § *Run Log* documents. `[RUN_LOG_FIELDS]` is a bare literal dict of extra fields for the job's launch entry, `{}` for none. On a serverful job, `[RUN_LOG_FIELDS]` also carries `model_package_group`, `compute` (`serverful`) and the instance preference list's first entry as `instance_type`, so the activity feed can say where the job runs. The template writes the launch entry when the service accepts the job and a result entry when it ends, whichever way it ends; when the job runs in the pipeline, write the same two entries with the pipeline execution ARN added (`pipeline_execution_arn`).

4. **MLFLOW_APP_ARN** (every training template): the MLflow app the job logs its metrics to.
   - With an active project, its `MlflowAppArn` (the propagation rule in Section 1.3); otherwise the app the customer names; otherwise `None`. For an active project's or a customer-named app, name it in the configuration summary as `../manage-mlflow/overview.md` Principles rules 6 and 7 say.
   - With `None` the SDK chooses the app, or creates one when none is ready (`../projects/overview.md` § Cross-skill MLflow contract says which). No trainer setting turns MLflow off, and a new app is a billed resource, so run `aws sagemaker list-mlflow-apps` first: name the ready app the job will use in the configuration summary, or, when none is ready, tell the customer the job will create one and confirm.
   - When no app is recorded yet and no project supplies one, list the apps before the first training job and recommend the ready app the SDK would pick. The customer confirms it, recorded as an `approval` entry at `fine-tune-model` with `gate` `mlflow app`, the app's ARN as `mlflow_app_arn`, and `decision`. With no ready app, ask before the job creates one.

5. **EVAL_TEMPERATURE** (RLVR template): the evaluation's decoding temperature when the customer states it; otherwise `None`, which keeps the recipe's default, because the unified evaluation job does not report the decoding it applies. The Hyperparameter Overrides cell sets it on the trainer's validation `temperature`, so validation decodes like the evaluation (*RLVR validation decoding* in Section 1.5). The rollouts keep `rollout_temperature`.

6. **CHECKPOINT_FREQ** (RLVR template): the steps between validations, a divisor of the planned steps. The template sends it as both `save_freq` and `test_freq`, so every validated step leaves a checkpoint, and so does a stopped job. These trainer settings are outside the hyperparameter spec and travel in `overrides=`, which a serverless job may drop (the note in Section 0).
   - Confirm the applied values at the first log read (5 Post-Generation). The applied values govern checkpoint selection, and an applied value equal to the recipe's own default does not show that the override took effect.
   - When an earlier job of the same recipe dropped them, choose `max_epochs` so that the planned steps are a multiple of the applied `save_freq`, because only saved steps can be selected.

7. **MAX_RUNTIME_SECONDS** (every training template, serverless jobs): the Section 1.6 time budget in seconds; Section 1.6 step 3 says how to set it.

8. Save notebook

**In later cells, replace:**

- `[GENERATE A NAME FOR THE EVALUATOR HERE]` (the RLVR and custom-prompt RLAIF registration cell): an evaluator name generated from the use case, in the format Step 9 of `references/rlvr_reward_function.md` gives.

### 1.5 Set Length Budgets

**A training job has no token audit.** When the request named a recipe or the instance to run on, or brings its own script or image (a training job, `../training-jobs/overview.md` § The customer's data), skip this section: keep the recipe's length defaults, ask nothing about the longest row or the row count, offer no dataset-quality job, and do not list, read or sample the training data (no `aws s3 ls`, `get-object` or download of it; `../training-jobs/overview.md` § The customer's data names the one existence check allowed). The rest of this section is for a compute decision, where the customer named neither.

The agent sets the trainer's length hyperparameters from a token audit instead of the recipe defaults, and states the numbers it used in the configuration summary. Names, defaults, and allowed ranges come from `list_hyperparameters()` (Section 1.2.1); set the values by attribute in the Hyperparameter Overrides cell.

- **Reuse the figure compute selection made.** It settles the longest trainer-view row before it recommends a compute and reports it as `longest_row_tokens` at the top of the prepared config, on the serverless path too, with `longest_row_source`; take the number from there and do not count again. With `longest_row_source` `estimate`, present it to the customer as an estimate, not an exact count; with `customer`, it is the figure the customer gave.
  - The figure is settled again only when the dataset or the rendering changed since (a new split, a rewritten column, a different base model), or when the config carries none. Then send the question back to compute selection, which owns the check, rather than measuring here.
  - Do not read, sample, stream or download the dataset to find its longest row: the figure comes from the dataset-quality report or the customer (`references/compute-row-length.md`). When neither gives it, ask the customer for their longest row, except for a training job (above).
- **Length ceiling on serverful.** Read `compute_choice.serverful.recipe_length_is_ceiling`. When it is `true` (the job follows the prepared config, the full customization flow), `recipe_sequence_length` is the ceiling for `dataset_max_len`, and the template passes `enforce_sequence_length=True` to the trainer. When the figure exceeds it, say so and send the choice back to compute selection (a recipe with a longer sequence length) or shorten or drop the long rows; do not raise the length past the recipe on your own. When it is `false` (the customer trains with their own serverful settings), the recipe's length is not a hard ceiling: the template passes `enforce_sequence_length=False`, set what the customer asks or what covers `longest_row_tokens`. The `list_hyperparameters()` maximum for `dataset_max_len` is the recipe's length, and it does not apply to a serverful trainer built with `enforce_sequence_length=False`. When `sequence_length_raise_needed` is `true` say the job raises the recipe's default. Say a longer length needs more GPU memory per instance and the job can fail with out-of-memory, and never tell the customer a longer length is impossible.
- **Count the trainer view.** Render each training row as the trainer reads it, through the base model's chat template with the recipe's template arguments (system-turn handling, thinking arguments), and count tokens with the model's own tokenizer. For SFT the trainer view is the conversation the trainer builds from the row's columns ("Training Datasets" in `dataset-transformation/references/sagemaker_dataset_formats.md`), with the trainer's prompt prefix after each assistant header when one is recorded (`trainer_prompt_prefix`, *Template thinking arguments* in `finetuning-technique/references/finetune_technique_selection_guide.md`).
- **SFT:** `dataset_max_len` ≥ the longest trainer-view row, prompt plus target. Never rely on the recipe to truncate, because an SFT template can cut overlong rows from the left and silently drop the start of the prompt, system turn included. When the longest row exceeds the range the hyperparameter spec allows, shorten or drop those rows explicitly and record how many.
- **DPO:** the trainer packs each pair into one sequence of 2 × prompt + chosen + rejected + 2 end-of-sequence tokens and stops the job when a pair exceeds the recipe template's per-GPU token limit (`max_token_len_per_gpu`), so drop every pair over that limit before submission.
- **RLVR:** `max_prompt_length` ≥ the longest rendered prompt, and `max_response_length` ≥ the p99 of completed-response tokens (reasoning included), plus a margin, because a rollout cut at that length scores as a failure and pushes the model toward unfinished answers. The agent measures it on the init model's completed responses on the planned prompts and names those responses in the configuration summary.
- **RLVR validation decoding:** when the evaluation's decoding is known, the trainer's validation `temperature` is its temperature (`EVAL_TEMPERATURE`, Section 1.4): sampled for a thinking model, greedy only when the evaluation is greedy, because a thinking model decoded greedily loops and its validation curve stops tracking the evaluation. State it in the configuration summary. A recipe may still decode validation greedily whatever its temperature; the first log read shows it (5 Post-Generation).
- The applied values are read back after the job starts (`scripts/read_applied_hyperparameters.py`).

### 1.6 Learning Rate and Epochs

Keep the recipe's default `learning_rate` for a LoRA job. Before the configuration summary (Section 1.3), set the epochs from the planned step count; the agent never takes `max_epochs` from the training recipe's default or the template's example value. A Nova model has no `max_epochs` (Section 1.3, item 4): skip steps 1 and 2 and state only the price and the time budget.

1. **Count the planned optimizer steps** as *RLVR Steps and Time* in `finetuning-technique/references/finetune_technique_selection_guide.md` counts them, with training rows in place of prompts: the row count the token audit walked (Section 1.5), the `global_batch_size` and `train_val_split_ratio` the job will apply, and `max_epochs`.
2. **Set `max_epochs` from the steps per epoch.**
   - Few steps per epoch (a small training set, or a large minimum `global_batch_size`): raise `max_epochs` instead of the learning rate (up to about 10 passes, *Raising a low count* in the same guide), because a raised rate over a few steps can overshoot and collapse the model's outputs.
   - 300 or more steps per epoch: set `max_epochs` to 1, and go higher only when the customer asks for it. Each further pass over a large training set adds little and overfits sooner, and it multiplies the job's hours, and for a per-token-billed SFT or DPO job its cost, by the same factor.
3. **Set the time budget.** No estimator gives an SFT or DPO job's hours before it starts, so the job needs a time budget for the timing check in Section 5 to compare against: the time limit the customer stated, asked for in the summary when none was stated. A serverless job is stopped by the service at its maximum runtime, 24 hours (the limit may change; see the [serverless model customization documentation](https://docs.aws.amazon.com/sagemaker/latest/dg/customize-model.html)), and the steps after the last saved checkpoint are lost, so the budget of a serverless job is at most that runtime, whatever the customer allows. For a serverless job, set the template's `MAX_RUNTIME_SECONDS` to the time budget: the service stops the job at that runtime (`MaxRuntimeInSeconds` on the job), so a limit the customer stated as a cost guard is enforced, not only projected. It stays `None` only when the customer declines a time limit; the summary then says the job carries the service default. A serverful job leaves it `None`; its runtime limit is the recipe runner's (`references/serverful-launch.md`).
4. **State in the configuration summary** the planned steps per epoch, the epochs and the total steps, and the time budget (for a serverless job, the enforced runtime limit, at most the maximum runtime that caps it, with a note that the service stops the job there and the steps after the last saved checkpoint are lost), where the customer can change them.

When the customer picked the HPO sweep at the compute choice, skip these steps: the sweep searches the learning rate and epochs itself.

## 2. RLVR Reward Function (for RLVR only, skip this section if technique is SFT or DPO)

### 2.1 Check Reward Function Status

- Ask if customer has a reward function already, or would like help creating one.
  - If customer says they have one → Ask for the SageMaker Hub Evaluator ARN. Only proceed to Section 2.3 once the customer provides a valid Evaluator ARN. If they don't have it registered as a SageMaker Hub Evaluator, continue to 2.2.
  - If customer says they do not have one → Continue to 2.2

### 2.2 Choose and Build the Reward

1. Follow *Choosing a Reward Source* in `references/rlvr_reward_function.md`; it picks the path, and its last entry is "Helping Users Create Custom Reward Functions".

### 2.3 Set CUSTOM_REWARD_FUNCTION value

1. Set the value for `CUSTOM_REWARD_FUNCTION` in the Notebook with the ARN of the reward function (either given directly by the customer, or from the function generation code as `evaluator.arn`). For an RLVR preset it is `None`, as entry 3 of *Choosing a Reward Source* says.

## 3. RLAIF (for RLAIF only, skip this section if technique is not RLAIF)

Read `references/rlaif_guide.md` and follow its instructions.

## 4. EULA review and acceptance

1. Read `license`, `source_url`, `model_access`, and `eula_url` from the `get_model_details.py` output used in Step 1.3. These come from the base model's live Hub document. No static license table exists, and the model name does not decide the gate. `source_url` is the model's source page (`HubContentDocument.Url`), where the license text lives. `eula_url` is the https form of `HostingEulaUri`, or `null` when the Hub document has no EULA text.
2. Display the license to the customer. When `license` is set: "This model is licensed under **{license}**. The license is published on the model's source page: {source_url}." When `license` is `null` (for example the Nova models): "The Hub document publishes no license for this model. The terms are published on the model's source page: {source_url}." Do not name the AWS Service Terms: the Hub document also returns a `null` license for a third-party model, whose terms are the publisher's.
3. Act on `model_access`:
   - **`gated`** (`GatedBucket` is `true` or `HostingEulaUri` is set in the Hub document): When `eula_url` is set, tell the customer they must read and accept the license terms, the EULA at `{eula_url}`, before using this model. When `eula_url` is `null`, tell the customer the model's weights are in a gated SageMaker JumpStart bucket, the Hub document publishes no EULA text, and the terms are the license above, published at `{source_url}`. Never show `None` or an empty link as the EULA. Ask the customer to accept the license terms explicitly. ⏸ Only an explicit acceptance in the conversation sets `ACCEPT_EULA = True` and uncomments `accept_eula=ACCEPT_EULA` in the generated notebook. If the customer declines, leave `ACCEPT_EULA = False` and warn that training will fail without acceptance.
   - **`open`**: Inform the customer of the license for their awareness. No code-level action is necessary for training: Step 1.3 omitted the `ACCEPT_EULA` variable and the `accept_eula` parameter from the notebook. Evaluating this model or a model fine-tuned from it still needs the customer's consent: before the first evaluation, the customer accepts the license as *Confirming the model's license* in `../model-evaluation/overview.md` says.
   - **`subscription`**: Step 1.3 stopped before template generation and showed `model_subscription_link`. No notebook exists for this model, so there is nothing to accept here.

## 5. Post-Generation

After generating the code, offer to run it. Training can take hours depending on your dataset and model.

**Stopping and resubmitting:** stopping a training job (`aws sagemaker stop-training-job --training-job-name NAME`) cannot be undone, and every resubmission or rerun starts a new training job. On the serverless path, the time a stopped job ran is charged, and every resubmission or rerun is a new billed training job. On the serverful path, say only the billing sentence in `references/compute-prepared-config.md` § Presenting serverful. The customer approves each stop, resubmission, or rerun that this section calls for before it runs. ⏸ Wait for customer before each one.

**HPO offer:** If the customer has no known-good values for learning rate, epochs or other hyperparameters, or asks which values to use, offer an HPO sweep before training: follow `hyperparameter-optimization/overview.md`. The SDK defaults do not count as known-good values: nothing tuned them to the customer's data. Values the agent picked (Step 1.6), and values the customer only confirmed on a summary, do not count either; values the customer stated do. Make the offer once per fine-tune: when the customer already declined the search at the compute choice, make no offer here. On the serverful path, make no HPO offer either (check H): keep the recipe defaults, or the values the customer gives.

**Notebook mode:** If `run_cell` is available, offer to run the cells. Otherwise tell the customer to run cells themselves.

**Script mode:** Ask the customer to choose between the run-or-submit options from the Script Mode → Execution section of `../code_output_guide.md`. The finetuning-specific behavior for each:

- **Leave it to you:** Done. Wait for customer to come back.
- **Run it and wait:** Execute the script as-is. The Start Training cell (`WAIT = True`) blocks until complete. Report final status.
- **Start it but don't wait:** Change `WAIT = True` to `WAIT = False` in the script, execute, and tell the customer the training job was submitted. Keep the job name for the status checks below; offer to open the job rather than showing its name.

**Checking status:**

- `aws sagemaker describe-training-job --training-job-name NAME`. Read the entire response, not a hand-picked subset of fields; it includes `TrainingJobStatus`, `FailureReason`, `SecondaryStatusTransitions`, `ProgressInfo`, the training start and end times, `OutputModelPackageArn`, and `MlflowConfig.MlflowResourceArn`.
- When the job has ended and the run log has only its `launched` entry (the script did not wait, or the wait timed out), run the writer (`../directory-management/overview.md` § *Run Log*) with `--kind job`, the template's step and iteration, `--arn`, `--status` `completed`, `failed` or `stopped`, and `--field manifest=manifests/training-NAME.json`, plus `--field model_package=<OutputModelPackageArn>` and `--field mlflow_app_arn=<MlflowResourceArn>` from that description, the fields the template's own result entry carries.
- For model package ARN after completion: `aws sagemaker list-model-packages --model-package-group-name GROUP_NAME --sort-by CreationTime --sort-order Descending --max-results 1`
- Applied hyperparameters: `python3 scripts/read_applied_hyperparameters.py --training-job-name NAME --requested <requested.json> --out <report.json>` reads the values the job actually trains with and lists any drift from the ones you set (exit code 3 on drift). `--requested` is a JSON object of the hyperparameter names and values you set. A drifted value invalidates comparisons between jobs until it is resolved. Record the report's path as `hyperparameters`.
- **Training failures.**
  - **A quota rejection of a serverless job at launch** (`ResourceLimitExceeded`): follow `../training-jobs/references/training-quota.md` § When a Job Fails for Quota or Capacity. The approval of a new job is the one that **Stopping and resubmitting** names. For a serverful job, **Serverful launch and completion** below applies.
  - **CUDA out of memory** (in `FailureReason` or the job log), which can follow placement on a GPU with less memory: resubmit the job unchanged once (after the customer approves, as **Stopping and resubmitting** says). When it repeats, lower `dataset_max_len` to the length the token audit requires (Section 1.5), or lower `global_batch_size` and count the steps again (Section 1.6), within the hyperparameter spec.
  - **A failure that does not end the job.** A job whose log reports `TRAINING_FAILED` while `describe-training-job` still shows `InProgress` does not end by itself: stop it (after the customer approves, as **Stopping and resubmitting** says), then handle the failure the log names, as for a job that ended.
  - **A hang**: the job's CloudWatch log has shown step 1 but no new step line for about 20 minutes, while `TrainingJobStatus` is `InProgress` with no `FailureReason`. Stop the job and resubmit it unchanged once (after the customer approves, as **Stopping and resubmitting** says). Never submit the same training set a third time.
  - **A reward Lambda failure at validation** (RLVR): the job log ends in `LambdaRewardException: Lambda invoke failed` with `SSL validation failed ... EOF occurred in violation of protocol` or `Connection was closed before we received a valid response`, raised from the trainer's validation (`_validate`), and `FailureReason` reads `InternalServerError`. The reward function is not at fault, so do not change it: the trainer most likely reuses a connection to Lambda left idle since the previous validation, and it does not retry the call. The failure has been seen only when validations ran more than about 5 minutes apart. A serverless job validates every 5 steps whatever `CHECKPOINT_FREQ` sends (the applied `save_freq` and `test_freq` stay 5, and `-1` does not turn validation off), so the gap is 5 times the steady step time from the timing check. Tell the customer the cause, the gap, and what another attempt would cost, then recommend one of these and confirm it, as **Stopping and resubmitting** says:
    - When a lower `rollout_n` or `global_batch_size` within the hyperparameter spec brings the step time to about 1 minute or less, resubmit once with it, and count the steps again (Section 1.6).
    - Otherwise, or when the resubmission fails the same way, use SFT on the same data for this round. RLVR stays open for a later round, or now if the customer accepts the risk of the same failure.
  - **`batch_size should be a positive integer value, but got batch_size=0`** at start-up (RLVR): the validation split is empty, which a `train_val_split_ratio` of 1.0 causes. Keep `train_val_split_ratio` below 1.0 so that the validation split holds rows, and never set it to 1.0 to skip validation; a resubmission with the same ratio fails the same way.

**Serverful launch and completion:** `references/serverful-launch.md` § Launch and completion.

**Timing check (every technique):**

- **Planned steps.** In `ProgressInfo` of `aws sagemaker describe-training-job` (a serverless job's progress), `CurrentStep` lags the job by up to one step and restarts every epoch: count steps as (`CurrentEpoch` − 1) × `TotalStepCountPerEpoch` + `CurrentStep`, and the planned total as `TotalStepCountPerEpoch` × `MaxEpoch`. Compare the planned total with the count Section 1.6 stated in the configuration summary; a disagreement means the job applied another `global_batch_size`, `train_val_split_ratio` or `max_epochs` than the one set (the applied-hyperparameters report above says which). For RLVR and RLAIF, the job log's `Total training steps: N` line is the earliest confirmation, and the `scripts/rl_curves.py` report gives it; a serverful job's step count and step lines are in its CloudWatch log.
- **Projection.** Step 1 carries compilation and the first weight sync, so never project from it, and never stop a job before step 3 completes. After step 3, project the job's hours from the steady step time of steps 2 onward and the steps left. For RLVR and RLAIF, the `scripts/rl_curves.py` report gives the step time. For SFT and DPO, take the step count from two of the customer's status checks a few minutes apart (never hold a turn open to wait for the second), divide the seconds between them by the steps advanced, and multiply by the steps left. Report the projected hours to the customer with the first status check that allows the projection.
- **Over budget.** When the projection exceeds the time budget still left (the budget the configuration summary recorded, Section 1.6), or a serverless job projects past the maximum runtime after which the service stops it (Section 1.6), report the projected overrun to the customer, recommend one of these choices, and confirm it as **Stopping and resubmitting** above says; keeping the job is confirmed too, because a kept overrun spends past the budget:
  - If a resubmission with fewer epochs still reaches a non-trivial step count, stop the job and resubmit it with fewer epochs. When letting the job run to its next saved checkpoint reaches the same steps, prefer that and evaluate the checkpoint (checkpoint selection, below).
  - If it would be trivial, either keep the job or stop it. A serverless job with `MAX_RUNTIME_SECONDS` set cannot run past it: the service stops it there and the steps after the last saved checkpoint are lost, so keeping it means letting it reach that limit and evaluating that checkpoint, and a longer run needs a resubmission. Keep it only while the time spent before the job, plus the projection, plus the estimates of the stages still to come (evaluation, analysis) stays within 1.15 × the total time budget, because those stages run after the job, and record the margin left under that limit in the `rationale` of the choice's `approval` entry.

**RLVR and RLAIF training health and checkpoint selection:**

- **Curves.** Run `python3 scripts/rl_curves.py --training-job-name NAME --out <curves.json>` after step 3, with the timing check, then every few steps until the job ends, and once more after it with the validation row counts. Give it the `save_freq` and `test_freq` the job sent, the job's `max_epochs`, and for a continuation the init kind and whether it is LoRA; the script's docstring names the arguments and defines the metrics, flags, and thresholds. It reads the job's CloudWatch log, which carries the applied `trainer_config`, the planned steps, and the reward timeouts as well as the per-step metrics. At the first read, compare the applied `save_freq`, `test_freq`, and validation decoding with the ones sent (Sections 1.4 and 1.5). For a continuation (a checkpoint init), pass `--init-kind checkpoint --lora`, because a continuation trains LoRA only (`references/continuous_customization.md`); save the report under `manifests/` and record its path as `rl_curves` on the job's analysis entry.
- **Step-1 checks.** `flags.logprob_mismatch` (a step-1 `actor/ppo_kl`, or KL to the init model, clearly above 0) means the actor and the rollout disagree on log-probabilities. Record an incident by running the writer (`../directory-management/overview.md` § *Run Log*) with `--kind incident --status recorded`, the template's step and iteration, and the fields `cause` (`logprob_mismatch`), `recipe` (the training recipe) and `version` (its version); let the job continue, and require checkpoint selection. On a LoRA continuation the KL reference is the base, so only `actor/ppo_kl` tests that agreement (Section E of `references/continuous_customization.md`). Many prompts whose rollouts all score alike (`flags.zero_adv_flag`) call for a different prompt mix in a later job, and trainer reward timeouts (`flags.reward_timeout_flag`) follow the timeout rule in *Deriving the Reward from an Evaluation Scorer* of `references/rlvr_reward_function.md`.
- **Checkpoint selection.** Evaluate the `selected_step` of the report the script writes after the job, and record it on the job's analysis entry; the script's docstring defines the selection. For a thinking base whose validation decodes greedily (`flags.val_greedy`), the validation curve is no health signal on its own: use `selected_step` only when the unclipped training reward does not contradict it. The merged package holds the last step; earlier saved adapters are under `checkpoints/global_step_<N>/actor/lora_adapter/`, and loading one on the base has no validated workflow here (best-effort guidance). When the report shows a better unsaved step beyond the noise (`validation.best_without_checkpoint`), or the selected adapter cannot load, rerun with `max_epochs` cut to end at the best step (after the customer approves, as **Stopping and resubmitting** says).
- **Training reward.** Compare epochs on the reward without clipped rollouts (`reward_by_epoch[].reward_mean_unclipped`), because a rollout cut at `max_response_length` scores the floor and makes a rising clip ratio read as a falling reward. A sustained clip ratio (`flags.clip_flag`) calls for a larger `max_response_length` in a later job (Section 1.5).

**Verifying the checkpoint before evaluation:**

- Before evaluating a new model package's merged checkpoint, compare it with its base model: `python3 scripts/verify_checkpoint.py --base <base weights folder> --candidate <checkpoint folder> --eval-template <evaluation chat template> --out <report.json>`. The base folder is `HostingArtifactUri` in the base model's hub document, the checkpoint folder is the package's `ModelDataSource` S3 URI followed by `checkpoints/hf_merged/` (local copies work too), and the template is the one the evaluations render with. The script reads only headers and small metadata files, never the weights; its docstring defines the verdicts and the benign differences.
- Exit code 0 (`identical` or `benign_known`): evaluate the checkpoint. When a benign finding is a `config.json` that requests flash attention (the script's `FLASH_NOTE`), the evaluation job may fail to load the checkpoint: record `serving_caveat` `flash_attention_config` on its evaluation launch entry. Exit code 3 (`structural`): do not evaluate the merged checkpoint. Show the customer the findings and ask them to choose between stopping and evaluating the adapter on the base model (no validated workflow in this skill; best-effort guidance; a billed evaluation that can be stopped but not undone). ⏸

**Showing results after completion:**

- Use `scripts/mlflow_reference.py` as the pattern to read the MLflow metrics: the SDK `get_metric_history(training_job)` returns every logged metric as data
- Show loss by epoch as rows, one per epoch. Metric names depend on the trainer, so list the keys `get_metric_history` returned first and use what was logged (SFT: `total_loss`/`val_eval_total_loss` or `train/loss`/`val/loss`; DPO: `rewards/margins` or `dpo/reward_margin`; RLVR: `critic/rewards/mean`)

## 6. Continuous Customization

If the customer wants to finetune a model they had already customized, follow the instructions in references/continuous_customization.md

---

# References

- `references/rlvr_reward_function.md` - Lambda reward function creation guide (RLVR only)
- `code_templates/rlvr_reward_function_source_template.py` - Lambda reward function source template for open-weights models (RLVR only)
- `code_templates/nova_rlvr_reward_function_source_template.py` - Lambda reward function source template for Nova 2.0 Lite (RLVR only)
- `code_templates/sft.py` - Complete notebook template for Supervised Fine-Tuning (OSS path)
- `code_templates/dpo.py` - Complete notebook template for Direct Preference Optimization (OSS path)
- `code_templates/rlvr.py` - Complete notebook template for Reinforcement Learning from Verifiable Rewards (OSS path)
- `references/continuous_customization.md` - Instructions on fine-tuning an already fine-tuned model.
- `code_templates/continuous_customization.py` - Code template for a further fine-tuning round on a fine-tuned model package
- `scripts/read_applied_hyperparameters.py` - Reads a training job's applied hyperparameters back and reports drift from the requested values
- `scripts/verify_checkpoint.py` - Compares a trained checkpoint's tensor layout, config, and chat template with its base model
- `scripts/rl_curves.py` - Reads an RLVR or RLAIF job's per-step curves and applied trainer settings, flags step-1, reward, and dropped-override problems, and selects the checkpoint to evaluate
- `references/rlaif_guide.md` - instructions on RLAIF finetuning options
- `code_templates/rlaif_builtin.py` - Code template for RLAIF with built-in judge prompt
- `code_templates/rlaif_custom_prompt.py` - Code template for RLAIF with custom judge prompt
- `hyperparameter-optimization/overview.md` - Search for better hyperparameters once the technique, model and dataset are settled
- `references/training-sessions/overview.md` - Additive SageMaker Training Sessions SFT and custom RL sub-workflow.
- `references/compute-selection.md` - Decides serverless or serverful compute before a fine-tune or training job, with `references/compute-eligibility-checks.md`, `references/compute-prepared-config.md` and `references/compute-row-length.md`, and `scripts/choose_compute.py`, `scripts/list_serverful_capacity.py` and `scripts/estimate_row_tokens.py`
- `references/serverful-launch.md` - The trainer, summary, launch and status rules for a serverful fine-tune
- `references/serverful-pipeline.md` - The serverful fine-tune, register and evaluate pipeline, with `code_templates/serverful_pipeline.py` and `scripts/finish_serverful_run.py`
