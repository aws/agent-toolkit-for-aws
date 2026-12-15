# Custom Lambda Scorer

This file guides you through resolving a custom Lambda scorer (evaluator) for use with Custom Scorer evaluation.

## Resolve evaluator

For this step, you need: **the evaluator ARN of a registered reward function.**

If a reward function ARN is already set (e.g., one was used in a previous evaluation), confirm and return to the main workflow.

If not, ask:

> "Do you have an existing reward function registered in SageMaker? If so, what's the evaluator ARN?"

If the user has an ARN, validate it:

- It should look like: `arn:aws:sagemaker:REGION:ACCOUNT:hub-content/.../JsonDoc/NAME/VERSION`
- Validate by splitting the part after `hub-content/` into `HUB_NAME/JsonDoc/CONTENT_NAME/VERSION` and calling:

  ```
  aws sagemaker describe-hub-content --hub-name HUB_NAME --hub-content-type JsonDoc --hub-content-name CONTENT_NAME --hub-content-version VERSION --region REGION

  ```

  If the call succeeds, `HubContentStatus` is `Available`, and `HubContentSearchKeywords` includes `@evaluatortype:rewardfunction`, the evaluator is valid. Before using it, run the Step 3b check of `references/create-reward-function.md` against its function, as `references/scorer-self-test.md` says for a function whose source is not at hand. When you cannot read the function's code (its source is not in the project), tell the user before the check how many times it invokes their function, and that each invocation may call a model if their function does, billed to their account. ⏸ Wait for the user to approve the check.

  Then ask which dataset format the evaluator's Lambda reads. If it reads the dataset's original format rather than the target format from `custom-scorer-evaluation.md` Step 3, use the original dataset instead of the converted copy.

If validation fails, tell the user what went wrong:

- **API call errors** → "That ARN doesn't seem to exist. Could you double-check it?"
- **Status is not `Available`** → "That evaluator exists but isn't ready (status: [status]). It may still be provisioning."
- **Missing `@evaluatortype:rewardfunction`** → "That resource exists but doesn't appear to be a reward function evaluator. Could you verify you have the right ARN?"

In any failure case, offer to re-enter the ARN or, for an OSS model, use a ready-to-use scorer.

If the user doesn't have one:

Tell the user no reward function is registered yet, and ask them to choose between creating one (from a template with their scoring logic, registered as a SageMaker Hub Evaluator) and, for an OSS model only, a ready-to-use scorer (Exact Match, SQuAD F1 or Faithfulness).

- If **create new** → read `references/create-reward-function.md` and follow its instructions. It will produce an evaluator ARN. Once complete, return here and proceed to "After resolution".
- If **ready-to-use scorer** → return to Step 4 of `custom-scorer-evaluation.md` and follow the branch for the scorer the user picks. Offer this option only for an OSS model: the ready-to-use scorers return the OSS response format.

## After resolution

Once you have the evaluator ARN, return to the main Custom Scorer workflow.

---

## Lambda input/output contracts

### Lambda return format

The return format depends on the model type:

**For OSS models:**

```python
# <RETURN_FORMAT> — OSS models
return {
    "statusCode": 200,
    "headers": {"Content-Type": "application/json"},
    "body": json.dumps([result])  # body is a JSON STRING
}

```

**For Nova models:**

```python
# <RETURN_FORMAT> — Nova models
return {
    "statusCode": 200,
    "headers": {"Content-Type": "application/json"},
    "body": [result]  # body is a PARSED LIST (not json.dumps)
}

```

Each result object has the shape:

```json
{"id": "sample_id", "aggregate_reward_score": 0.85, "label": "billing", "metrics_list": [{"name": "metric_name", "value": 0.75, "type": "Metric"}]}

```

The list holds one entry per input row, in input order, each echoing the row's `id`. A row the Lambda cannot score gets an error entry in the same list instead of a result:

```json
{"id": "<traceId>/<spanId>", "errorCode": "MODEL_RESPONSE_NOT_FOUND", "errorMessage": "No model response text was found in the gen_ai.output.messages attribute of the gen_ai.client.inference.operation.details event or of the span."}
```

The service records the row as an error with that code and does not score it, where a default score such as 0 would read as a real one. The service's contract for error entries may change.

- Refuse a row that lacks what the score needs, with a `statusCode` of 200: a non-200 `statusCode` fails every row of the call.
- The source templates return `MODEL_RESPONSE_NOT_FOUND` for a span with no response text, and `REFERENCE_REQUIRED` for a row that has no reference and no computed metric, which happens once a scorer's metrics all need the reference.
- In a call with several rows, a row that raises gets an error entry with `errorCode` `ROW_NOT_SCORED`, and the other rows are scored. A call with one row that raises returns a 400.
- `errorMessage` is recorded, so it must not carry the row's text: the templates name only the exception's class.

Every `metrics_list` value is a number. `label` is optional: the class the scorer predicted for the
row, for a classification aggregation. When the criteria aggregates it, return `label` on every
row, `""` when no class can be parsed from the response.

### Lambda input format

An evaluation job's input format follows the dataset format. `custom-scorer-evaluation.md` Step 3 converts the dataset per model type, so the input is:

**For OSS models (SageMaker AI Evaluation format):**

```json
[{
  "id": "hash",
  "model_response": "model's generated text",
  "query": "the prompt",
  "response": "the gold answer from dataset",
  "reference_answer": {"text": "the gold answer from dataset"},
  "metadata": {},
  "processor_config": {}
}]

```

**For Nova models (OpenAI format):**

```json
[{
  "id": "sample_id",
  "messages": [
    {"role": "user", "content": "the prompt"},
    {"role": "assistant", "content": "model's generated output"}
  ],
  "reference_answer": {"text": "the gold answer from dataset"}
}]

```

To extract the model response from Nova input: read the last message with `role: "assistant"`. If the dataset row ends with its own ground-truth assistant turn, the model's output follows it as a second assistant turn.

### Online evaluation input

Online evaluation of a deployed endpoint (model monitoring) calls the Lambda with requests the endpoint has served, in either model family. One call can hold several rows, and a row arrives in one of two shapes:

- **Prompt and response as fields:** `{"id": "<id>", "query": "<prompt>", "model_response": "<response>"}`.
- **The endpoint's span, as stored:** a row with `traceId`, `spanId`, and `events` or `attributes`, and without the fields of a row (`model_response`, `messages`, `response`, `completion`, `prompt`, `query`). Its `id` is its own `id`, else `<traceId>/<spanId>`. The prompt and the response are JSON strings of OpenTelemetry GenAI messages in the `gen_ai.input.messages` and `gen_ai.output.messages` attributes of the event named `gen_ai.client.inference.operation.details`. Some producers set them on the span's own `attributes`, so read the event first. These names come from the [OpenTelemetry GenAI semantic conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/) and may change. A message is `{"role": ..., "parts": [{"type": "text", "content": ...}]}`. The text of a message is its `text` parts joined as they are, and the text of several messages is joined with newlines, without roles, so a prompt with a system message and history reads as one text. A message with no text in `parts` may hold it in `content`. For a span of an `invoke` request (its `gen_ai.operation.name` attribute is `invoke`), the text is the raw request and response body, so a scorer receives the body as the prompt and as the response. In the CloudWatch Logs record the same messages are arrays at `events[0].attributes[...]`, which the templates also read (`data-discovery/cloudwatch-extraction/references/trace-schema-and-json-paths.md`, Rule 3).

```json
[{"id": "<traceId>/<spanId>", "traceId": "<traceId>", "spanId": "<spanId>", "events": [
  {"name": "gen_ai.client.inference.operation.details", "attributes": {
    "gen_ai.input.messages": "[{\"role\": \"user\", \"parts\": [{\"type\": \"text\", \"content\": \"the prompt\"}]}]",
    "gen_ai.output.messages": "[{\"role\": \"assistant\", \"parts\": [{\"type\": \"text\", \"content\": \"the response\"}]}]"}}]}]
```

What the source templates do with these rows:

- They accept a list of rows, one row, or an object whose `body` holds either, as a list or as a JSON string (`create-reward-function.md` Step 1).
- A request has no gold answer, so a row carries no reference (an empty `reference_answer` counts as none). `create-reward-function.md` Step 2 says which metrics online evaluation runs (`RequiresGroundTruth`). The templates also leave a metric that needs the reference out of a row that has none, so it is never returned as 0.
- A span is scored like a dataset row with the same response, apart from the error entries of "Lambda return format". A row with a `model_response` field is scored as it arrives, even when the response is empty: a template cannot tell it from an evaluation job's row. A span recorded without its prompt is scored with an empty prompt.
- The rows are customer content. In a call with several rows, an error entry and its log line name only the exception's class. A call with one row that raises returns the exception's message in its 400 and, in the Nova template, logs it, so keep row text out of the exceptions a customized scorer raises.
- The ready-to-use scorers (`scripts/exact_match_scorer.py`, `scripts/squad_f1_scorer.py`, `scripts/faithfulness_scorer.py`) read an evaluation job's dataset rows only, and each needs the reference. Using one in online evaluation has no validated workflow in this skill (`../overview.md`, Out of Scope).

### Evaluator registration

The reward function must be registered as a SageMaker Hub **Evaluator** — a **Hub Content ARN** created via `Evaluator.create()` — and referenced from the evaluation's `EvaluationCriteria` by that ARN, NOT a raw Lambda ARN.

```python
from sagemaker.ai_registry.evaluator import Evaluator

evaluator = Evaluator.create(
    name="my-reward-function",
    source="arn:aws:lambda:us-west-2:123456789012:function:my-reward-function",  # deployed scorer Lambda
    type="RewardFunction",
    # One entry per metrics_list name the criteria references (create-reward-function.md Step 2)
    output_metrics=[{"Name": "accuracy", "Type": "number", "Direction": "higher_is_better", "RequiresGroundTruth": True}],
)
# Use evaluator.arn as the criteria scorer's Evaluator

```

Using a raw Lambda ARN (e.g., `arn:aws:lambda:...`) as the criteria scorer's `Evaluator` will fail with `Invalid HubContentArn format`. The Lambda ARN is only the `source` passed to `Evaluator.create`.
