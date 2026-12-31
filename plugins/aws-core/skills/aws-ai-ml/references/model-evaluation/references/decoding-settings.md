# Decoding Settings

The candidate's decoding settings are the `[INFERENCE_PARAMS]` placeholder of
`code_templates/genai_evaluation_sdk.py`. The template sends them as the API field
`EvaluationCandidate.Models[0].InferenceParams`, a map of strings.

What the service accepts and applies tracks the service and the model catalog, so
it can change. Treat this page as the best starting point, not a guarantee. Two
rules hold regardless:

- **The job never fails on them.** A name, value or setting the service does not
  apply is ignored, and that setting keeps the service's own value.
- **`{}` sends none.** The candidate then generates with the service's own decoding
  for its task, as every evaluation without the field does.

## Names and accepted values

Fill only the settings the user asked for. A number or bool is sent as its string form.

| Name | Accepted value |
|---|---|
| `max_tokens` | integer 1-131072 (alias `max_new_tokens`) |
| `temperature` | number 0-2 |
| `top_p` | number 0-1 |
| `top_k` | integer -1-1000 |
| `enable_thinking` | `true` or `false`: turns a hybrid reasoning model's thinking on or off; it thinks unless this is `false` |

A value outside its range is ignored, as an unknown name is.

## Which settings take effect, by candidate

| Candidate | Takes effect | Ignored |
|---|---|---|
| Bedrock model | `max_tokens`, `temperature`, `top_p`, `top_k` | `enable_thinking`. A model that sets its own sampling takes `max_tokens` only |
| Deployed SageMaker endpoint | `max_tokens`, `temperature`, `top_p`, `top_k` | `enable_thinking`, including on a hybrid reasoning model's endpoint |
| Open JumpStart base model or fine-tuned package | `max_tokens` | `top_p`, `top_k`. `temperature` and `enable_thinking` may be ignored too (see below) |

A gated JumpStart model is deployed first and follows the deployed SageMaker endpoint row.

For an open JumpStart or fine-tuned candidate, whether `temperature` and `enable_thinking`
take effect depends on a SageMaker setting for the Region that the agent cannot read.
Do not claim either way: tell the user they **may** be ignored for this candidate.

## What to tell the user before they confirm

Name each setting they asked for that the table marks as ignored or "may be ignored"
for their candidate, so the launch card does not promise a setting that will not apply.

Compare scores only between evaluations run with the same decoding settings. The
template records the settings it sent as `inference_params` in the run manifest.
