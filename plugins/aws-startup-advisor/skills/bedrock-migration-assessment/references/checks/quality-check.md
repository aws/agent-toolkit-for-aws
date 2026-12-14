# Quality check

Compares a cheaper candidate model with the baseline the design's rule picked, on the application's own prompts. It calls both on the same prompts the same number of times, grades the answers mechanically, and tells them apart only when their 95% pass-rate intervals stay apart. A case with no mechanical grade is shown side by side for a person to read. This is the evidence for the question "can I use a cheaper model?", which is the largest saving available to most startups.

It calls Amazon Bedrock on the user's own AWS account, and the user pays for those calls. It runs the test set the latency and quality checks share, so a person approves exactly the prompts that will be sent before any call. It never changes the application's code or anything in the account.

## When to offer it

- After Design, when the user asks whether a cheaper model would be good enough, or when the rule's pick is an expensive model and a cheaper one in the same family exists.
- When the user wants to see, on their own prompts, how two models' answers differ.

## Inputs

1. **A test set.** `$MIGRATION_DIR/checks/test-set.json`, drafted and approved as [the test set guide](test-set.md) says. Choose a mechanical grader for every case you can; a case graded `none` is shown side by side, not scored. Without a run directory, pass `--test-set <path>`.
2. **The baseline.** `--baseline <Bedrock model id>=<converse | chat_completions | responses | messages>`: the model the rule picked, the one a candidate must match or beat. `plan` and `run` stop with `baseline_refused`, before any call, when it cannot be used (legacy, excluded, restricted, or not in the price file, so its spend cannot be capped). Name a priced baseline, or tell the user the model cannot be compared.
3. **The candidates.** `--candidate <model>=<api>`, repeated for each cheaper model to compare. Without any, the other models in `$MIGRATION_DIR/aws-design-ai.json` are the candidates. A design row for an embedding or image model (the `invoke` API), for a bedrock-mantle endpoint, or a second row for a model already in the comparison is left out: the plan lists each under `skipped_rows` and the result names it in `notes`, so tell the user which were left out.
4. **The Region** the design targets.

## Step 1: Plan, and get a yes

```bash
python3 <SKILL_BASE>/scripts/quality-check.py plan $MIGRATION_DIR --baseline <model>=<api> [--candidate <model>=<api>] [--repeats 3] [--ceiling-usd 5]
```

The plan makes no call. It lists the baseline and candidates, the calls each would get, and the most they could cost (`upper_cost_usd`). Tell the user both numbers and wait for a yes before Step 2. The ceiling is 5 US dollars unless the user changes it. `plan` and `run` stop with `no_usable_candidate`, before any call, when every candidate is refused (a refused model is listed under `refused` with its reason when at least one other candidate is usable). When at least one other candidate is usable, `run` still calls it, and the result reports the refused one as `not_measured` with its `refused_because`, instead of leaving it out. On a non-zero exit, quote `detail` and stop.

## Step 2: Run

The run needs two packages the rest of this skill does not, so start it with `uv`:

```bash
uv run --no-project --with 'boto3>=1.35,<2' --with 'aws-bedrock-token-generator>=1,<2' python3 <SKILL_BASE>/scripts/quality-check.py run $MIGRATION_DIR --baseline <model>=<api> --region <Region> --out $MIGRATION_DIR/checks/quality-result.json
```

Pass the same `--candidate`, `--repeats` and `--ceiling-usd` values as in the plan. Credentials come from the standard AWS credential chain. Never ask for, print or store access keys. `dependencies_missing` means the command was run without `uv`: run it as above.

A run stops before the round that could pass the ceiling and lists what it did not send in `not_run`. A failed call is never a pass and never a wrong answer: it is counted in `failed_calls` and the interval is widened for what it might have been.

## What it reports

The baseline's own pass rate, interval and cost are in `inputs`. One entry per candidate, with a status and its `cost_usd`, the token cost of its answered calls. `cheaper` and `cheaper_by_usd` are null, and `cost_comparable` is false, when either side had a failed call or an answer without token counts, because the two sums then cover different calls:

| Status | Meaning | What to tell the user |
| --- | --- | --- |
| `as_good_or_better` | The intervals stay apart and the candidate's pass rate is at or above the baseline's. | That the candidate matched or beat the baseline on these cases, and whether it is `cheaper` and by how much (`cheaper_by_usd`). |
| `cannot_tell_apart` | The intervals overlap: these cases and repeats did not measure a quality difference. | That no quality difference was measured, and the cost difference, so the user decides on cost. More cases narrow this. |
| `worse` | The intervals stay apart and the candidate's pass rate is below the baseline's. | That the candidate was measurably worse on these cases. Do not recommend the swap on cost alone. |
| `not_measured` | The candidate or the baseline has no scored answer (every case was `none`, or every scored call failed), or the candidate was refused before any call (`refused_because` names why). | That quality could not be scored, and to add mechanically graded cases or rerun; a refused candidate needs that `refused_because` fixed first (for example, add it to `bedrock-pricing.json`). Read `side_by_side` or `refused_because`. |

The top-level `status` is the most serious one among the candidates.

## Limits to say with the result

- A candidate is told apart from the baseline only when their 95% intervals stay apart, widened for any failed calls on scored cases. `cannot_tell_apart` means these cases could not measure a difference, not that the two are proven equal.
- The pass rate is only as good as the graders. A mechanical grader checks a specific thing (exact text, a JSON field, a tool call); it does not judge whether an answer is good overall. Free text is shown side by side, not scored.
- Cost is the token cost of the answered calls in this run, on the same cases and repeats. A failed call, or an answer without token counts, is charged at its highest possible cost against the spend ceiling, but that charge is not what the model cost, so it is left out of `cost_usd`. It is not a monthly bill: scale it by the real traffic.
- The result holds for the account, Region, models, prompts and day it was run.

## After the check

- `cannot_tell_apart` with a cheaper candidate: the honest case for the cheaper model, on these cases. Say so, with the cost saved and the caveat that more cases could still find a difference. Do not change the design's model without asking the user.
- `worse`: keep the baseline, or improve the candidate's prompts and run again. This check does not tune prompts for a weaker model.
- A model the account cannot call at all is an access problem, not a quality result: hand off to `bedrock-model-access-for-startups`.
