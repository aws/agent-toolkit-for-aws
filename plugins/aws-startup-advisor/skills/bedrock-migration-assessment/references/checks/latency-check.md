# Latency check

Measures how fast each target model answers the application's own prompts on Amazon Bedrock, and reports the response time at p50, p90 and a percentile the user chooses. When the user gives a response-time budget, each target is within or over it at that percentile.

It calls Amazon Bedrock on the user's own AWS account, and the user pays for those calls. It runs the test set the latency and quality checks share, so a person approves exactly the prompts that will be sent before any call. It never changes the application's code or anything in the account.

## When to offer it

- After Design, when the user cares how fast a target model answers (an interactive feature, a per-request deadline).
- When the user asks whether a Bedrock model is fast enough, or wants to compare two models on speed.
- After a migration, when responses feel slower or faster than before.

## Inputs

1. **A test set.** `$MIGRATION_DIR/checks/test-set.json`, drafted and approved as [the test set guide](test-set.md) says. The prompts are the application's own, so the times stand for the application's own traffic. Without a run directory, pass `--test-set <path>`.
2. **Targets.** `$MIGRATION_DIR/aws-design-ai.json`: each row's `aws_model_id` and `required_client_api`. Each model is called on the API the design records, because speed can differ between APIs. A row for an embedding or image model (the `invoke` API) or for a bedrock-mantle endpoint is not a text request this check can send, and a second row for a model already measured on another API is not measured again: the plan lists each such row under `skipped_rows` and the result names it in `notes`, so tell the user which were left out. Without a design, name each target with `--target <Bedrock model id>=<converse | chat_completions | responses | messages>` and use any directory as the run directory.
3. **The Region** the design targets.
4. **A budget (optional).** `--budget-ms 1500` sets one response-time budget for every target; `--budget-ms <model>=1500` sets it per model. Without a budget the check reports the times and sets no verdict.

## Step 1: Plan, and get a yes

```bash
python3 <SKILL_BASE>/scripts/latency-check.py plan $MIGRATION_DIR [--percentile 0.95] [--repeats 3] [--ceiling-usd 5]
```

The plan makes no call. It lists the calls each model would get (`candidates`), the most they could cost (`upper_cost_usd`), and the percentile it will judge. Tell the user both numbers and wait for a yes before Step 2. A percentile needs enough answered calls: when `percentile_reachable` is false, the cases times repeats are fewer than `calls_needed` (20 for p95), and `run` stops with `too_few_calls_for_percentile` before any call. Raise `--repeats` to `repeats_needed`, add cases, or judge a lower percentile such as `--percentile 0.5`. The ceiling is 5 US dollars unless the user changes it. On a non-zero exit, quote `detail` and stop.

## Step 2: Run

The run needs two packages the rest of this skill does not, so start it with `uv`:

```bash
uv run --no-project --with 'boto3>=1.35,<2' --with 'aws-bedrock-token-generator>=1,<2' python3 <SKILL_BASE>/scripts/latency-check.py run $MIGRATION_DIR --region <Region> [--budget-ms 1500] --out $MIGRATION_DIR/checks/latency-result.json
```

Pass the same `--target`, `--percentile`, `--repeats` and `--ceiling-usd` values as in the plan. Credentials come from the standard AWS credential chain. Never ask for, print or store access keys. `dependencies_missing` means the command was run without `uv`: run it as above.

A run stops before the round that could pass the ceiling and lists what it did not send in `not_run`. A failed call is not timed: it is counted in `failed_calls`, never as a fast or slow answer. A model refused beside a usable one is not called and is not a target: the result names it under `inputs.refused` with its `refused_because` and in `notes`, so tell the user which were left out and why.

Each time covers the answering request only. The bearer token for the OpenAI-compatible and Messages endpoints is minted before the timer starts, and Converse calls make one attempt with no SDK retry or backoff, so a throttled attempt is a failed call and not a slow answer.

## What it reports

One entry per target model, with a status:

| Status | Meaning | What to tell the user |
| --- | --- | --- |
| `within_budget` | The time at the judged percentile is at or under the budget. | The measured time, the percentile and the budget. |
| `over_budget` | The time at the judged percentile is above the budget. | The measured time and the budget, and that the model may be too slow for this use at this percentile. |
| `no_budget_set` | No budget was given for this model. | The measured p50, p90 and the judged percentile, so the user can decide. |
| `not_measured` | Too few answered calls to report the judged percentile (it needs at least one over one minus the percentile, so 20 for p95). | That the percentile could not be measured, the lower percentiles that could, and to raise `--repeats` or add cases. |

The top-level `status` is the most serious one among the targets.

## Limits to say with the result

- The times are wall-clock milliseconds measured on the user's account on the day of the run, from the application's own prompts. They hold for that account, Region, model and day, and for prompts of that size.
- A percentile needs enough answered calls to mean anything. `measured_ms` is null, and the status is `not_measured`, when there were too few; p50 and p90 need far fewer than p95.
- The timer does not include signing in or retries. A throttled call is counted in `failed_calls` and is not retried, so a run against a throttled account measures fewer calls rather than slower ones.
- Network time to the Region is part of the measurement, so a run from a far Region reads higher than the application will see from in-Region.
- A failed, throttled or unavailable call is left out of the times and counted in `failed_calls`. A run with many failed calls has measured less than its sample count suggests.

## After the check

- `over_budget`: list it as a risk for the migration before any code changes. A different client API, a smaller `max_output_tokens`, or streaming the answer in the application can change what the user feels; this check times the whole answer, not the first token.
- A model the account cannot call at all is an access problem, not a latency result: hand off to `bedrock-model-access-for-startups`.
