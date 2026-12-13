# Create Reward Function

Help the user create and register a Lambda reward function as a SageMaker Hub Evaluator. Run this
workflow once for each code-check Lambda in `specs/metric_plan.md`. A custom judge metric is a
`RewardPrompt` evaluator instead: `create-reward-prompt.md`.

## Prerequisites

- The caller must know the base model being used (for template selection).
- The data sample Step 4 reads, or a few rows of the evaluation dataset.

## Workflow

### Step 1: Copy Template to Project

Select the reward function template by model:

- **Nova models** → `scripts/nova_reward_function_source_template.py`
- **All other models** → `scripts/reward_function_source_template.py`

Copy the selected template as `lambda_function.py` into the project's scripts directory.

- Read the `directory-management` reference to determine the correct directory for storing scripts.

### Step 2: Generate Code

Generate the `Evaluator.create` registration code. Follow the [`code_output_guide`](../../code_output_guide.md) reference for output format (notebook cell or script section depending on user preference or environment). Start from `code_templates/register_reward_function.py`, the full registration template, and set `LAMBDA_ARN` to the ARN of the deployed scorer Lambda from Step 5. When the user brings their own function, check its name against Step 5 first, and write no registration code for a function whose name the execution role cannot invoke. `Evaluator.create` registers that existing function by ARN; do not pass a local file path, which would make the SDK deploy a second Lambda itself.

`output_metrics` makes the evaluator an `AWS/Evaluator` v2.1.0 document, which is what an `EvaluationCriteria` v0.1.0 scorer must be: the criteria's conditions and aggregations reference these names, and Hub rejects a criteria whose scorer declares no `OutputMetrics`. Fill `OUTPUT_METRICS` in that template from `specs/metric_plan.md`, one entry per scorer metric:

```python
OUTPUT_METRICS = [
    {"Name": "accuracy", "Type": "number", "Direction": "higher_is_better", "RequiresGroundTruth": True},
]
```

The entry's fields:

- `Name`: the plan's exact `snake_case` metric name, one entry per metric this Lambda emits, gated or not (`../../eval-criteria/references/metric-derivation.md` Step 4), up to 10. The plan's names are the metric contract; the Lambda's `metrics_list`, this list and the criteria's expressions all use them.
- `Type`: `number`, or `categorical` for `label`. `Direction`: `higher_is_better` or `lower_is_better`.
- `Description` (optional): what the metric measures and its scale.
- `RequiresGroundTruth`: `False` for a metric computed from the prompt and response alone, otherwise `True`. Hub treats an unset value as `True`. Online evaluation of a deployed endpoint runs only a scorer whose metrics set it to `False`.

Remember to set an appropriate name for the Evaluator by yourself in the above code, based on the use case and the current context.

- Format: lowercase, alphanumeric with hyphens only, 1-63 characters. The name is the `HubContentName` of the `ImportHubContent` call that `Evaluator.create` makes, and that field allows 63 characters.
- Pattern: `[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}`, the `HubContentName` pattern. The service accepts uppercase letters, and this skill uses the lowercase subset.
- End the name with `-scorer`, in lowercase. The Step 5 scorer Lambda takes its name from the evaluator name. The execution role policies permit the Lambda actions on function names that contain `scorer`.
- Include the SageMaker Project id when one is active (`contract-nli-p-1a2b3c4d5e6f-scorer`, 34 characters), for the reason and the overflow rule in `../../eval-criteria/references/evaluation-criteria-schema.md` § *Fields*, `Name`. `Evaluator.create` on a name that exists in the hub adds a version to that evaluator.

### Step 3: Customize the Lambda

**If `specs/metric_plan.md` exists, it already specifies this scorer's metrics** — the exact `metrics_list` names, each metric's per-sample definition, the conditional-emission rules, `label` when the plan aggregates a predicted class, the format-validity metric, and the `aggregate_reward_score` weighting. When the plan has a gaming metric, compute it last, after the parsing and every other check. Fill the TODOs from the plan rather than re-deriving, score only the metrics the plan names (remove every template example that computes none of them), and keep every emitted metric name **character-identical** to the plan — they are the CEL variables the eval-criteria bar gates on, so any mismatch breaks the comparison.

Keep what reads the inputs of online evaluation when you customize: the INPUT SHAPES block at the end
of the template and its calls in `reward_function()` and `lambda_handler()`.

**Reasoning traces are stripped before scoring, by default.** A trace left in the response
defeats an answer-delimiter regex — a model that rehearses `Answer:` mid-thought makes the
regex match its discarded guess — and inflates every length-sensitive check. Every scorer in
`scripts/` except `nova_reward_function_source_template.py` applies `strip_thinking_trace()` to the model response before anything reads it. Keep
it in `lambda_function.py`, and set `STRIP_THINKING = False` only when the plan records
`score reasoning`: the metric scores the **reasoning itself** rather than the answer.

**Numeric answers: ask first.** When a metric scores a final numeric answer, ask the user how the scorer should normalize the answer before comparing it with the gold, before writing any of the Lambda, even when the user asked you to write the scorer. Skip a form only when the user has already said how to treat it; the plan's tolerance, its format rules and its examples do not settle these. Ask about each of these by name:

- text before or after the number in the answer's place (`the answer is 12`, `12, from line 3`): ignored, or a wrong answer;
- measurement units, including but not limited to distance, weight and mass, height, volume, speed, and degrees of temperature or angle: whether the answer must carry one, whether one left out is still correct, and whether different spellings or symbols of the same unit are the same answer (`km` and `kilometers`, `°C` and `degrees Celsius`);
- imperial and metric variants of the same quantity (`5 miles` and `8.05 km`, `2 lb` and `0.91 kg`): converted and accepted, or a wrong answer;
- currency symbols, codes and names (`$`, `USD`, `dollars`): the same answer or not;
- percent and fraction forms of the same value (`50%` and `0.5`): the same answer or not.

Do not write the parser with defaults and ask the user to confirm them afterwards. Write the answers into the correctness metric's Measures cell in `specs/metric_plan.md`, and normalize the answer that way before comparing it with the gold.

⏸ Wait for the user.

Then fill the TODOs of `lambda_function.py` from the plan and those answers: the helper functions, input parsing, scoring logic, score computation and return statement. The user agrees with the scores in Step 4.

### Step 3b: Check that the function works

Run the Evaluator Self-Test of `scorer-self-test.md` on `lambda_function.py`, layer by layer. Save its events to `/tmp/selftest_events.json` and run the one-line command of Step 4 with that path in place of `/tmp/smoke_events.json`. Note each case's expected result before running. Fix a Lambda written in this workflow until every check that applies passes, for at most three rounds of fixes. When checks still fail after the third, show the user the failing cases and what you changed, and ask whether to keep fixing, change the plan's definition of the metric, or use the Lambda as it is. Such a Lambda makes no judge call, so its cases cost nothing; a scorer that calls a judge is a ready-made one, which is not edited. A scorer used as it is (Exact Match, SQuAD F1, or the user's own) is not edited: follow the rule for it in `scorer-self-test.md`. When a fix changes how a metric is scored from what the plan says, name the change in the Step 4 ask.
### Step 4: Smoke-test the Lambda locally

Before registering, run `lambda_function.py` on examples from the data, and on responses written to reach the cases the data does not, to catch import, input-parsing, return-shape, and scoring bugs in seconds rather than after a billed (~25–60 min) job.

**Run the smoke test as a single inline `python3 -c` command. Do NOT create any test file.** It will feel natural to write a `test_lambda_function.py` (or `smoke_test.py`) helper — do not. No test `.py` file gets written to disk, and no test code is appended to `lambda_function.py` (it is uploaded verbatim as the scorer, so any test code would ship with it). The smoke test is a throwaway shell one-liner and nothing else. This keeps the scorer file pristine and leaves no stray scripts in the user's project.

**Pick real examples from the data sample.** Use the file named by `sample_file` in the run log's `derive-evaluation-criteria` artifact entry with status `created`. Take one row for each label class, and for each other type of response you can tell apart in the sample, such as a list answer, a numeric answer, or an empty one; the classes are the labels in `manifests/data_profile.json` when there is one. Without a data sample, take a few rows from the top of the evaluation dataset (don't load the full dataset).

**Build the events from the rows**, in the per-model input shape `custom-lambda-scorer.md` gives (OSS body is a JSON string; Nova body is a parsed list); the evaluation dataset itself is not converted here. From each data-sample row, take the gold answer from the target field, the input fields for the query, and the metadata the scorer reads, such as the task key of a per-task metric. When the scorer reads the query, add the system prompt at the start of the user turn, or in the `system` field when the `placement` recorded in the `system_prompt` field of the run log's `derive-evaluation-criteria` decision entry is `system_turn` (`../../eval-criteria/references/system-prompt-decision.md`). Keep each row's `id` and metadata (`metadata`, or `extra_info` in verl). For a scorer built from a source template (Step 1), also build the online inputs of one real row (`custom-lambda-scorer.md`, "Online evaluation input"): its query and response as a span and as a `query`/`model_response` row, neither with a reference, and a span with no response.

**Choose the responses.** For each real row, the response is its ground-truth answer. Then add invented responses on those rows for the cases the sample does not show, one per case that the plan's metrics score differently: a wrong answer, a partly right one where a metric gives partial credit, a response that breaks the format the format-validity metric checks, a response that shows the gaming behavior the plan's gaming metric checks, beside a correct response that does not game, a reasoning trace before the answer, an empty response, and rows on both sides of each conditional metric. Before running, note the score each example should get under `specs/metric_plan.md`. Save the list of events to `/tmp/smoke_events.json`. Then import the handler unmodified (via `sys.path`) and invoke it on those events with a one-line command:

```bash
python3 -c "import sys, json; sys.path.insert(0, '<project-dir>/scripts'); from lambda_function import lambda_handler; print(json.dumps([lambda_handler(e, None) for e in json.load(open('/tmp/smoke_events.json'))], indent=2))"
```

Check each result: `statusCode == 200`, plus `id` / numeric `aggregate_reward_score` / list `metrics_list` in the body, and `label` on every row when the plan aggregates it. An entry with `errorCode` in place of a score passes with its `id` only where it is the expected result: for a span with no response and, for a scorer whose every metric needs the reference, for rows with no reference, the two online inputs among them (`REFERENCE_REQUIRED`); a default score in its place is the failure. Any other scorer's entries for the two online inputs leave out the metrics that need the reference. If any fail, fix `lambda_function.py` and re-run; name in the ask below any fix that changed how a metric is scored.

**Check the results with the user.** Show every example: the query, the actual response text being graded, whether it is a real row or an invented response and the case it stands for, the score you expected, and the score each metric and `aggregate_reward_score` received. Ask the user whether they agree with the scores, or whether any example should have scored differently.

⏸ Wait for the user.

When the user agrees, deploy the scorer (Step 5). When they do not, work out why the score differs from what they expect. If the plan's definition of the metric is what they disagree with, revise `specs/metric_plan.md` with them as `../../eval-criteria/references/metric-derivation.md` describes, and update the Lambda to match. If the Lambda does not compute what the plan defines, fix `lambda_function.py`. Then run this step again.

### Step 5: Deploy the Lambda

If the user already has the scorer deployed as a Lambda function, ask for its ARN (`arn:aws:lambda:<region>:<account-id>:function:<name>`) and skip this step. The evaluation job invokes that function with the execution role, so its name contains `scorer`, `SageMaker`, `sagemaker` or `Sagemaker` (the *Name* rule below). When the name contains none of these, tell the user that the role cannot invoke the function. Ask whether to deploy the scorer under a name that the *Name* rule permits. Do not register that function, and do not offer an IAM grant on it as the other option: a grant on a user's own function is outside this workflow, and the registration would pass while the job fails.

Otherwise deploy the smoke-tested `lambda_function.py` with the AWS CLI, in the same region as the evaluation job. The function takes an execution role that Lambda can assume (trust principal `lambda.amazonaws.com`). When the role resolved in `sdk-getting-started/references/execution-role-setup.md` trusts `lambda.amazonaws.com`, offer it as the default and ask only for a different role. Otherwise ask the user for a role ARN. Do not create one. When this step deploys `scripts/faithfulness_scorer.py` for `custom-scorer-evaluation.md`, the role also carries `bedrock:InvokeModel` for its judge model.

**Name.** `<function-name>` is `SageMaker-evaluator-<evaluator-name>`: the Step 2 evaluator name behind the prefix the SageMaker SDK gives the functions it deploys. The execution role policies permit the Lambda actions by function name. The managed policies [`AmazonSageMakerModelCustomizationCoreAccess`](https://docs.aws.amazon.com/aws-managed-policy/latest/reference/AmazonSageMakerModelCustomizationCoreAccess.html) and [`AmazonSageMakerFullAccess`](https://docs.aws.amazon.com/aws-managed-policy/latest/reference/AmazonSageMakerFullAccess.html) permit `lambda:CreateFunction`, `lambda:GetFunction`, and `lambda:InvokeFunction` on names that contain `SageMaker`, `sagemaker` or `Sagemaker`. The SageMaker Studio Agent execution role policy permits `lambda:CreateFunction`, `lambda:TagResource`, `lambda:GetFunction`, `lambda:UpdateFunctionCode`, and `lambda:InvokeFunction` on names that contain lowercase `scorer`. The prefix satisfies the managed policies, and the `-scorer` suffix of the Step 2 evaluator name satisfies the Studio Agent policy. These name scopes can change, and the policy pages are the reference. A function name allows 64 characters, so the evaluator name in it is at most 44. Shorten the use-case part, and keep the project id and the `-scorer` suffix, as the Step 2 overflow rule says. `SageMaker-evaluator-contract-nli-p-1a2b3c4d5e6f-scorer` has 54 characters. The evaluator name `clinical-trial-eligibility-screening-p-1a2b3c4d5e6f-scorer` (58) is too long: shorten it to `clinical-eligibility-p-1a2b3c4d5e6f-scorer` (42).

**One function per scorer version.** Every deploy creates a new function. Never run `update-function-code` or `update-function-configuration` on an existing function, whoever owns it and whatever its tags say. A registered evaluator version names its function by an ARN that does not change, so new code on that function changes the scores of every evaluator version that names it, in this project or another.

**Existing function.** Give the user the `create-function` command below, with no lookup ahead of it: `create-function` never replaces a function. A `ResourceConflictException` from it means the name is taken. Create the function under the name with `-2` added, then `-3`, until one is free, keeping the whole name within its 64 characters. A scorer that changes later is deployed the same way, under the next free name. `aws lambda get-function --function-name <function-name> --region <region> --query Configuration.CodeSha256 --output text` returns the hash of the deployed code (`scorer-self-test.md`).

**Deploy.** Pass `--tags sagemaker:project-id=<project-id>,sagemaker-studio-agent=true` to `create-function`. The project tag records which project created the function. The `sagemaker-studio-agent=true` tag marks the function as one that the agent created. The tags grant no permission and never permit an update. The function name grants the permission.

```bash
cd <project-dir>/scripts && zip -j lambda_function.zip lambda_function.py
aws lambda create-function \
  --function-name <function-name> \
  --runtime python3.12 \
  --handler lambda_function.lambda_handler \
  --role <lambda-execution-role-arn> \
  --zip-file fileb://lambda_function.zip \
  --timeout 60 \
  --tags sagemaker:project-id=<project-id>,sagemaker-studio-agent=true \
  --region <region> \
  --query FunctionArn --output text
aws lambda wait function-active-v2 --function-name <function-name> --region <region>
```

**No active project.** Pass `--tags sagemaker-studio-agent=true` alone.

**Denied.** An `AccessDeniedException` on `lambda:TagResource` means the role cannot tag functions. Show the user the error. Say that a function created without `--tags` carries no project tag, so nothing on the function records which project created it. Ask whether to create the function without `--tags` or to stop. ⏸ An `AccessDeniedException` on `lambda:CreateFunction` means the role lacks the permission for this name. Show the user the error and the function name, and stop. Name the policy the role lacks, and ask the user who administers the role. Leave the IAM change, the policy reads, and every other command to the user. Do not probe other functions, and do not write a troubleshooting plan of IAM reads, policy documents, or other credentials to run the create with. Do not run `update-function-code` on an existing function instead (*One function per scorer version*).

The printed `FunctionArn` is the `lambda_arn` for the Step 2 registration code. A changed scorer gets a new function, and its ARN is registered as a new evaluator version.

## Output

The output of this workflow is a reference to `evaluator.arn`, which only resolves to a concrete ARN string once the generated `Evaluator.create` code is executed.

- **model-evaluation (default):** place the `Evaluator.create` code as the first section of the evaluation code (whether notebook or script) so subsequent sections reference `evaluator.arn` as a variable — the notebook/script runs end to end, so no concrete string is needed up front.
- **eval-criteria:** needs the concrete ARN *string* embedded in a static JSON file, so that caller must execute the registration and capture the printed ARN first — see `../../eval-criteria/references/evaluator-resolution.md`.

## References

- `code_templates/register_reward_function.py` — standalone template that registers a deployed scorer Lambda, by its Lambda ARN, as a Hub `RewardFunction` evaluator that declares its `OutputMetrics`, via `Evaluator.create`. Supports both notebook and script mode (per `../../code_output_guide.md`). Fill its four placeholders:
  - `[REGION]` — AWS region to register the evaluator in; must match the region the evaluation job and its criteria live in, since `Evaluator.create` is a regional SageMaker Hub call. Set before the SDK import (the template does this in Cell 2). Example: `us-west-2`.
  - `[LAMBDA_ARN]` — ARN of the deployed scorer Lambda (from Step 5, or the user's existing function when its name passes the Step 5 check). The template rejects anything that is not a Lambda function ARN. Example: `arn:aws:lambda:us-west-2:123456789012:function:SageMaker-evaluator-quality-scorer`.
  - `[EVALUATOR_NAME]` — a short identifier for the Hub evaluator, following the naming format and pattern in Step 2. Example: `quality-scorer`.
  - `[OUTPUT_METRICS]` — the Python list of metric dicts that Step 2 describes, one per metric the Lambda emits. Example: `[{"Name": "accuracy", "Type": "number", "Direction": "higher_is_better", "RequiresGroundTruth": True}]`.
  - Runs in the verified `sdk-getting-started` environment, whose SageMaker Python SDK provides `Evaluator.create` with `output_metrics`.
- `scripts/reward_function_source_template.py` — Lambda source template for open-weights models
- `scripts/nova_reward_function_source_template.py` — Lambda source template for Nova models
- `custom-lambda-scorer.md` — Lambda input/output contracts (used by the Step 4 smoke test)
