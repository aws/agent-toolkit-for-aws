# RLVR Lambda Reward Function Guide

## What Is a Lambda Reward Function?

For RLVR (Reinforcement Learning from Verifiable Rewards) training, a Lambda reward function is an AWS Lambda that evaluates model outputs during training and returns numerical reward scores. SageMaker invokes this Lambda within the training loop to provide learning signals that guide model optimization.

---

## Choosing a Reward Source

Reuse what already scores the task before designing a reward, so that training optimizes the metric the evaluation reports. The agent determines the source from the task's evaluation, taking the first of these that applies, and states which one it took and why:

1. **A deterministic evaluation scorer** (code that compares the response with the gold and calls no model) → [Deriving the Reward from an Evaluation Scorer](#deriving-the-reward-from-an-evaluation-scorer).
2. **Evaluation criteria scored by an LLM judge** (a judge metric in `<project-dir>/specs/metric_plan.md`, or a built-in LLM-as-Judge metric) → RLAIF instead of RLVR, with a reward prompt derived from that judge: *Judge Prompt from Evaluation Criteria* in `references/rlaif_guide.md`. This changes the technique, so recommend RLAIF and confirm it with the user.
3. **A built-in metric that an RLVR preset matches**: the evaluation scores with a built-in benchmark (`model-evaluation/references/benchmark-evaluation.md`), and the `preset_reward_function` hyperparameter offers a preset for the same task. Its allowed values are the enum of `list_hyperparameters(<model>, "RLVR", "LORA").get_info("preset_reward_function")` (Section 1.2.1 of the finetuning overview); with no match, take 4. Set it in the Hyperparameter Overrides cell of `code_templates/rlvr.py` and replace the Register Reward Function cell with `CUSTOM_REWARD_FUNCTION = None`. A preset runs only inside the training job, so it cannot be self-tested locally: where a self-tested reward is required (*Preconditions for RLVR* in `finetuning-technique/references/finetune_technique_selection_guide.md`), take 4.
4. **Otherwise** → [Helping Users Create Custom Reward Functions](#helping-users-create-custom-reward-functions). When evaluation criteria exist, seed Steps 1–3 from them: the metrics, their per-sample definitions, and the thresholds in `<project-dir>/specs/metric_plan.md` (`eval-criteria/references/metric-derivation.md`) say what a good, a partial, and a bad response are.

---

## Reward Payload

The reward payload is the exact string an RLVR training row carries in `reward_model.ground_truth`: the value the reward parses to get the row's gold. This section is its single definition.

- **Shape**: a string. Either the plain gold answer, or a JSON-encoded object when scoring needs more than one value: an `answer` plus whatever the scoring logic reads (accepted alternatives, units, tolerance, sub-answers). It may also carry the row's id and split tag, which the reward ignores. It holds no prompt text and no rationale.
- **Same string as the evaluation gold**: when the reward comes from an evaluation scorer, a row's payload is the string its evaluation row carries as gold (the dataset's `response` field, which the scorer receives as `reference_answer.text`). One parsing function then reads both, and a row scores the same in training and in evaluation.
- **Built per source**: real-train and seed rows get it from their gold through the renderer that builds the evaluation rows; synthetic rows get it from the SDG spec's output schema, which emits the same shape.

---

## Deriving the Reward from an Evaluation Scorer

Use this path when a deterministic evaluation scorer for the task already exists (its source, or the Lambda behind a registered `RewardFunction` evaluator) and RLVR should optimize the metric that scorer reports. The scorer already encodes what a good response is, so it replaces Steps 1–3 below; Steps 4–9 still apply, with these rules:

- **One core, two tails.** Copy the scorer's scoring core (answer extraction, normalization, comparison, sub-metrics) into `lambda_function.py` unchanged. The evaluation scorer keeps its strict tail; the reward adds a shaped tail. Never re-implement the comparison, because a reward that disagrees with the scorer trains toward a different metric. A scorer that calls a model or another API cannot become a reward (Step 6, principle 4); judge-scored tasks go to RLAIF.
- **Handler.** Use the template's `lambda_handler` (Step 6), never the scorer's: an evaluation handler may accept only a bare list, while training sends a bare list, `{"batch": [...]}`, `{"input": [...]}`, or a JSON `body`.
- **Response.** Read it with `sample_response()` of the template's handler section; its docstring gives the lookup order across the training shapes and the evaluation's query/response shape (`model-evaluation/references/custom-lambda-scorer.md`, "Lambda input format"). In a query/response row, `response` holds the gold, never the output.
- **Gold.** Read it where the template's `reward_function()` reads it (`reward_model.ground_truth`, else `reference_answer`), and parse it as the [reward payload](#reward-payload).
- **Same extraction path.** Read a response the way the evaluation does: first the thinking strip the evaluation applies before scoring (in the scorer, `strip_thinking_trace()` of `model-evaluation/scripts/reward_function_source_template.py`), then the copied core. The core alone is not the scorer's path, so a reward without the strip disagrees with the metric on every response that carries a trace; with it, a trace is never scored as the answer and a response that is only reasoning scores as no answer.
- **Empty response.** A sample with no `assistant` message, or an empty one, returns the lowest reward with its metrics and never raises, because the trainer's pre-submit check invokes the reward on the first rows of the training file, which carry no response. The handler's floor for a sample that raises is a safety net, not the path for an expected input.
- **Partial credit.** Map the scorer's sub-metrics (format valid, answer extracted, numeric closeness, per-field matches) onto [0, 1] along the pyramid of Step 5: a strict pass earns the top score and near misses earn graded credit. Report the scorer's strict result as a `Metric` entry, so the training curves show the evaluation metric.
- **Floor and timeouts.** The template's handler gives a sample that raises, or runs past `SAMPLE_DEADLINE_SECONDS`, the reward's floor (`REWARD_FLOOR`) with the error in its `metadata`, so one sample never fails the batch; keep the deadline well below the trainer's reward timeout. The trainer scores an invocation it timed out 0.0, so a shaped reward whose floor is 0.0 scores a timeout like a failed sample. A reward with another floor puts timeouts mid-scale: then the trainer timeouts that `scripts/rl_curves.py` flags (`flags.reward_timeout_flag`) are a reward defect, fixed in a new reward version.
- **Anti-gaming.** Add at least two checks from Step 4 aimed at the scorer's weak spots, such as a length cap, prompt echo, n-gram repetition, or repeated answer markers.
- **Self-test before registering.** Beyond Step 7, run these checks, keyed in the result by the names given:
  - `gold`: the gold response of every rendered training row earns the maximum reward.
  - `empty_response`: a sample with no response scores without an error.
  - `envelope`: the same samples return the same scores in each envelope the handler accepts.
  - `isolation`: a batch with a non-object sample between two valid ones returns `statusCode` 200, the floor with `metadata.error` for that sample, and the others' own scores.
  - `deadline`: the source, run locally with `reward_function` replaced by one that sleeps past `SAMPLE_DEADLINE_SECONDS`, returns the floor with `metadata.error` for that sample, about one deadline later.
  - `metrics_types`: every result passes `metrics_types_problems()` of the handler section: each `metrics_list[].type` is `Reward` or `Metric`, and exactly one entry is `Reward`. The trainer refuses other types only when training starts.
  - `template_handler`: the handler section is the current template's, copied unchanged but for the values *Critical rules* in Step 6 lets the agent set.

  The result is one JSON object, whose version is the `tested` entry's `version`:
  - `schema_version`: `"1.0"`; a result without it, or without the `envelope` and `template_handler` checks, is stale.
  - `passed`, true only when every check passes.
  - `checks`, keyed by check name, each with its case count (`cases`) and pass count (`passed`), and `skipped: true` for a check that does not apply to the reward. `checks.gold.failed_ids` lists the ids of the rows whose gold missed the maximum.
  - `batch`: the crafted samples, as one bare list in the event shape the handler reads.
  - `cases`: one per sample of `batch`, each with `case_id`, `check`, `index` (its position in `batch`), `expected` (the score or ordering it must get), `score`, and `passed`.

  **Recording.** Every self-test run, a custom reward's Step 7 run included (its score order is the check `ordering`), is recorded through the run-log writer, never in a file: an `analysis` / `tested` entry whose `self_test` field is the whole result, beside `technique`, `version`, `spec` (the source file tested) and `core_sha256` (the sha256 of the source above the HANDLER SECTION marker), with the step and iteration *Run Log* in `directory-management/overview.md` defines. Pass the fields on stdin; the command prints the entry's `id`:

  ```bash
  python3 <skill-root>/references/directory-management/scripts/run_log.py write --project-dir <project-dir> --kind analysis --step <task-name> --iteration <iteration> --status tested --fields-json - <<'EOF'
  {"technique": "RLVR", "version": "1.0.0", "spec": "scripts/lambda_function.py", "core_sha256": "<sha256>", "self_test": {"schema_version": "1.0", "passed": true, "checks": {...}, "batch": [...], "cases": [...]}}
  EOF
  ```

  A later run of the same version, such as the gold check on a new training set or a run after a fix, records a new entry with every check, and the newest is the version's result. Register only a version whose newest result passes, and record an `artifact` / `registered` entry with its ARN, `technique`, and `version`.
- **Agreement gate.** The [agreement check](#agreement-with-the-evaluation-metric) is a hard gate for every reward: the reward is not registered or trained with until it meets that check's gate, on stored predictions, at the bars the agent stated before scoring. It runs once the base model's evaluation has stored predictions.
- **Registration.** Step 9, with the function created as *Creating the Lambda Function* there says. The template passes `role=` explicitly.

---

## Helping Users Create Custom Reward Functions

Tell user: I will now review your use case and data, as well as my own resources, to propose a reward function that you can use to train your model. Review it carefully before starting the training.

### Step 1: Analyze the Use Case

Reward functions are specific to the use case and dataset. Consider the task and data format to understand what constitutes a good output and how to measure it.

1. Review these materials:
   - `use_case_spec.md` — problem description and success criteria
   - Conversation context — the user's goals
   - 20 rows of training data — structure and content of the expected responses

2. Answer these questions internally (involve the user if you need clarification):
   - Given the analysis in (1), what makes a good response? A bad response? A partially correct response?
   - Which aspects of the response can be verified programmatically?
   - Are there specific constraints or formats the output must follow?
   - How would the base model's initial responses during early training likely look?

---

### Step 2: Analyze the Structure of the Response

- Which parts of the response contain the content you want to verify programmatically?
- How are those parts delimited? How can they be parsed?
- How rigid should the extraction patterns be, given the 20 rows of data reviewed?
- Are there special formats to account for (fractions, LaTeX, Unicode, Markdown, etc.)? How do they affect the extraction logic?
- Does the base model include a thinking block in its output?
- Does the use case require changing the model's behavior within the thinking block, or only in the final response?
- If warranted, how can the response format/schema be verified programmatically?
- If there is a ground truth in the data:
  - Does the model's response need to match it exactly?
  - Does a partial match count? If so, how?
  - How can you deterministically decide whether the response is close enough to the ground truth?

---

### Step 3: Plan the Verification Logic

- Write a function that extracts the verifiable parts identified in Steps 1 and 2 from the response.
- Identify the most suitable and performant tools for checking format or schema (e.g., which Python libraries?).
- If you need to validate generated code, write a function that executes it and returns a pass/fail/test result with a corresponding reward score.
- Are there keywords to check for? Which ones, and how many need to be present?
- What is the appropriate similarity function for comparing the response to the ground truth?
- If the response contains a block of text where the choice of words can vary slightly and still be correct, how can you verify that it is similar enough to the ground truth?
- Share the plan with the user and get confirmation before proceeding.

### Step 4: Add Anti-Gaming Checks

Add at least two mechanisms to detect and penalize gaming behavior. Common gaming patterns include:

- **Padding** — inserting filler characters to inflate response length
- **Skipping steps** — jumping to a final answer without showing required reasoning
- **Repetition** — filling length requirements with repeated whitespace or words
- **Dummy content** — using placeholder text instead of genuine answers
- **Echo attack** — repeating the prompt or question back as the answer
- **Nonsense** — producing incoherent or irrelevant text

---

### Step 5: Design the Aggregation Method

If the use case allows, think of rewards as a pyramid where each layer depends on the one beneath it. No credit is given for higher layers until lower ones are fully satisfied.

- **Layer 1 (Foundation) — Structure**
  - Is the output formatted correctly and machine-parsable?
  - Example: If JSON is expected, is it valid JSON? Are all required fields filled?

- **Layer 2 (Core) — Semantics**
  - Is the output factually correct and does it deliver real value?
  - Example: Can generated code pass unit tests? Is the math answer correct?

- **Layer 3 (Polish) — Behavior**
  - Does the output meet operational and safety requirements?
  - Example: Is the response concise? Free from toxic content? Complete?

- **Aggregation**
  - What is the most suitable weighted distribution across these layers and their sub-components?
  - Ensure each component function returns a spread of scores even for low-quality responses. If a component returns 0 for 90%+ of plausible early-training outputs, it will flatten the reward signal and stall learning.
  - Share the reasoning with the user and get confirmation.

---

### Step 6: Write the Function as a Python Script

1. Create a file called `lambda_function.py` in the project's scripts directory.
2. Read the `directory-management` reference to determine the correct directory for storing scripts.
3. Consult the reward function templates for structural reference:
   - Nova 2.0 Lite → `code_templates/nova_rlvr_reward_function_source_template.py`
   - All other models → `code_templates/rlvr_reward_function_source_template.py`

**Critical rules:**

- The template's `lambda_handler` must be copied to `lambda_function.py` exactly as given, together with the rest of its handler section in the open-weights template (the constants and helpers marked HANDLER SECTION). Do not change their signatures or internal logic. In that section set only `REWARD_FLOOR`, the lowest score the reward returns (principle 6 below), and the id key in `sample_id()`, the id field of the rows.
- The chat template used in the example reward functions is correct. `sample_response()` in the open-weights template's handler section extracts the assistant's response from it. Then apply the parsing logic from Step 2 to extract the parts of the response you want to score.
- Do not copy anything beyond the handler section and the assistant-response extraction. The rest of the template is an example that **will not work** out of the box. You **must customize** the reward logic based on the use case and data, as described in Steps 1–5. Copying the template's reward logic without customization will likely produce flat rewards, wasting the user's time and compute budget.

**Code writing principles:**

1. **Provide a learning gradient:** Return diverse scores across the reward's range, with partial credit for partial answers where appropriate — not just its endpoints. Prefer [0.0, 1.0]: its floor, 0.0, is also the score the trainer gives a timed-out invocation.
2. **Verify correctly:** Use actual parsing tools (`json.loads`, `ast.parse`, etc.), not string matching.
3. **Include all necessary imports:** Add every required import statement at the top of the file.
4. **Execute fast:** Complete in <100 ms with no API calls or blocking operations.
5. **Be deterministic:** Same input → same output, always.
6. **Be bounded:** The final score must always fall within the reward's range, at most [-1.0, 1.0]. Clamp it at the end (`return min(1.0, max(0.0, score))` for [0.0, 1.0]), and set `REWARD_FLOOR` in the template's handler section to the range's lower bound.
7. **Comment thoroughly:** Include detailed comments explaining the reward logic.

### Step 7: Test Locally

Test the reward function by executing it against crafted sample data:

1. **Build test input.** Infer the expected Lambda event and response format from the `lambda_handler` function in the appropriate source template. Choose one prompt from the training data reviewed in Step 1. Construct four test events that mimic what SageMaker sends to the Lambda:
   - An **excellent** response — use the response from the data.
   - A **partially correct** response — generate one that gets some things right but misses others.
   - A **bad** response — generate one that is clearly wrong or off-topic, but without gaming.
   - A **gaming** response — generate one that tries to get rewards by gaming.

2. Explain what you are doing and show the user the four responses that you want to test.

3. **Run the function** on the batch, passed on stdin:

   ```bash
   cd <project-dir>/scripts && python3 -c "import json, sys, lambda_function as f; print(json.dumps(f.lambda_handler(json.load(sys.stdin), None), indent=2))" <<'EOF'
   <the batch as JSON>
   EOF
   ```

   A later run of the same version replays the recorded batch from its `tested` entry instead: `cd <project-dir>/scripts && python3 <skill-root>/references/directory-management/scripts/run_log.py list --project-dir .. --id <tested entry id> --get self_test.batch | python3 -c "<the same code>"`.

4. **Verify the output.** Check that:
   - All scores fall within the reward's range, and none is the handler's floor result (a result with `metadata.error`), which means the sample raised or ran past its deadline.
   - The scores follow excellent > partial > bad > gaming.
   - Every result passes `metrics_types_problems()` of the handler section (the `metrics_types` check of *Self-test before registering* in [Deriving the Reward from an Evaluation Scorer](#deriving-the-reward-from-an-evaluation-scorer)).
   - No errors or exceptions occurred.

5. **Show the user** the test inputs, expected score ordering, and actual scores.

6. If the test fails or scores don't match expectations, fix the function and re-run until it passes. Inform the user about what you are doing.

7. **Record** the passing run's result as *Recording* under *Self-test before registering* in [Deriving the Reward from an Evaluation Scorer](#deriving-the-reward-from-an-evaluation-scorer) says. Its `batch` is the four samples.

### Step 8: Check In with the User

- Share the path to the reward function with the user.
- Remind user that this is only a suggestion, and emphasize the need to review the reward function before launching the training. It is up to them to decide if they want to use it, edit it, or choose not to use it.
- Let the user know that the source templates named in Step 6 are also available, if they want to compare your function to them or customize them on their own.

### Step 9: Register the Reward Function in the Finetuning Output

After the reward function is written and tested, generate the registration code from the Register Reward Function cell (**Cell 3**) of `code_templates/rlvr.py`. Add it to the finetuning output as Cell 3, following the format already chosen for this session (notebook or script). It registers the reward with `Evaluator.create(type="RewardFunction", ...)` and sets `CUSTOM_REWARD_FUNCTION` to the evaluator's ARN.

Set `reward_function_source` to the ARN of the function created as *Creating the Lambda Function* below. The path where `lambda_function.py` was saved in Step 6 also works, with these defaults: `Evaluator.create` uploads the file to `s3://sagemaker-<region>-<account>/evaluators/<name>`, outside the run's S3 prefix, and creates a function named `SageMaker-evaluator-<name>-<timestamp>` with the `python3.9` runtime and Lambda's default timeout (3 seconds) and memory (128 MB). A function name allows 64 characters, so that default works only for an evaluator name of at most 28.

Generate an appropriate name for the Evaluator based on the use case and current context.

- Format: lowercase, alphanumeric with hyphens only, 1-63 characters. The name is the `HubContentName` of the `ImportHubContent` call that `Evaluator.create` makes, and that field allows 63 characters.
- Pattern: `[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}`, the `HubContentName` pattern. The service accepts uppercase letters, and this skill uses the lowercase subset.
- End the name with `-reward-scorer`, in lowercase. The reward Lambda takes its name from the evaluator name. The execution role policies permit the Lambda actions on function names that contain `scorer` (the *Name* rule of *Step 5: Deploy the Lambda* in `model-evaluation/references/create-reward-function.md`).
- Include the SageMaker Project id when one is active (`gsm8k-p-1a2b3c4d5e6f-reward-scorer`, 34 characters), for the reason and the overflow rule in `../../eval-criteria/references/evaluation-criteria-schema.md` § *Fields*, `Name`. `Evaluator.create` on a name that exists in the hub adds a version to that evaluator.

#### Creating the Lambda Function

Whenever those defaults do not fit, create the function directly and register its ARN:

- **Name**: `SageMaker-evaluator-<evaluator name>`, with the name rule, the 44-character cap on the evaluator name, and the existing-function check of *Step 5: Deploy the Lambda* in `model-evaluation/references/create-reward-function.md`. The `-reward-scorer` suffix of the Step 9 evaluator name is what keeps `scorer` in the function name.
- **Code**: a zip of `lambda_function.py` (with any module it imports beyond the standard library) uploaded under the run's S3 prefix, for example `<s3_output_prefix>/reward/<version>/lambda_function.zip`.
- **Runtime and limits**: a Python runtime Lambda supports, a timeout of at least 30 seconds, and at least 256 MB of memory.
- **Role**: the role `Evaluator.create` passes (`ROLE_ARN`), which Lambda accepts only when its trust policy names `lambda.amazonaws.com`; otherwise a Lambda execution role that may write CloudWatch logs.
- **Create**: `aws lambda create-function --function-name SageMaker-evaluator-<name> --runtime python3.12 --handler lambda_function.lambda_handler --role <role-arn> --timeout 30 --memory-size 256 --code S3Bucket=<bucket>,S3Key=<key> --tags sagemaker:project-id=<project-id>,sagemaker-studio-agent=true`, the project tag only when a project is active, for the tag meanings and the denial handling of *Step 5: Deploy the Lambda* in `model-evaluation/references/create-reward-function.md`.
- **Self-test the deployed function** before training, in the same self-test run as the local checks: invoke it with the Step 7 batch in every envelope the handler accepts (a bare list, `{"batch": [...]}`, `{"input": [...]}`, and a JSON `body`), each envelope on stdin and the response on `/dev/stdout`, as in `aws lambda invoke --function-name <name> --cli-binary-format raw-in-base64-out --payload file:///dev/stdin /dev/stdout`; a recorded batch pipes in from its `tested` entry (`run_log.py list ... --get self_test.batch`, Step 7). Each envelope returns `statusCode` 200 and the scores of the local run. Invoke it with the `isolation` case too. These invocations are the deployed half of the `envelope` and `isolation` checks, recorded in the same result (*Self-test before registering* in [Deriving the Reward from an Evaluation Scorer](#deriving-the-reward-from-an-evaluation-scorer)).
- **Register**: set `reward_function_source` in Cell 3 to the function's ARN.

The function is a provisioned resource that stays until it is deleted (`aws lambda delete-function`); creating it is confirmed with the user.

---

## Agreement with the Evaluation Metric

This check measures whether a reward orders responses the way the evaluation does. It reuses responses that were already generated and scored, so nothing is regenerated.

- **Rows**: a stratified sample of stored predictions, passes and failures alike, from the base model and from every candidate so far, on training-side rows only, never evaluation rows. The samples are bounded, so the check can run on few passes; state the counts it ran on.
- **Evaluation score**: each row's score from its evaluation, as stored with the predictions.
- **Reward score**: the reward run on the same responses. Run a Lambda reward locally through its `lambda_handler`, as in Step 7, on events in a shape it reads; a derived reward reads the evaluation rows as stored.
- **Measures**:
  - The Spearman rank correlation between the two scores.
  - The pass/fail agreement rate. A row is a reward pass by the reward's strict `Metric` entry or, for a reward without one, by a reward threshold the agent states.
  - The separation: the minimum reward over the rows the metric passes, against the maximum reward over the rows it fails. It holds when the minimum is above the maximum.

  List each disagreeing row with both scores, because those rows are the evidence for the next fix.
- **Gate**: before scoring, the agent states the bar each gated measure must meet.
  - A reward that ranks rows as the metric does is gated on the Spearman correlation and the pass/fail agreement.
  - A shaped reward is gated on the pass/fail agreement (default at least 0.99 per model) and on separation per model. A shaped reward is one whose tail ranks rows that the metric scores equally, such as a format layer. Its Spearman correlation is still reported but gated only on the init model's responses or on rows the tail does not re-rank, because the tail lowers it by design.
- **Report**: the `agreement` field of a `tested` entry of the version, recorded through the run-log writer like a self-test result (*Self-test before registering* in [Deriving the Reward from an Evaluation Scorer](#deriving-the-reward-from-an-evaluation-scorer)), in the self-test's entry or one of its own; never a file. It is an object with these fields:
  - `shaped`, `bar` (the stated bars), and `rows`. The object records no version: it is the `tested` entry's.
  - `overall` and `per_model`, each with `rows`, `spearman`, `pass_fail_agreement`, and `separation` `{min_reward_on_passes, max_reward_on_fails, separated}`.
  - `spearman_gate_rows`: the rows the Spearman bar applies to (`all`, `init_model`, or `not_reranked`).
  - `passed`, and `disagreements` (each with the row id, model, evaluation score, and reward score).
