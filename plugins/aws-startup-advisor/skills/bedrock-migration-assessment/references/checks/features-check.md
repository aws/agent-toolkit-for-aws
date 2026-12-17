# Features check

Tests whether each feature the application uses works on its Bedrock target, on the API the application will call. A feature can work on one API and fail on another for the same model, so a feature is tested on the design row's own client API and never on a substitute.

It runs on its own: it needs a design or a list of targets, and no other phase of this skill in this session.

It calls Amazon Bedrock on the user's own AWS account, and the user pays for those calls. It sends small fixed requests, not the application's prompts, so it needs no test set. It never changes the application's code or anything in the account.

## When to offer it

- After Design, before the user changes any code.
- When the user asks whether tool calling, streaming, structured output, image input or reasoning text will work on a Bedrock model.
- After a migration, when something that worked before behaves differently.

## Inputs

1. **Targets.** `$MIGRATION_DIR/aws-design-ai.json`: each row's `aws_model_id` and `required_client_api`. Without a design, name each target with `--target <Bedrock model id>=<converse | chat_completions | responses | messages>` and use any directory as the run directory.
2. **Features.** Taken from `$MIGRATION_DIR/ai-workload-profile.json` when it exists: what the code scan found in use. Add any other with `--feature`. Ask the user whether the application shows the model's reasoning or shows tool arguments while they are written (generated code, a long draft); the scan does not record either. Add `reasoning_text` or `tool_argument_streaming` when it does.
3. **The Region** the design targets.

| Feature | What is sent | It counts as working when |
| --- | --- | --- |
| `text` | A one-word question | The answer has text |
| `streaming` | A request for a short list, streamed | The answer arrives in more than one piece |
| `tool_calling` | A request to call one tool | The model calls the tool with arguments that match its schema |
| `tool_argument_streaming` | A request to call a tool with a long argument, streamed, three times | In most of the three calls the argument arrives in pieces spread over time, not all at once |
| `structured_output` | A question with a JSON schema for the answer | The answer is JSON that matches the schema |
| `image_input` | A small red image and a question about its colour | The answer names the colour |
| `reasoning_text` | A short puzzle | The answer comes with the model's reasoning as text |

## Step 1: Plan, and get a yes

```bash
python3 <SKILL_BASE>/scripts/features-check.py plan $MIGRATION_DIR [--feature <name>] [--ceiling-usd 5]
```

The plan makes no call. It lists every request that might be sent (`max_calls`), the most they could cost (`upper_cost_usd`), and each feature it will not test with the reason. Tell the user both numbers and wait for a yes before Step 2. The ceiling is 5 US dollars unless the user changes it. On a non-zero exit, quote `detail`.

## Step 2: Run

The run needs two packages the rest of this skill does not, so start it with `uv`:

```bash
uv run --no-project --with 'boto3>=1.35,<2' --with 'aws-bedrock-token-generator>=1,<2' python3 <SKILL_BASE>/scripts/features-check.py run $MIGRATION_DIR --region <Region> --out $MIGRATION_DIR/checks/features-result.json
```

Pass the same `--target`, `--feature` and `--ceiling-usd` values as in the plan. Credentials come from the standard AWS credential chain. Never ask for, print or store access keys. `dependencies_missing` means the command was run without `uv`: run it as above.

A run stops before the request that could pass the ceiling and lists what it did not send. A failed request still counts toward the ceiling at its highest possible cost.

## What it reports

One entry per target model and API, with a status for each feature:

| Feature status | Meaning | What to tell the user |
| --- | --- | --- |
| `verified` | The plain request showed the feature. | That it works, on which API. |
| `needs_setting` | The plain request did not show the feature, and the same request with the setting named in `setting` did. | The setting, and that the application must send it. When `error` is present, it is what Bedrock said without the setting. |
| `failed` | No request showed the feature. | `detail`, and `error` when Bedrock rejected the request. Quote the provider's message word for word: it often names the fix. |
| `not_offered` | The model returned no reasoning and this check knows no setting that asks it for one. | That the application cannot show reasoning from this model. |
| `not_tested` | The request was not sent or could not be judged, including a call that failed on the network, on credentials or with a Bedrock 5xx error before Bedrock gave a verdict on the request. | The reason in `detail`, and `error` when there is one. Never say the feature works or does not work, and offer to run the check again. |

Target status, most serious first:

| Target status | Meaning |
| --- | --- |
| `action_needed` | At least one feature is `needs_setting`, `failed` or `not_offered`. |
| `no_access` | The account cannot call the model. No feature was tested: this is an access problem, not a feature result. Hand off to `bedrock-model-access-for-startups`. |
| `not_tested` | Nothing was tested (a `bedrock-mantle` row, an embedding or image row, a model this skill does not recommend, or a model with no known price). |
| `partly_tested` | Every tested feature is verified, and some were not tested. |
| `all_verified` | Every feature was tested and verified. |

The top-level `status` is the most serious target status.

## Limits to say with the result

- Each feature was tested with one small request. A verified feature works for that request; this is not a test of the application's own prompts, tools or schemas.
- A result holds for the account, Region, model and day it was run. Run it again after changing any of them.
- `tool_argument_streaming` is a timing test and can differ between runs, which is why it is judged on three calls.
- The settings tried for `needs_setting` are the ones seen to change the outcome on Amazon Bedrock in us-east-1 on 2026-12-07. Another setting may exist that this check does not know.
- For Claude tool arguments, the settings are the per-tool `eager_input_streaming` field and the request-wide `fine-grained-tool-streaming-2025-05-14` beta flag, both described in [Anthropic Claude tool use](https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-anthropic-claude-messages-tool-use.html) (read 2026-12-07). That page says some older Claude models reject the field and take only the flag, which is why both are tried.
- The `bedrock-mantle` endpoint is not covered yet.

## After the check

- `needs_setting` and `failed`: list them as changes or risks for the migration, per target, before any code changes. Do not change the design's model because of one failed feature without asking the user.
- A different client API can change the outcome. To compare, run the check again with `--target <same model>=<other API>`.
