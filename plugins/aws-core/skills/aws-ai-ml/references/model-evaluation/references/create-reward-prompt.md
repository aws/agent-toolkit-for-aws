# Create Reward Prompt

Register a custom judge metric as a SageMaker Hub `RewardPrompt` evaluator: a judge prompt and the
one metric the judge returns, a number on its rating scale or a class. Run this workflow once for
each custom judge metric in `specs/metric_plan.md`.

## Prerequisites

- `specs/metric_plan.md` with the metric's prompt in its `## Judge metrics` section.
- The data sample named by `sample_file` in the run log's `derive-evaluation-criteria` artifact
  entry, or a few rows of the evaluation dataset.
- A verified environment (`sdk-getting-started`). The local check calls the judge with
  `bedrock:InvokeModel`, and the evaluation job reads the prompt from S3 with its execution role.

## Step 1: Write the prompt file

Write the metric's prompt from the plan, **verbatim**, to `<project-dir>/scripts/<metric_name>_judge_prompt.txt`.
The evaluation job fills it in one pass. It rejects a prompt that is empty, is not UTF-8, or is
larger than 32 KiB, and accepts any placeholders. So the prompt must also, and the Step 2 check
enforces this:

- hold `{{response}}`, the model response: without it the judge never sees the response, and
  the metric grades nothing;
- use no placeholder other than `{{prompt}}`, `{{response}}` and `{{ground_truth}}` (the reference
  answer, empty on a row without one): the job leaves any other one as literal text;
- ask for one JSON object holding the metric's name as the key of its value (a number, or the class
  as a string), optionally with a `reasoning` string.

`RequiresGroundTruth` is `True` when the prompt uses `{{ground_truth}}`, otherwise `False`.

## Step 2: Choose the judge and check the prompt

Read `supported-judge-models.md` and present only the judges listed there. When the run already
has a judge chosen (the `[JUDGE_MODEL_ID]` for the criteria's built-in scorers, or another
`RewardPrompt` evaluator's), offer that one first: the job's one `[JUDGE_MODEL_ID]` grades every
built-in and `RewardPrompt` scorer of the criteria, and one judge across the criteria keeps the
judged metrics comparable.

Build the check cases from the data sample, in a JSONL file such as `/tmp/judge_cases.jsonl`, one
object per case with `case_id`, `prompt` (the row's prompt as the evaluation sends it, with the
system prompt the run log's `derive-evaluation-criteria` decision entry records), `prediction` and
`ground_truth`. Take one real row per label class or answer type, with its ground-truth answer as
the response, and add invented responses for each level of the rating scale and for an empty
response. Note the score each case should get.

Ask the user to choose the judge, and to approve running the check: one billed Bedrock call per
case.

⏸ Wait for the user.

Run it in the `sdk-getting-started` environment, with the region the evaluation job runs in:

```bash
python <skill-root>/references/model-evaluation/scripts/check_reward_prompt.py --prompt-file <project-dir>/scripts/<metric_name>_judge_prompt.txt --cases /tmp/judge_cases.jsonl --metric <metric_name> --metric-type <number|categorical> --judge-model <judge-model-id> --region <region>
```

Add `--temperature <value>` or `--max-tokens <n>` only when the user asked for that judge setting
on their own. Otherwise leave both out of the command, and do not bring up judge settings with the
user at all.

The script exits with an error naming each placeholder or size rule of Step 1 the prompt breaks.
Each output line is the value the job would record for that case, or the reason it would leave
the sample unscored and out of the metric's aggregations.

Fill the registration template (Step 3) before showing the results. Show every case with its
response, the value you expected and the value the judge gave, then the filled registration values
Step 3 lists. Ask the user whether they agree with the values, and whether to register the
evaluator as filled.

⏸ Wait for the user.

When the user disagrees with the rubric, revise the prompt in `specs/metric_plan.md` with them as
`../../eval-criteria/references/metric-derivation.md` Step 5 describes, write the file again, and
run the check again. When the prompt does not parse, fix its closing instruction the same way.

## Step 3: Register the evaluator

Fill `code_templates/register_reward_prompt.py` before the Step 2 ask, following
[`code_output_guide`](../../code_output_guide.md) for the output format. It prints the evaluator
ARN.

- `[REGION]` — the region of the evaluation job and its criteria. Example: `us-west-2`.
- `[EVALUATOR_NAME]` — lowercase letters, digits and hyphens, 1-63 characters, pattern
  `[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}`, ending in `-judge`, with the active project id when there is
  one, for the reason in `../../eval-criteria/references/evaluation-criteria-schema.md` § *Fields*,
  `Name`. Example: `triage-tone-p-1a2b3c4d5e6f-judge`. `Evaluator.create` on an existing name adds
  a version to that evaluator.
- `[PROMPT_SOURCE]` — the Step 1 prompt file. `Evaluator.create` uploads a local file to the
  session's default S3 bucket; an `s3://` URI must be in `[REGION]` and at most 512 characters.
  Example: `/work/projects/triage/scripts/tone_judge_prompt.txt`.
- `[JUDGE_MODEL_ID]` — the Step 2 judge, as `supported-judge-models.md` resolves it for the region.
  Example: `us.anthropic.claude-haiku-4-5-20251001-v1:0`.
- `[OUTPUT_METRICS]` — one entry: `Name` the plan's metric name, `Type` `number` for a score or
  `categorical` for a class, `Direction` `higher_is_better` or `lower_is_better`, and
  `RequiresGroundTruth` from Step 1. Example:
  `[{"Name": "tone", "Type": "number", "Direction": "higher_is_better", "RequiresGroundTruth": False}]`.

The Step 2 ask shows the filled `[EVALUATOR_NAME]`, `[REGION]`, judge, metric and the prompt's
upload destination, and says that the template creates a Hub evaluator version that stays after
the session, at no cost. When the user agrees with the values and approves, execute the template.
When they change a registration value, or the prompt changes after a disagreement, show the new
values with the next check's results.

The evaluation job's `[JUDGE_MODEL_ID]` is set to the same judge
(`../overview.md` § *Emitting the template*).

## Output

The concrete evaluator ARN the template prints, for the criteria's scorer `Evaluator`
(`../../eval-criteria/references/evaluator-resolution.md`).
