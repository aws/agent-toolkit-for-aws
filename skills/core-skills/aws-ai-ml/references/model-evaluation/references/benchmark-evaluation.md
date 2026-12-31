# Benchmark Evaluation

Guide the user through evaluating a model against a standard benchmark. The benchmark runs as the
evaluation job, submitted through `code_templates/genai_evaluation_sdk.py`: the benchmark
supplies the scoring, and **the user supplies the dataset** — their copy of the benchmark's records
in S3. A dataset is required.

## Available Benchmarks

The GenAI Evaluation job supports two benchmarks. Any other benchmark is not available on this path; say so
and offer one of these or a Custom Scorer.

| Benchmark (`PublicBenchmark.BenchmarkId`) | Measures                                                           | Dataset record format                                                                                                       |
| ---------------------------------- | ------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `mmlu_pro`                         | Professional-domain multiple choice (law, medicine, engineering, and more) | The standard TIGER-Lab/MMLU-Pro shape: `question_id`, `question`, `options`, `answer` (the letter), `cot_content`, `category` |
| `gpqa_diamond`                     | Graduate-level "Google-proof" science questions (biology, physics, chemistry) | Pre-rendered rows: `prompt`, `target` (the letter), `domain`, `subdomain` — see below                                       |

`gpqa_diamond` does not accept the raw Hugging Face GPQA columns — a job given them fails with
"No input in dataset". Render each question into one `prompt` string, with the choices in the
order the `target` letter refers to:

```json
{"prompt": "What is the correct answer to this question: <question>\n\nChoices:\n\n(A) <choice>\n(B) <choice>\n(C) <choice>\n(D) <choice>\nLet's think step by step:", "target": "B", "domain": "Physics", "subdomain": "Quantum Mechanics"}
```

Each benchmark emits a primary per-sample metric; for `mmlu_pro` and `gpqa_diamond` it is
`accuracy` (1 for a correct answer, 0 otherwise). Mean it into `benchmark_accuracy` with a
`MetricAggregations` entry and gate that with a `BenchmarkPassConditions` condition such as
`benchmark_accuracy >= 0.70`.

## Workflow

### Step 1: Choose benchmark

If the benchmark is already set — the user named it, or the plan records it — confirm it is one of the two
above and move on.

Otherwise, present the options:

> "Which benchmark would you like to run?
>
> - **MMLU-Pro** — professional-domain multiple choice
> - **GPQA Diamond** — graduate-level science reasoning (biology, physics, chemistry)"

⏸ Wait for user.

### Step 2: Get the dataset into S3

You need **the S3 URI of the benchmark records** — an object such as a `.jsonl` file, or a prefix.
If the user has them already, confirm the URI. Otherwise follow
`../../eval-criteria/references/benchmark-route.md` Step 2 to get them uploaded.

Check a few records against the format in the table above before going further. For `gpqa_diamond`,
if the records carry the raw Hugging Face columns, render them into `prompt`/`target` rows first.

### Step 3: Resolve the benchmark criteria

You need **the hub-content ARN of a registered `PublicBenchmark` criteria** naming the chosen
benchmark, with its bar as a `BenchmarkPassConditions` entry over `benchmark_accuracy` (for example
`benchmark_accuracy >= 0.70`) or with none for the raw score. Follow `eval-criteria-input.md`; when the
project has none, author and register one through `../../eval-criteria/overview.md`, in the
same account and region the job runs in.

### Step 4: Determine evaluation scope

For this step, you need to know **which model(s) to evaluate.**

If the scope is already set, confirm and move on. Otherwise, ask:

> "Which model should take the benchmark?
>
> - **Your fine-tuned model**
> - **A JumpStart base model**
> - **A model already deployed to a SageMaker endpoint**
> - **A Bedrock model**
> - **Your fine-tuned model and its base model, compared**"

⏸ Wait for user.

A comparison is two jobs — one per model, same criterion and dataset — whose verdicts you compare.

### Step 5: Resolve the candidate

Map each model in scope to its candidate form per `../overview.md` § *Choosing the candidate*:

- **Fine-tuned model:** the versioned Model Package ARN into `[INPUT_MODEL_PACKAGE_ARN]` and its
  base model into `[MODEL_ID]`. If the user gives a group name, resolve the latest version with
  `list-model-packages`; validate it as in `custom-scorer-evaluation.md` Step 7.
- **Base model:** resolve the JumpStart model's live Hub document and access status as described in
  `../overview.md` § *Choosing the candidate*. For an open model, put its hub-content Model ARN in
  `[MODEL_ID]` — never the bare id. For a gated model, follow the `model-deployment` JumpStart
  workflow, wait for the endpoint to reach `InService`, then put its ARN in `[ENDPOINT_ARN]` and
  leave `[MODEL_ID]` `""`.
- **Deployed endpoint:** the endpoint ARN into `[ENDPOINT_ARN]`, with `[MODEL_ID]` left `""`.
- **Bedrock model:** the Bedrock id into `[MODEL_ID]` with `[INFERENCE_PROVIDER]` `BEDROCK`.

### Step 6: Resolve IAM role, Region and S3 output path

For each, confirm from context if known; otherwise ask. The role needs the permissions for its
candidate in `../overview.md` § *Execution role permissions*. An open JumpStart base or fine-tuned
candidate provisions a GPU endpoint for the run and can take over an hour; tell the user. A gated
JumpStart base model already uses the endpoint deployed in Step 5.

### Step 7: Resolve the leaderboard ARN and the MLflow app

Resolve `[LEADERBOARD_ARN]` per `tag-propagation.md` § *Leaderboard ARN Tag Propagation* (it may be
`""`) and `[MLFLOW_APP_ARN]` per its row in the placeholder mapping of `../overview.md` § Emitting the template. Once the app is known, say which grants the role from Step 6 needs on it and its artifact store (`../overview.md` § *Execution role permissions*).

### Step 8: Confirm configuration

Summarize everything and ask for approval:

> "Here's the benchmark evaluation setup:
>
> - Benchmark: [mmlu_pro / gpqa_diamond]
> - Dataset: [S3 URI] ([DataSet ARN] when `[DATASET_ARN]` is set)
> - Criteria: [name] — [with a bar: `benchmark_accuracy >= [threshold]` | no bar: raw benchmark score only, no pass/fail verdict]
> - Model: [Model Package ARN + base model / open JumpStart hub-content ARN / gated JumpStart endpoint ARN / endpoint ARN / Bedrock id]
> - Evaluation scope: [fine-tuned / base / endpoint / Bedrock / fine-tuned vs base]
> - IAM role: [ARN]
> - Region: [region]
> - S3 output: [path]
> - MLflow app: [name] ([ARN]) / none yet: the project creates one
>
> Does this look right?"

⏸ Wait for user approval.

### Step 9: Confirm the model's license

Show the model's license and ask the user to accept it, as *Confirming the model's license* in
`../overview.md` says. Never infer acceptance. If the user declines, stop and do not submit.

⏸ Wait for user.

### Step 10: Generate code

Read `../../code_output_guide.md` for output format rules.

If no project directory exists, activate the **directory-management** skill to set one up.

Read `code_templates/genai_evaluation_sdk.py`, fill its placeholders per the **Placeholder mapping**
in `../overview.md`, and write the cells. Leave `[JUDGE_MODEL_ID]` as `""` — a benchmark has no
judge. Set `[SAMPLE_RECORD_COUNT]` to `None` so the full dataset is scored — a benchmark score is
comparable to its baseline only on the whole dataset, and any 1–50 row subsample silently breaks
that comparability (a sample is a smoke test, not a benchmark result). For a comparison, emit one
filled template per model. The template uses `# Cell N: Label`
markers — each marker starts a new notebook cell. Use the template's SDK calls as written rather
than substituting your own implementation.

### Step 11: Post-generation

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

Present the run-or-submit options from the Script Mode → Execution section of
`../../code_output_guide.md`, and run the script as *Running and stopping the job* in
`../overview.md` describes, which also covers checking status and collecting a job.

**Reading results:**

Report the verdict from Cell 6, not the job status: `PASS` or `FAIL` against the bar, with
`metric.accuracy.mean` as the benchmark's accuracy, or `NONE` when the criteria has no bar. If
`criteria_status` is `unevaluable` or `partially_unevaluable`, some samples could not be scored;
say how many rather than reporting the verdict as covering the whole dataset.
