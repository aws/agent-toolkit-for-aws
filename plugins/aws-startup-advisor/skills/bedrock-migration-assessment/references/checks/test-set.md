# The test set for the model checks

The latency and quality checks call Bedrock models on the user's own prompts. (The features check sends small fixed requests and needs no test set.) This file says how to prepare those prompts as a test set and get it approved. `scripts/checks-core.py` enforces the rules here: it validates the test set, records the approval, counts the calls and their highest possible cost, and refuses to plan a run on a test set that was not approved.

No model is called until the user has approved the test set.

## Step 1: Draft the cases

Write `$MIGRATION_DIR/checks/test-set.json` (`references/contracts/check-test-set.schema.json`). Each case is one request the application makes, with how to grade the answer.

Where a case comes from, recorded in `origin`:

| `origin` | Use when |
| --- | --- |
| `log` | The user supplied real requests. Prefer these. Remove personal data and secrets before writing a case, and ask the user first when a request might contain either. |
| `call_site` | You built the request from the prompt template at a call site in `ai-workload-profile.json` (`workloads[].call_sites`), with realistic values in its variables. |
| `generated` | You wrote the request to cover a situation the other two do not, such as an empty input or a very long one. |

Rules:

- Cover every workload the check is about, and use its `workload_id`.
- At most 30 cases for one workload. Fewer, well-chosen cases beat many similar ones.
- Copy the system prompt, the tools and the response format from the code as they are. A check on a changed prompt says nothing about the application.
- Write a tool and a response format in whichever shape the application uses: Converse (`toolSpec`, `structure.jsonSchema`), OpenAI Chat Completions or Responses (`function`, `json_schema`), or Anthropic Messages (`input_schema`, `output_config.format`). The checks read the tool's name, description and argument schema, and the format's JSON Schema, and rebuild them in the shape each target's API reads, so one test set runs on every target. A tool's `strict` flag and `tool_choice` are not sent, and OpenAI's `json_object` mode has no form on Converse or Messages. A `plan` or `run` that finds a case it cannot send to a target stops with `request_shape_unsupported`, naming the case and the target, before any call.
- Set `max_output_tokens` to what the application sets. It is part of the cost ceiling. A case without it is sent with a limit of 1,024 output tokens.

## Step 2: Choose a grader for each case

Grading is mechanical. No model judges an answer.

| `grader.type` | Passes when | Needs |
| --- | --- | --- |
| `exact` | The answer equals the text, ignoring surrounding whitespace | `value` |
| `contains` | The answer contains the text | `value` |
| `regex` | The pattern matches somewhere in the answer | `value` |
| `json_valid` | The answer parses as JSON | nothing |
| `json_fields` | The answer is a JSON object whose named fields equal the given values | `fields` |
| `tool_called` | The model called the named tool, with the given arguments when any are listed | `tool`, optional `arguments` |
| `none` | Never scored. The answers of each model are shown side by side for a person to read | nothing |

Never invent an expected answer. When you do not know what a correct answer contains, use `none`. Free text such as a summary or a reply to a customer is `none` unless the user gives a rule that decides it.

## Step 3: Validate

```bash
python3 <SKILL_BASE>/scripts/checks-core.py validate $MIGRATION_DIR/checks/test-set.json
```

On a non-zero exit, quote `detail`, fix the file, and run it again.

## Step 4: Get the user's approval

Show the user every case: its workload, where it came from, the request, and how it is graded. Say how many cases are scored and how many are shown side by side. Ask whether to use this test set. The user may edit, remove or add cases; validate again after any change.

Run `approve` only after the user says yes:

```bash
python3 <SKILL_BASE>/scripts/checks-core.py approve $MIGRATION_DIR/checks/test-set.json --by "<the user's name or role>"
```

It records who approved, when, and a fingerprint of the cases. Changing a case after approval cancels it: the next plan or run stops with `test_set_changed_after_approval`, and the user must see the changed cases and approve again. Never edit the `approval` block yourself.

## Step 5: Plan before any call

```bash
python3 <SKILL_BASE>/scripts/checks-core.py plan $MIGRATION_DIR/checks/test-set.json --model <Bedrock model id> [--model <another>] [--repeats 3] [--ceiling-usd 5]
```

The plan lists the calls and the most they could cost. Tell the user both numbers and wait for a yes before a check runs. The cost counts one input token for every byte of the request, the full output limit of every call, and the model's long-context rate when a request can pass its threshold, so it is high for most text and never low.

- Defaults: 3 repeats of every case, and a ceiling of 5 US dollars for the run. The user can change either.
- `refused` lists each model that cannot be a candidate and why: it is legacy, excluded or restricted in this skill's lifecycle and pricing files, or the price file does not know it, so its spend cannot be capped.
- `price_basis: "upper_estimate"` means the price file has no rate for that inference profile, and the plan used a higher figure to stay on the safe side. It is for the ceiling only. Do not quote it as a price.
- `within_ceiling: false` means the run would stop early, with every model measured on the same smaller set of cases and repeats. Offer fewer repeats, fewer cases, fewer models, or a higher ceiling.

The calls run on the user's AWS account, and the user pays for them. A run takes one case and one repeat at a time and calls every model on it. It stops before the first such round that could pass the ceiling and reports what it did not run. A call that fails still counts toward the ceiling at its highest possible cost. So does an answer that comes back without token counts.

## What a check reports

Each of these checks writes a result file (`references/contracts/check-result.schema.json`) with what it measured and what it did not run. For a model's pass rate it gives a 95% interval. A call that failed, for example one that was throttled or denied, is not a wrong answer: it is counted in `failed_calls` and left out of the pass rate, and a model with no answered scored case has no pass rate. It is `not_measured` only when it also has no latency sample, so a model answered with a latency on cases that have no grader is `measured` with `pass_rate: null`. When two models' intervals overlap, or would overlap had the failed calls been answered, the result says they cannot be told apart on this test set, and names no winner: more cases or more repeats are the way to separate them. A latency percentile is left out when there are too few samples for it.
