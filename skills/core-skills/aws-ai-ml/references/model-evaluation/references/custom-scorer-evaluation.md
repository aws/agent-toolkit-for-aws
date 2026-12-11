# Custom Scorer Evaluation

Guide the user through the process for evaluating a model with Custom Scorer (a ready-to-use Exact Match, SQuAD F1 or Faithfulness Lambda, or the user's own Lambda).

## Workflow

### Step 1: Validate Custom Scorer compatibility

Before proceeding, confirm one thing:

1. **Does the user have an evaluation dataset?**

If the check fails (the user has no eval dataset), tell the user and offer to help them pick an alternative:

> "Custom Scorer evaluation requires an evaluation dataset. Would you like help choosing a different evaluation type?"

If they want help choosing a different evaluation type → break this workflow; the evaluator type follows from the metric plan, so read `specs/metric_plan.md` if it exists, otherwise author it via `../../eval-criteria/overview.md` (its `metric-derivation.md` derives the evaluator from the use case's Success Tenets), then resume with that evaluator type.

If the check passes, proceed.

### Step 2: Understand the task

For this step, you need: to understand **the task the model is trained to do.**
If the task is not already established, ask the user:

> "What task is this model trained to do?"

### Step 3: Get evaluation dataset

For this step, you need: **the evaluation dataset S3 path.**
If the dataset path is not already established, ask the user:

> "Where's your evaluation dataset stored in S3?"

Then match the dataset to the scorer's input format before the scorer is written and tested in Step 4. The evaluation sends the scorer Lambda each row in the dataset's own format ([Lambda input payload](https://docs.aws.amazon.com/sagemaker/latest/dg/model-customize-evaluation-preset-custom-scorers.html)), and the scorer templates read one format per model type:

1. **Determine the model type (OSS or Nova)** if it is not already established, as `../overview.md` Step 2 describes (*LLM-as-Judge validation*, item 1).
2. **Detect the dataset format** with a format-only check from the **dataset-quality** skill.
3. **Pick the target format:**
   - **OSS model** → SageMaker AI Evaluation format (`query` / `response`).
   - **Nova model** → OpenAI format (`messages`). A Nova RLVR dataset (`messages` plus a `reference_answer` object) already matches.
4. **If the dataset is already in the target format, use it as is.** Otherwise tell the user its current format, the target format, and any fields the target cannot carry (for example the earlier turns of a multi-turn conversation, or `rejected` in a preference dataset), and convert it with the **dataset-transformation** skill once they confirm. Always keep each row's `id` and its metadata (`metadata`, or `extra_info` in verl), whatever the scorer: later steps read them, such as the iterative-SDG training loop's `split` tags. Do not write conversion code yourself.
5. **Use the converted dataset's S3 path from here on:** Step 5 validation, the smoke test in `create-reward-function.md` Step 4, and `[DATASET_S3_URI]` in Step 15. The DataSet the conversion registered is `[DATASET_ARN]` in Step 15, per its row in `../overview.md` § *Emitting the template*.

If the user will score with an existing evaluator written for the dataset's current format, keep the dataset as is. Inside the iterative training plan, the plan's evaluation file is already in the target format (`../overview.md` § *Inside the iterative training plan*).

### Step 4: Choose scorer type

**Judge-model cost.** Every scorer here is a Lambda that the job calls once per dataset row, so a model call inside it bills once per row:

- Exact Match and SQuAD F1, the ready-to-use Lambdas that come with this skill, call no model: no judge cost.
- Faithfulness calls the judge model the user chose, through Bedrock, billed per token: price it with `../../pricing/references/inference-pricing.md`.
- A custom Lambda bills a judge model only when its code calls one. Read `<project-dir>/scripts/lambda_function.py` when this flow created it; for a Lambda registered earlier, ask the user whether it calls a model, and which one. When the code cannot be read and the user does not know, say the cost depends on whether the Lambda calls a model and give no figure.

The Lambda's own invocations bill separately and are not priced here: tell the user so. State the judge-model cost, or that there is none, in the Step 14 summary.

For this step, you need to know **which scorer to use.**

**If the model is Nova:** this skill's validated path is a custom Lambda, because the ready-to-use scorers return the OSS response format. Inform the user and proceed with Custom Lambda:

> "For Nova models, the scorer must be a custom Lambda that returns the Nova response format. Let's set up a Custom Lambda scorer."

Then read `references/custom-lambda-scorer.md` and follow its instructions. Return here and proceed to Step 5.

**If the model is OSS:** unless the scorer type is already set, ask the user to choose the scorer type between:

- **Exact Match** — binary match after text normalization. Best for classification, entity extraction, or fixed-answer tasks.
- **SQuAD F1** — token-level overlap F1 (with article removal). Best for extractive QA or tasks where phrasing may vary.
- **Faithfulness (LLM-as-Judge)** — an LLM grades whether the response is factually consistent with the reference, penalizing hallucinations. Best for open-ended generation where correctness depends on factual consistency rather than exact wording.
- **Custom Lambda** — your own scoring logic as a Lambda function. You can use an existing registered evaluator or create a new one.

- If Exact Match → register `scripts/exact_match_scorer.py` as the evaluator via `references/create-reward-function.md`. This is a ready-to-use implementation, not a template — no customization needed, but run its Step 3b check before registering. Then return here and proceed to Step 5.
- If SQuAD F1 → register `scripts/squad_f1_scorer.py` as the evaluator via `references/create-reward-function.md`. This is a ready-to-use implementation, not a template — no customization needed, but run its Step 3b check before registering. Then return here and proceed to Step 5.
- If Faithfulness → this is an LLM-as-a-Judge scorer that requires a judge model selection. Do the following:
  1. Read `references/supported-judge-models.md` for the canonical list, selection guidance, and validation steps.
  2. Before presenting options, run the validation checks from the reference doc against the user's account and region. Only include models that pass all checks.
  3. Build the cases of the Step 3b check of `references/create-reward-function.md`. Ask the user to choose the judge model between the models that passed, saying that the faithfulness scorer uses an LLM judge to evaluate factual consistency, and, in the same ask, how many cases the check runs, each a billed call of the chosen judge. Their choice approves the run.
  **EXTREMELY IMPORTANT: NEVER recommend or suggest any particular model. YOU ARE ALLOWED ONLY to display the list of models.**
  4. Once the user selects a judge model, copy `scripts/faithfulness_scorer.py` into the project scripts directory and replace the `[JUDGE_MODEL_ID]` placeholder with the user's chosen model ID. Use the `directory-management` skill to determine the correct directory for storing scripts.
  5. Run the check, then deploy it as a Lambda function per that file's Step 5, and register it as a SageMaker Hub Evaluator by its Lambda ARN with `code_templates/register_reward_function.py`. The faithfulness scorer emits five `number` metrics, so its `OUTPUT_METRICS` has one entry each: `faithfulness` and `supported_claims` are `higher_is_better`, and `unsupported_claims`, `fabricated_claims`, and `evaluation_error` are `lower_is_better`, all with `RequiresGroundTruth` true. For example, the `faithfulness` entry is `{"Name": "faithfulness", "Type": "number", "Direction": "higher_is_better", "RequiresGroundTruth": True}`.

     Use the `directory-management` skill to resolve the scripts path.
  6. **Important**: Inform the user that the **Lambda's** execution role needs `bedrock:InvokeModel` permission for the chosen judge model, and that the local check needs credentials that carry it. Without it every case comes back with `evaluation_error` at `1`, which looks like a scoring bug rather than a permissions one.
  7. **Important**: Inform the user that if the judge model cannot be invoked (throttling, permissions, downtime), the scorer returns `aggregate_reward_score: 0.0` with an `evaluation_error` metric set to `1`. They can filter on `evaluation_error == 1` in the results to distinguish infrastructure failures from legitimately low faithfulness scores.
  Then return here and proceed to Step 5.
- If custom Lambda → read `references/custom-lambda-scorer.md` and follow its instructions to resolve the evaluator. Then return here and proceed to Step 5. You MUST follow these instructions before moving on.

### Step 5: Validate dataset format

IMPORTANT: you MUST validate that dataset, to ensure that it is the correct format. Note that there are precise requirements based on model and evaluation type, so you cannot skip this step. Validate the dataset from Step 3: the converted copy, if Step 3 converted it.

Reference the **dataset-quality** skill to perform this validation.

### Step 6: Determine evaluation scope

For this step, you need to know **which model(s) to evaluate.**

If the scope is already set, confirm and move on. Otherwise, ask:

> "Would you like to evaluate:
>
> - **Fine-tuned model only**
> - **Base model only**
> - **An already-deployed SageMaker endpoint**
> - **Both the fine-tuned and base model, with a comparison**

⏸ Wait for user approval.

Each model in scope becomes one candidate form from `../overview.md` § *Choosing the candidate*. A
comparison (fine-tuned and base) is two jobs — one per model, same criterion and dataset — whose verdicts you
compare.

### Step 7: Resolve Model Package ARN

**This step only applies if the evaluation scope includes the fine-tuned model (fine-tuned only, or the comparison, in Step 6).** Otherwise, skip to Step 8.

For this step, you need: **the Model Package ARN of the fine-tuned model.**

If you already have it from prior context, confirm with the user and move on. Otherwise, ask:

> "What's the Model Package ARN (or group name) of your fine-tuned model?"

If they provide a group name, resolve the ARN with `aws sagemaker list-model-packages --model-package-group-name <group> --sort-by CreationTime --sort-order Descending`. Use the latest version's `ModelPackageArn`.

**Validate the resolved ARN:**

- Must look like: `arn:aws:sagemaker:REGION:ACCOUNT:model-package/NAME/VERSION`
- If it's a group ARN (`:model-package-group/`), resolve to a package ARN with `aws sagemaker list-model-packages --model-package-group-name <group> --sort-by CreationTime --sort-order Descending`. Use the latest version's `ModelPackageArn`.
- If it contains `:model-package/` but does NOT end with a version number (e.g., `/1`), resolve it: extract the group name and use `list-model-packages`.
- If it contains `/DataSet/`, `/TrainingJob/`, or other non-model-package resource types, flag it: "That looks like a [Dataset/TrainingJob] ARN, not a model package ARN. Could you double-check?"
- Verify it exists with `aws sagemaker describe-model-package --model-package-name <arn>`. If this fails, tell the user the ARN wasn't found and ask them to double-check.

The package ARN fills `[INPUT_MODEL_PACKAGE_ARN]`. The template also needs the base model the package was trained from in `[MODEL_ID]`; take it from the `describe-model-package` response or the training job, and confirm it with the user.

**Model from a Training Session:** validate the source first as `training-sessions-source.md` describes.

### Step 8: Resolve base model

**This step only applies if the evaluation scope includes the base model or an endpoint (base model only, endpoint, or the comparison, in Step 6).** If the user chose fine-tuned only, skip to Step 9.

For a **base model** (base model only, or the base side of the comparison): start from its JumpStart model ID (e.g., `meta-textgeneration-llama-3-2-1b-instruct`) — from the fine-tuned model's lineage in comparison mode, otherwise from context or by asking:

> "What's the JumpStart model ID of the base model you'd like to evaluate?"

Resolve its live Hub document and access status as described in `../overview.md` § *Choosing the candidate*.
For an open model, use its hub-content Model ARN — never the bare ID — as `[MODEL_ID]`.
For a gated model, follow the `model-deployment` JumpStart workflow, wait for the endpoint to reach
`InService`, then use its ARN as `[ENDPOINT_ARN]` and leave `[MODEL_ID]` empty.

For an **already-deployed endpoint** (endpoint): you need the endpoint ARN. Ask for the endpoint name if needed and read `EndpointArn` from `describe-endpoint`. It fills `[ENDPOINT_ARN]`, with `[MODEL_ID]` left `""`.

### Step 9: Resolve IAM role ARN

For this step, you need: **an IAM role ARN with permissions for evaluation.** The permissions depend on the candidate; `../overview.md` § *Execution role permissions* lists them. An open base-model or fine-tuned candidate provisions a GPU endpoint for the run and can take over an hour; tell the user. A gated base model already uses the endpoint deployed in Step 8.

If the IAM role ARN is already set, confirm with the user and move on.

If not, but you know the training job name, look up the role from that training job, since it should be a suitable role:

- Run `aws sagemaker describe-training-job --training-job-name <name> --query RoleArn`.
- Confirm with the user.

If you don't have either, ask:

> "What IAM role ARN should I use for the evaluation job?"

**Important:** Whichever scorer the user chose, the IAM role must also have `lambda:InvokeFunction` permission for the scorer's Lambda function. Mention this to the user:

> "Note: this role needs `lambda:InvokeFunction` permission for the scorer's Lambda function. Does your role have that?"

If the role is missing that permission, attach the following as an **additional policy on the evaluation IAM role from this step** (the role passed to the evaluation job) — scoped to the specific scorer function, and do **not** grant `lambda:InvokeFunction` on `Resource: "*"`. Give the user this template and have them replace the placeholders with their scorer function's region, account ID, and name:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InvokeCustomScorerLambda",
      "Effect": "Allow",
      "Action": "lambda:InvokeFunction",
      "Resource": "arn:aws:lambda:<region>:<account-id>:function:<scorer-function-name>"
    }
  ]
}
```

The `Resource` must be the ARN of the single scorer Lambda used for this evaluation. If the scorer function is published with a version or alias, append it to the ARN (e.g. `:function:<scorer-function-name>:<alias>`). Never widen `Resource` to `*` or to all functions in the account.

If the scorer calls a judge model, `bedrock:InvokeModel` belongs on the **Lambda's own**
execution role, not this one — see `create-reward-function.md` § *Prerequisites*.

### Step 10: Resolve AWS Region

For this step, you need: **the AWS region for the evaluation job.**
If the region is already set, confirm and move on. Otherwise, ask.

### Step 11: Resolve S3 output path

For this step, you need: **an S3 path for evaluation output.**
If the output path is already set, confirm and move on. Otherwise, ask.

### Step 12: MLflow app

Resolve `[MLFLOW_APP_ARN]` per its row in the placeholder mapping of `../overview.md` § Emitting the template. Once the app is known, say which grants the role from Step 9 needs on it and its artifact store (`../overview.md` § *Execution role permissions*).

### Step 13: Final Checks

Before moving on, make sure the dataset format was validated in Step 5 and, for a custom Lambda, that it passed the smoke test in `create-reward-function.md` Step 4 and that the user agreed with its scores.

### Step 14: Confirm configuration

Summarize everything and ask for approval:

> "Here's the evaluation setup:
>
> - Task: [task]
> - Dataset: [path] ([DataSet ARN] when `[DATASET_ARN]` is set)
> - Scorer: [Exact Match / SQuAD F1 / Faithfulness / Custom Lambda ARN]
> - Model: [Model Package ARN + base model / JumpStart hub-content Model ARN / endpoint ARN]
> - Evaluation scope: [fine-tuned only / base only / endpoint / both with comparison]
> - IAM role: [ARN]
> - Region: [region]
> - S3 output: [path]
> - MLflow app: [name] ([ARN]) / none yet: the project creates one
>
> Does this look right?"

⏸ Wait for user approval.

### Step 15: Generate code

Read `../../code_output_guide.md` for output format rules.

If no project directory exists, activate the **directory-management** skill to set one up.

Custom Scorer runs on GenAI Evaluation, which routes the score through a registered `EvaluationCriteria` rather than a raw scorer parameter. `EvaluationCriteria` is mandatory for this flow: the criteria's `CustomBenchmark.Scorers` name the reward functions that produce the scores, and the job applies that criteria's conditions to decide the result. Do not run without a registered criteria. If the project has none yet, author and register one first, with a bar or, for scores only, without one (see `eval-criteria-input.md` and the `eval-criteria` skill), then use the resulting criteria ARN here.

Read `code_templates/genai_evaluation_sdk.py`, substitute the collected values (including the registered criteria ARN into `[CRITERIA_ARN]`) into the placeholders, and write the cells. Fill the candidate per Steps 7-8: `[INFERENCE_PROVIDER]` is `SAGEMAKER` for a fine-tuned package (`[INPUT_MODEL_PACKAGE_ARN]` plus its base `[MODEL_ID]`), an open base model (`[MODEL_ID]` = the hub-content Model ARN), or an endpoint including a deployed gated base model (`[ENDPOINT_ARN]`, `[MODEL_ID]` = `""`), and `BEDROCK` for a Bedrock model id in `[MODEL_ID]`; leave the unused ones `""`. Leave `[JUDGE_MODEL_ID]` as `""` — a judge called by the scorer Lambda is configured in the Lambda, not here — unless the criteria also has a `BuiltInEvaluator` or `RewardPrompt` scorer: then set it as `eval-criteria-input.md` Step B says. For a comparison, emit one filled template per model. The template uses `# Cell N: Label` markers — each marker starts a new notebook cell, with everything between one marker and the next becoming that cell's content.

### Step 16: Post-generation

The template runs its cells in order: configure, build the evaluator, submit the GenAIEvaluation job, wait for completion, read aggregate scores, read the criteria verdict, and save the resume manifest.

**Notebook mode:**

```
To run:
1. Cell 1 — configuration
2. Cells 2-3 — build the evaluator and submit the job
3. Cell 4 — waits for the job to reach a terminal status
4. Cells 5-6 — aggregate scores and the criteria verdict
5. Cell 7 — save the resume manifest
```

**Script mode:**

Evaluation can take a while depending on your dataset. Offer the user a choice rather than always blocking:

- **Wait for results (default)** or **fire-and-forget:** run the script as *Running and stopping the job* in `../overview.md` describes.

**Reading results:**

The evaluation runtime writes a run summary record to `run-*/eval_results/_run_summary_record.json` under the job's output prefix; the template's criteria cell reads it through `EXECUTION.run_summary()` and reports the `verdict` (`PASS`, `FAIL`, `NOT_EVALUABLE` or `NONE`), the sample counts (`samples.passed`, `samples.failed`, `samples.not_evaluable`), each `aggregation.<name>` and each `benchmark_pass_condition.<name>`. Aggregate scorer metrics come from the scores cell. A `criteria_status` of `unavailable` means the run summary was not found — surface that rather than reporting a pass. A `criteria_status` of `unevaluable` or `partially_unevaluable` means the job completed but some samples could not be decided (`samples.not_evaluable`), usually because a condition names a metric the scorer does not declare in its `OutputMetrics`; say the bar was not applied to those samples. `eval-criteria-input.md` Step E says how to report the verdict.

## FAQ

**Q: What metrics do I get with Custom Scorer?**
A: Every scorer automatically produces standard NLP metrics (F1, ROUGE, BLEU) alongside your custom scores.

**Q: Does my IAM role need special permissions for Custom Scorer?**
A: Yes — the IAM role needs `lambda:InvokeFunction` permission for the scorer's Lambda function, whichever scorer you choose. The candidate adds its own permissions on top; see Step 9.

**Q: Can I create a new reward function through this skill?**
A: Yes — if you choose Custom Lambda and don't have an existing evaluator, the agent will walk you through creating one from a template and registering it via `Evaluator.create`.

## Nova Model Notes

Custom Scorer evaluation works with Nova models via Custom Lambda.
