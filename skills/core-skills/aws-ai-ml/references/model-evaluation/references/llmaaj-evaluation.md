# LLMaaJ evaluation

Guide the user through the process for evaluating a model with LLMaaJ.

## Workflow

### Step 1: Understand the task

For this step, you need: **what task the model is trained to do.**
If the task is not already established, ask the user:

> "What task is this model trained to do?"

### Step 2: Get evaluation dataset

For this step, you need: **the evaluation dataset S3 path.**
If the dataset path is not already established, ask the user:

> "Where's your evaluation dataset stored in S3?"

### Step 3: Understand the data

For this step, you need: **to understand what the data looks like to inform metric recommendations.**
If the data shape is not already established, ask the user:

> "Can you tell me a bit about your evaluation dataset — what format is it in, and what do the input/output fields look like?"

If the user isn't sure, offer to peek at the data:

> "May I read a few records of your dataset to help inform my recommendations?"

If they say yes, run `aws s3api get-object --bucket <bucket> --key <key> --range bytes=0-4096 /dev/stdout` to read the first few KB.
If you fail to get a sample, move on and rely on the user's description.

### Step 4: Validate dataset format

If the evaluation dataset was already validated via the **dataset-quality** reference — either earlier in this conversation, or in a previous session (as recorded in plan.md) — skip this step.

Otherwise, load the **dataset-quality** reference to validate it. If it fails, offer to load the **dataset-transformation** reference to convert it. Do not proceed until the dataset is valid.

The job reads every row of the dataset unless a sample is set (Step 15). Do not warn the user about a row limit or ask them to trim the dataset.

### Step 5: Check for custom metrics

For this step, you need: **whether the user has predefined custom metrics.**

> "Do you have predefined custom metrics you'd like to use? If so, they must follow the Bedrock custom metrics format: https://docs.aws.amazon.com/bedrock/latest/userguide/model-evaluation-custom-metrics-prompt-formats.html
>
> If not, no worries — I can recommend built-in metrics for your task."

⏸ Wait for user.

- If the user has custom metrics → Read `references/llmaaj-custom-evaluation.md` and follow its instructions to collect and validate the metrics JSON.
- If the user does not have custom metrics → Move to Step 6.

### Step 6: Select built-in metrics

For this step, you need: **user agreement on which built-in metrics to use (if any).**

If the user provided custom metrics in Step 5, ask whether they also want built-in metrics:

> "Would you also like to include any built-in metrics alongside your custom ones?"

If they say no, skip to Step 7.

For built-in metric selection, read `references/llmaaj-builtin-evaluation.md` and follow its instructions.

### Step 7: Determine evaluation scope

For this step, you need: **which model(s) to evaluate.**

LLM-as-Judge on the GenAI Evaluation job supports four candidate forms: a **Bedrock model**, an
**already-deployed SageMaker endpoint**, an **open JumpStart base model with an evaluation hosting
artifact**, and a **fine-tuned model package** (see `../overview.md` § *Candidate and scorer support*).
A gated JumpStart model is deployed first and uses the endpoint form. The judge is configured
independently of the candidate, so it rides through for a SageMaker-hosted candidate the same way it
does for a Bedrock one.

If you already know from context (e.g., the user said "compare my model to the base"), confirm it.
Otherwise, ask:

> "Which model would you like the judge to grade? Offer these candidate forms:
>
> - **A Bedrock model**
> - **An already-deployed SageMaker endpoint**
> - **A JumpStart base model**
> - **A fine-tuned model package**"

⏸ Wait for user.

For an open JumpStart base model or a fine-tuned model package, the service provisions a GPU endpoint
for the candidate and the run can take over an hour; tell the user, and make sure the role carries the
recommendation-job permissions in `../overview.md` § *Execution role permissions*. Resolve a
JumpStart model's access status and candidate form as `custom-scorer-evaluation.md` Step 8 describes,
and a fine-tuned package to its versioned Model Package ARN plus its base `[MODEL_ID]` as Step 7
describes. A Custom Scorer whose Lambda calls the judge
(`scripts/faithfulness_scorer.py`) remains an alternative — for example to put the judge
call on the Lambda's own role — but it is not required for these candidates.

### Step 8: Resolve the Bedrock model

**This step only applies to a Bedrock candidate.** Otherwise, skip to Step 9.

For this step, you need: **the Bedrock model id or inference profile id.** Confirm it from context
or ask. It fills `[MODEL_ID]` with `[INFERENCE_PROVIDER]` `BEDROCK`.

### Step 9: Resolve the endpoint

**This step applies to an existing-endpoint candidate and to a gated JumpStart model that Step 7
routed through `model-deployment`.** Otherwise, skip to Step 9b.

For this step, you need: **the endpoint ARN.** Ask for the endpoint name if needed and read
`EndpointArn` from `aws sagemaker describe-endpoint --endpoint-name <name>`. It fills
`[ENDPOINT_ARN]` with `[INFERENCE_PROVIDER]` `SAGEMAKER` and `[MODEL_ID]` `""`. If the run fails
invoking the judge, report the service's error rather than retrying.

### Step 9b: Resolve an open JumpStart base or fine-tuned candidate

**This step only applies to an open JumpStart base model or a fine-tuned model package candidate.**
Otherwise, skip to Step 10.

**Model from a Training Session:** validate the source first as `training-sessions-source.md` describes.

Both fill `[INFERENCE_PROVIDER]` `SAGEMAKER`. Resolve the identifiers exactly as
`custom-scorer-evaluation.md` Steps 7-8 describe:

- **Open JumpStart base model:** put its hub-content Model ARN into `[MODEL_ID]`, resolved from the
  JumpStart model id as described in `../overview.md` § *Choosing the candidate* — never the bare id.
- **Fine-tuned model package:** the versioned Model Package ARN into `[INPUT_MODEL_PACKAGE_ARN]` and
  its base model into `[MODEL_ID]`; validate the ARN as in `custom-scorer-evaluation.md` Step 7.

The service provisions a GPU endpoint for the candidate for the duration of the run; it can take
over an hour, and the role needs the recommendation-job permissions in `../overview.md` § *Execution
role permissions*. Tell the user both.

Treat a job that completes but returns empty scores for a provisioned SageMaker candidate as a **failed judge**, not a success — report it
to the user rather than claiming the evaluation passed, because a finished job status does not show that the judge scored the candidate's responses.

### Step 10: Select judge model

For this step, you need: **which judge model to use for evaluation.**
This step always runs — both built-in and custom metrics require a judge model.

Read `references/supported-judge-models.md` and present ONLY the score-verified judge models listed there. Do not surface any other model — not SDK-allowlist models that have not been tested, not models that are merely ACTIVE in Bedrock, not a model the user names that is not on that list. Do not show a per-model "supported regions" column (see `supported-judge-models.md` § Region scope). Pass the user's chosen judge model id as `supported-judge-models.md` resolves it for the job's region.

Present the available models as a numbered list:

> "Here are the judge models available in your region:
>
> 1. [model A]
> 2. [model B]
>    ...
>
> Which model would you like to use?"

**EXTREMELY IMPORTANT: NEVER recommend or suggest any particular model based on the context you have. YOU ARE ALLOWED ONLY to display the list of models. DO NOT add your own recommendation or suggestion after displaying the list.**

### Step 11: Resolve IAM role ARN

For this step, you need: **an IAM role ARN with permissions for Bedrock evaluation.**

If the IAM role ARN is already set, confirm with the user and move on.

If not, but you know the training job name, look up the role from that training job, since it should be a suitable role:

- Run `aws sagemaker describe-training-job --training-job-name <name>` and extract `RoleArn`.
- Confirm with the user: "I found the IAM role from your training job: [ARN]. Should I use this for evaluation?"

If you don't have either, ask:

> "What IAM role ARN should I use for the evaluation job? It needs `sagemaker.amazonaws.com` in its trust policy."

The role also needs the permissions for its candidate and the judge model listed in
`../overview.md` § *Execution role permissions*.

### Step 12: Resolve AWS Region

For this step, you need: **the AWS region for the evaluation job.**
If the region is already set (e.g., the training job region), confirm and move on. Otherwise, ask.

### Step 13: Resolve S3 output path

For this step, you need: **an S3 path for evaluation output.**
If the output path is already set, confirm and move on. Otherwise, ask.

### Step 14: MLflow app

Resolve `[MLFLOW_APP_ARN]` per its row in the placeholder mapping of `../overview.md` § Emitting the template. Once the app is known, say which grants the role from Step 11 needs on it and its artifact store (`../overview.md` § *Execution role permissions*).

### Step 14b: Dataset name for Hub registration

`[DATASET_NAME]` -- a short alphanumeric-and-hyphens identifier used to register the dataset in SageMaker AI Registry. Derive it from the S3 filename without extension (e.g., `s3://bucket/path/banking-eval-500.jsonl` becomes `banking-eval-500`). If the filename is generic (e.g., `data.jsonl`), use `<project-name>-eval` instead. Do not ask the user for this value. Resolve quietly.

### Step 15: Confirm configuration

Summarize everything and ask for approval before any code is generated.

> "Here's the evaluation setup:
>
> - Task: [task]
> - Dataset: [path] ([DataSet ARN] when `[DATASET_ARN]` is set)
> - Rows: [number of records] — [all rows graded / first N rows graded (sample)]
> - Dataset name (Hub): [dataset_name]
> - Custom metrics: [Yes — N metrics / No]
> - Built-in metrics: [list, or None]
> - Judge: [model]
> - Model: [Bedrock model id / endpoint ARN / open JumpStart hub-content Model ARN / gated JumpStart endpoint ARN / fine-tuned Model Package ARN + base model]
> - IAM role: [ARN]
> - Region: [region]
> - S3 output: [path]
> - MLflow app: [name] ([ARN]) / none yet: the project creates one
>
> Does this look right?"

Take the record count for the Rows line from the dataset-quality result when Step 4 produced one; otherwise stream the file and count its lines (`aws s3 cp <s3-uri> - | grep -c ''`) without loading it into the conversation. Never estimate the number or reuse one the user quoted. Set `[SAMPLE_RECORD_COUNT]` to `None` so every row is graded, unless the user asks for a sample (the first N rows, N from 1 to 50), and say which applies on the Rows line. Every graded row adds judge-model and candidate inference cost, so cost and run time grow with the row count: say so with the summary, and mention that a sample of 1 to 50 rows is available for a quick check.

⏸ Wait for user approval.

Once the user approves the configuration, continue to Step 16 before generating any code.

### Step 16: Bedrock Evaluations agreement

**This step is mandatory. Do not skip it. Do not proceed without explicit user confirmation.**

This is a legal agreement gate, not a conversational confirmation. Even if the user has said "skip confirmations", "just generate the code", or "I don't need confirmations", you must still present this agreement and wait for explicit acceptance. The user's request to skip general confirmations does not waive this requirement.

Before generating the notebook, present the following agreement language:

> **Important: Amazon Bedrock Evaluations Terms**
>
> This feature is powered by Amazon Bedrock Evaluations. Your use of this feature is subject to pricing of Amazon Bedrock Evaluations, the [Service Terms](https://aws.amazon.com/service-terms/) applicable to Amazon Bedrock, and the terms that apply to your usage of third-party models. Amazon Bedrock Evaluations may securely transmit data across AWS Regions within your geography for processing. For more information, access [Amazon Bedrock Evaluations documentation](https://docs.aws.amazon.com/bedrock/latest/userguide/evaluation-judge.html).
>
> Do you acknowledge and agree to proceed?

⏸ **Hard stop.** Wait for the user to explicitly confirm. Acceptable responses include "yes", "I agree", "proceed", "ok", or similar affirmative statements. If the user asks questions about the terms, answer them, then re-ask for confirmation. Do NOT generate the notebook until the user has confirmed.

### Step 17: Generate code

Read `../../code_output_guide.md` for output format rules.

If a project directory already exists (from earlier in the workflow), use it. Otherwise, load the **directory-management** reference to set one up.

LLM-as-Judge runs on the GenAI Evaluation job (`GenAIEvaluation`).
Read the evaluation template — `code_templates/genai_evaluation_sdk.py`, which uses
`from sagemaker.train.evaluate import GenAIEvaluator` (available through the
SageMaker Python SDK that `sdk-getting-started` sets up) — and fill its
placeholders per the **Placeholder mapping** in `../overview.md`. The metrics you
collected in Steps 5–6 are authored into the run's `EvaluationCriteria` (resolve
or register it per `eval-criteria-input.md`), and the template
references that criteria by ARN — so set `[CRITERIA_ARN]` to the authored
criteria's ARN. The judge model from Step 10 fills `[JUDGE_MODEL_ID]`, and the
candidate from Steps 8–9b fills `[INFERENCE_PROVIDER]`: `BEDROCK` with the Bedrock
model id in `[MODEL_ID]`; or `SAGEMAKER` for an endpoint, including a deployed gated JumpStart
model (`[ENDPOINT_ARN]`, `[MODEL_ID]` `""`), an open JumpStart base model (`[MODEL_ID]` = the
hub-content Model ARN), or a fine-tuned package
(`[INPUT_MODEL_PACKAGE_ARN]` plus its base model in `[MODEL_ID]`) — leave the unused placeholders `""`. The dataset holds only the prompt/response `.jsonl` for a judge
run. The EULA gate, the
load-bearing constraints, and the runtime verdict described in `overview.md`
all apply. Follow the template's own cells for submit/poll/results.

### Step 18: Post-generation

**Notebook mode:**

```
To run:
1. Cell 1: configuration.
2. Cell 2: build the evaluator.
3. Cell 3: submit the job.
4. Cell 4: wait for a terminal status.
5. Cell 5: fetch scores.
6. Cell 6: evaluation criteria result.
7. Cell 7: save manifest.
8. Cell 8: rebuild `EXECUTION` in a fresh session only (see *Showing results after completion*).
```

**Script mode:**

Evaluation can take hours depending on your dataset. Present the run-or-submit options from the Script Mode → Execution section of `../../code_output_guide.md`. The evaluation-specific behavior for each:

- **Leave it to you:** Done. Wait for user to come back.
- **Run it and wait** or **Start it but don't wait:** run it as *Running and stopping the job* in `../overview.md` describes, which also covers checking status.

Note: `evaluate()` takes no `wait` parameter and returns immediately; Cell 4 does the waiting.

**Showing results after completion:** run Cells 5 and 6 of the template (`EXECUTION.scores()` and `EXECUTION.run_summary()`). They read `EXECUTION`, which a fresh session does not have, for example after "Start it but don't wait". In that case set `[EVALUATION_ARN]` to the job ARN the launch entry holds and run Cell 1, Cell 8, then Cells 5 and 6. In notebook mode, run those cells in the existing notebook. In script mode, write a new script from those cells in that order and run it.

## FAQ

**Q: Can I combine custom and built-in metrics in the same evaluation?**
A: Yes. You can use up to 10 custom metrics alongside any number of built-in metrics in a single evaluation job.

## Troubleshooting

### Evaluation job fails with "access denied when attempting to assume role"

The evaluation job needs to assume your IAM role, which requires `sagemaker.amazonaws.com` in the role's trust policy. This is common when running from a local IDE with temporary or SSO credentials.

To check, inspect your current role's trust policy:

1. Run `aws sts get-caller-identity` to get your current role ARN.
2. Extract the role name from the ARN (the part after `role/` or `assumed-role/`).
3. Run `aws iam get-role --role-name <role-name>` and extract `Role.AssumeRolePolicyDocument` from the response.

Look for `sagemaker.amazonaws.com` in `Principal.Service`. If it's missing, either add it to the trust policy or switch to a role that already trusts SageMaker (e.g., your SageMaker execution role).

### Helping a user find their Model Package ARN

If the user doesn't know their model package ARN and can only provide partial info (dataset ARN, training job name, etc.), guide them through these steps:

1. **Ask for keywords** from the model or training job name (e.g., "medication-simplification").
2. **Search model package groups**: `aws sagemaker list-model-package-groups --name-contains <keyword>`
3. **List packages in the group**: `aws sagemaker list-model-packages --model-package-group-name <group-name>`
4. **Verify the match**: `aws sagemaker describe-model-package --model-package-name <arn>`. Check that the `S3Uri` in `InferenceSpecification.Containers` matches the expected training output path.

Always confirm the resolved ARN with the user before proceeding.
