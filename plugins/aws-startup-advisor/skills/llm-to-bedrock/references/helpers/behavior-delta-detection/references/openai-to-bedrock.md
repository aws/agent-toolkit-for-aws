# OpenAI → Bedrock Behavior Deltas

> v1 — last verified: 2026-10-15

Per-delta reference for OpenAI → Bedrock parameter-surface differences. Loaded by `behavior-delta-detection` skill when `source_provider == "openai"`.

Each delta block contains: slug, `option_set_id` (for ux_choice deltas), source param/range, target param/range, `detect_grep` recipe, code template, `resolution_kind`.

In the `detect_grep` recipes below, `<REPO>` is the repository path supplied in your context (the analyzer that loads this skill receives it). Substitute it before running.

---

## Same-vendor GPT endpoint and API deltas

**Read this section INSTEAD of the Claude parameter-surface sections below when the resolved target is a proprietary GPT model on `bedrock-mantle`** (`openai.gpt-5.6-sol` / `-terra` / `-luna`, `openai.gpt-5.5`, `openai.gpt-5.4`, `openai.gpt-6-astra`, `openai.gpt-6-sol`, `openai.gpt-6-luna`, `openai.gpt-6.1-sol`). Only an exact identity match from `scripts/model_identity.py` establishes that the model is unchanged. For a GPT version change, retain comparative evaluation and verify the selected GPT version's parameters; do not apply Claude ranges or claim identical behavior. The deltas here are about the API surface and the endpoint, not about model behavior.

Preserving the model avoids a vendor change but does not prove parameter parity across endpoints.
For Astra, sampling, penalties, `n`, and hosted-state behavior are unprobed: verify on the exact selected
API before preserving them. A Pro-to-Astra or other version upgrade is a model change and requires
quality evaluation even though the vendor is unchanged.

Astra runtime supports OpenAI-compatible Responses / Chat Completions and Converse. Keep a supported
source API where possible; a Converse selection requires request/response mapping and capability checks,
not Claude-specific temperature or penalty rewrites. Use `bedrock-runtime.{region}.amazonaws.com/openai/v1`
for OpenAI-compatible runtime calls, CRIS ids, and runtime IAM permissions. Astra Standard mantle supports `us-east-1` and `us-west-2`.

## chat-completions-to-responses

- `resolution_kind`: `ux_choice`
- Source (OpenAI): `client.chat.completions.create(...)`, `messages=[...]`, reads `choices[0].message.content`
- Target (mantle GPT): `client.responses.create(...)`, `input=...`, reads `output_text`
- Chat Completions support is **model-specific, not uniformly unverified.** All six GPT-6 models (Astra, Sol, Luna, 6.1 Sol, 6.1 Terra, 6.3 Astra) and the GPT-5.6 family (Sol, Terra, Luna) list `Chat Completions` as a supported API on both `bedrock-mantle` and `bedrock-runtime` CRIS (per their model cards — see `openai-on-bedrock.md` § Access Paths). For these models, a Chat Completions source MAY keep `chat.completions.create` and `choices[0].message` parsing unchanged — **reshape to Responses is OPTIONAL**, driven only by a Responses-only feature (runtime prompt caching, reasoning-item round-trips on `bedrock-runtime`) or a demonstrated account-specific constraint, not by a blanket assumption that Chat Completions is unsupported. GPT-5.5 / GPT-5.4 follow the same rule: their model cards (read 2026-11-06 — [GPT-5.4](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-54.html), [GPT-5.5](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-55.html)) list `Chat Completions` as supported on both `bedrock-mantle` and `bedrock-runtime` (`us.`/`global.` CRIS ids), so the reshape is OPTIONAL for them too. Plan a reshape only when the selected model's card leaves Chat Completions unchecked on the selected endpoint, and probe the target account before committing, as for any model.

### detect_grep

```bash
grep -rEn 'chat\.completions\.create' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
grep -rEn 'choices\[0\]\.(message|delta)' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
```

`user_visible` classification: `true` when the response shape is surfaced to users or persisted (chat transcript rendering, stored conversation history, streaming to a UI); `false` for internal one-shot calls whose text is consumed programmatically.

## reasoning-items-must-round-trip

- `resolution_kind`: `impl_path`
- On Responses, preserve output items (including reasoning items) when replaying multi-turn or tool-calling
  flows. On Chat Completions, preserve messages and tool-call ids instead; do not apply Responses item shapes.
- Detection: any Responses-API call that builds the next turn's `input` from message text alone rather than appending `response.output`.

### detect_grep

```bash
grep -rEn 'responses\.create' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
grep -rEn 'function_call_output|tool_call' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
```

## endpoint-path-and-credential

- `resolution_kind`: `impl_path`
- For a mantle selection, base URL must be `https://bedrock-mantle.{region}.api.aws/openai/v1` — the `openai/v1` segment is required and differs from the `v1` path other mantle models use. A hardcoded `/v1` returns 404.
- The API key must be a Bedrock API key or an auto-refreshing token provider, **not** an existing OpenAI key. A long-lived `OPENAI_API_KEY` read from the environment will fail authentication.
- Mantle IAM uses project-scoped inference actions and bearer-token authorization; `bedrock:InvokeModel`
  does not authorize mantle calls. Runtime CRIS selections use runtime permissions instead.
- Not user-visible — always `user_visible: false`, `resolution_kind: impl_path`. Apply without prompting.

## prompt-caching-availability

- `resolution_kind`: `impl_path`
- Prompt caching with request parameters (explicit mode) is listed on GPT-5.6 and GPT-6 only. The GPT-5.5 / GPT-5.4 cards (read 2026-11-06) list only implicit caching on `bedrock-runtime` Responses (automatic, no request parameters) and none on mantle — do not emit caching configuration for `openai.gpt-5.5` or `openai.gpt-5.4` on either endpoint.

- Astra lists implicit and explicit prompt caching on mantle Responses, with **30-minute cache-write** rates.
  Do not inherit GPT-5.6's minimum-prefix, breakpoint, or cached-input quota-exemption rules.
  Verify caching on the selected API; do not transfer mantle behavior to runtime or Chat.

---

## Cross-family parameter-surface deltas

Everything below applies when the target is **not** the same model — Claude, Nova, DeepSeek, or `gpt-oss`.

---

## sampling-parameters-removed

Apply this rule FIRST when the selected target does not support sampling controls,
including Opus 5.5 with its required adaptive thinking. Skip the temperature-range
and top-p pass-through sections below for that target. Verify the target model
and thinking mode before applying those generic sections to other models.

- Source: `temperature`, `top_p` / `topP`, `top_k` / `topK`, including framework defaults.
- Target: omit these fields from Converse `inferenceConfig`, native request bodies,
  and `additionalModelRequestFields`. Do not clamp, rescale, or disable thinking.
- Detect with `rg -n 'temperature|top_p|topP|top_k|topK' <REPO>`; trace request builders,
  framework defaults, UI controls and user-editable configuration for every hit.
- For user-visible controls, emit `resolution_kind: ux_choice` and
  `option_set_id: parameter_removed`. All three existing options remove the field
  from the request; the confirmed option determines how to change the control.
- For backend constants, emit `resolution_kind: impl_path` without `option_set_id`;
  the default removes unsupported fields and records `impl_path_default`.
- Missing confirmation uses the existing safe-default/TODO rule. An unresolved
  control is not a compatible completed migration. Do not restore Opus 4.8 as a fallback.

## temperature-range-mismatch

**Applies only to a target and thinking mode verified to accept sampling.**

- `resolution_kind`: `ux_choice`
- `option_set_id`: `range_narrowed`
- Source (OpenAI): `temperature ∈ [0, 2]`
- Target (Bedrock/Claude): `temperature ∈ [0, 1]`
- **Bedrock REJECTS out-of-range** with `ValidationException: temperature must be ≤ 1`. Bedrock does NOT silently clamp. All clamp/rescale templates below MUST include the explicit transformation.

### detect_grep

Run all of these and merge hits. Each line should be evaluated for `user_visible`:

```bash
grep -rEn 'Slider\([^)]*[Tt]emperature' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
grep -rEn 'NumberInput\([^)]*[Tt]emperature' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
grep -rEn '[Tt]emperature.*max[[:space:]]*=[[:space:]]*[12](\.[0-9]+)?' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
grep -rEn 'temperature[[:space:]]*=[[:space:]]*1\.[2-9]|temperature[[:space:]]*=[[:space:]]*[2]\.[0-9]+' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
```

`user_visible` classification:

- `true` if hit is inside a `Slider(...)`, `NumberInput(...)`, form field config, env var read by user, or CLI flag definition.
- `false` if hit is a hardcoded constant in backend code with no UI/config exposure.

### Code templates

#### `range_narrowed_1` — Cap UI to target range

Modify the user-visible control to use target's range. Backend passes value through unchanged.

```python
# Before
Slider(id="Temperature", initial=1, min=0, max=2, step=0.1)

# After
Slider(id="Temperature", initial=1, min=0, max=1, step=0.1)
```

```typescript
// Before
<Slider name="temperature" min={0} max={2} step={0.1} defaultValue={1} />

// After
<Slider name="temperature" min={0} max={1} step={0.1} defaultValue={1} />
```

#### `range_narrowed_2` — Linear rescale

UI keeps source range; backend rescales before API call.

```python
# UI unchanged: Slider(id="Temperature", initial=1, min=0, max=2, step=0.1)

# At call site:
SOURCE_MAX = 2.0
TARGET_MAX = 1.0
def to_bedrock_temperature(ui_value: float) -> float:
    # Rescale [0, SOURCE_MAX] to [0, TARGET_MAX] preserving relative intent.
    return ui_value * (TARGET_MAX / SOURCE_MAX)

temperature = to_bedrock_temperature(cl.user_session.get("temperature"))
chat_llm = ChatBedrockConverse(model_id=model_id, temperature=temperature, ...)
```

```typescript
// UI unchanged: max={2}
const SOURCE_MAX = 2.0;
const TARGET_MAX = 1.0;
const toBedrockTemperature = (uiValue: number) => uiValue * (TARGET_MAX / SOURCE_MAX);

const temperature = toBedrockTemperature(userSession.get("temperature"));
```

#### `range_narrowed_3` — Keep UI + add description note

UI keeps source range; add a description; backend clamps.

```python
# Before
Slider(id="Temperature", initial=1, min=0, max=2, step=0.1)

# After
Slider(
    id="Temperature",
    initial=1,
    min=0,
    max=2,
    step=0.1,
    description="Note: values above 1.0 are clamped to 1.0 (Bedrock/Claude limit)",
)

# At call site:
temperature = min(cl.user_session.get("temperature"), 1.0)
```

#### `range_narrowed_4` — Keep UI + fail loud

UI keeps source range; backend raises a clear error if out-of-range.

```python
# UI unchanged.

# At call site:
temperature = cl.user_session.get("temperature")
if temperature > 1.0:
    raise ValueError(
        f"Bedrock/Claude only supports temperature 0-1; got {temperature}. "
        "Lower the slider value or migrate to a different option."
    )
```

---

## presence-penalty-removed

- `resolution_kind`: `ux_choice`
- `option_set_id`: `parameter_removed`
- Source (OpenAI): `presence_penalty ∈ [-2.0, 2.0]`
- Target (Bedrock Converse): not supported. There is no equivalent.

### detect_grep

```bash
grep -rEn 'presence_penalty' <REPO> --include="*.py" --include="*.js" --include="*.ts" --include="*.json" | grep -v node_modules | grep -v __pycache__
grep -rEn '[Pp]resence.*[Pp]enalty' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
```

### Code templates

#### `parameter_removed_1` — Drop control + remove from API

```python
# Before:
Slider(id="PresencePenalty", initial=0, min=-2, max=2, step=0.1)
# ... later:
client.chat.completions.create(model=..., messages=..., presence_penalty=cl.user_session.get("presence_penalty"))

# After: remove the Slider entirely. Remove the parameter from the API call.
client.converse(modelId=..., messages=...)  # no presence_penalty
```

#### `parameter_removed_2` — Hide control + ignore in API

```python
# Before:
Slider(id="PresencePenalty", initial=0, min=-2, max=2, step=0.1)

# After: keep it in the form but disable, and remove the param from the API call.
Slider(
    id="PresencePenalty",
    initial=0,
    min=-2,
    max=2,
    step=0.1,
    disabled=True,
    description="Disabled — Bedrock has no presence_penalty equivalent",
)
# API call as in option 1: parameter omitted.
```

#### `parameter_removed_3` — Inert decoration

UI control rendered as before, accepts input, but the value is discarded.

```python
# UI unchanged.

# At call site: read the value but do not pass it to Bedrock.
_ = cl.user_session.get("presence_penalty")  # discarded
client.converse(modelId=..., messages=...)
```

---

## frequency-penalty-removed

Identical structure to `presence-penalty-removed`. Same option set, same templates with `frequency_penalty` substituted.

### detect_grep

```bash
grep -rEn 'frequency_penalty' <REPO> --include="*.py" --include="*.js" --include="*.ts" --include="*.json" | grep -v node_modules | grep -v __pycache__
grep -rEn '[Ff]requency.*[Pp]enalty' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
```

---

## top-p-default-mismatch

**Applies only to a target and thinking mode verified to accept sampling.**

- `resolution_kind`: `impl_path`
- Source (OpenAI): `top_p` default `1.0`, range `[0, 1]`
- Target (Bedrock/Claude): `top_p` default `0.999`, range `[0, 1]`

The range is identical. The default differs by 0.001 — too small to be worth a user question. **Default action**: pass the user's `top_p` value through unchanged. If the source code did not set `top_p` explicitly, do not set it on the Bedrock side either (Bedrock's own default kicks in).

Document the choice in the rewriter's returned notes field:

```
top_p: passed through unchanged (OpenAI default 1.0, Claude default 0.999, range identical)
```

---

## response-format-json-mode-removed

- `resolution_kind`: `impl_path`
- Source (OpenAI): `response_format={"type": "json_object"}` or `{"type": "json_schema", "json_schema": {...}}`
- Target (Bedrock/Claude): no `response_format` parameter. Two viable patterns:

### Default selection logic

Read the selected target and its thinking constraints before choosing a pattern. **Opus 5.5 must use Pattern C:** it rejects forced `any`/`tool` choice and assistant prefill, and its thinking cannot be disabled. A model-enforced schema guarantee is not available on this path; if that guarantee is mandatory, keep the migration blocked until a compatible target or an application-validation contract is explicitly accepted.

Use Pattern A only when the model and thinking mode are verified to support forced tool choice. Use Pattern B only when assistant prefill is explicitly supported. Do not assume either capability from the Claude family name. For unverified cases, use a validated Pattern C implementation or fail closed; do not automatically fall back to Opus 4.8.

#### Pattern A — forced tool use (verified compatible targets only; never Opus 5.5)

```python
# Before
response = client.chat.completions.create(
    model="gpt-5.4",
    messages=messages,
    response_format={"type": "json_schema", "json_schema": {"name": "Result", "schema": {"type": "object", "properties": {"answer": {"type": "string"}}}}},
)
result = json.loads(response.choices[0].message.content)

# After: model is forced to call the tool, which acts as the JSON schema.
tool_config = {
    "tools": [{"toolSpec": {"name": "Result", "inputSchema": {"json": {"type": "object", "properties": {"answer": {"type": "string"}}}}}}],
    "toolChoice": {"tool": {"name": "Result"}},
}
response = bedrock.converse(modelId="us.anthropic.claude-sonnet-4-6", messages=messages_bedrock, toolConfig=tool_config)
tool_use_block = next(b for b in response["output"]["message"]["content"] if "toolUse" in b)
result = tool_use_block["toolUse"]["input"]
```

#### Pattern B — prefill (verified compatible targets only; never Opus 5.5)

```python
# Before
response = client.chat.completions.create(
    model="gpt-5.4",
    messages=messages,
    response_format={"type": "json_object"},
)

# After: prefill the assistant turn with `{` to constrain the start of output.
messages_bedrock = messages_bedrock + [{"role": "assistant", "content": [{"text": "{"}]}]
response = bedrock.converse(modelId=..., messages=messages_bedrock, ...)
response_text = "".join(block["text"] for block in response["output"]["message"]["content"] if "text" in block)
stop_reason = response.get("stopReason", "unknown")
if not response_text or stop_reason in ("max_tokens", "model_context_window_exceeded", "guardrail_intervened", "content_filtered", "refusal", "tool_use"):
    raise ValueError(f"No complete text response (stopReason={stop_reason})")
output = "{" + response_text
result = json.loads(output)
```

#### Pattern C — automatic tools with application validation (Opus 5.5)

Use the source schema (`{"type": "object"}` for plain JSON-object mode), validated
`target_model_id`, and the call's adapted `inference_config`. Reuse the application's
schema validator; this example requires `jsonschema`. It guarantees only that a
returned value passed application validation, not that the model always emits a valid
result. A refusal or output-limit stop fails immediately. Schema/format failures get
at most three attempts; keep a smaller existing retry budget if the source has one.
For Opus 5.5, the adapted configuration must omit unsupported sampling controls;
do not forward source `temperature`, `top_p`, or `top_k` settings unchanged.
This example is non-streaming; do not silently replace a source streaming contract
with it. Any buffering or retry behavior change must follow the confirmed decision.

```python
import json
import jsonschema

schema = source_schema
conversation = list(messages_bedrock)
tool_config = {
    "tools": [{"toolSpec": {"name": "Result", "inputSchema": {"json": schema}}}],
    "toolChoice": {"auto": {}},
}
for attempt in range(3):
    response = bedrock.converse(
        modelId=target_model_id,
        messages=conversation,
        inferenceConfig=inference_config,
        toolConfig=tool_config,
    )
    assistant_message = response["output"]["message"]
    conversation.append(assistant_message)  # Preserve signed reasoning blocks unchanged.
    stop_reason = response.get("stopReason", "unknown")
    if stop_reason not in ("end_turn", "stop_sequence", "tool_use"):
        raise ValueError(f"No complete structured response (stopReason={stop_reason})")
    tool_calls = [block["toolUse"] for block in assistant_message["content"] if "toolUse" in block]
    try:
        if tool_calls:
            if len(tool_calls) != 1 or tool_calls[0]["name"] != "Result":
                raise ValueError("Expected one Result tool call")
            result = tool_calls[0]["input"]
        else:
            text = "".join(block["text"] for block in assistant_message["content"] if "text" in block)
            result = json.loads(text)
        jsonschema.validate(result, schema)
    except (ValueError, jsonschema.ValidationError):
        feedback = [{"toolResult": {
            "toolUseId": call["toolUseId"],
            "content": [{"text": "Schema validation failed."}],
            "status": "error",
        }} for call in tool_calls]
        feedback.append({"text": "Return exactly one result matching the supplied JSON schema."})
        conversation.append({"role": "user", "content": feedback})
        if attempt == 2:
            raise ValueError("No schema-valid result after three attempts") from None
        continue
    if tool_calls:
        conversation.append({"role": "user", "content": [{"toolResult": {
            "toolUseId": tool_calls[0]["toolUseId"],
            "content": [{"text": "Result accepted."}],
            "status": "success",
        }}]})
    break
```

If the application continues the conversation, use this complete `conversation`
history, including assistant reasoning and tool-result acknowledgements. Do not
reconstruct assistant history from the displayed text or parsed `result`.

### detect_grep

```bash
grep -rEn 'response_format' <REPO> --include="*.py" --include="*.js" --include="*.ts" | grep -v node_modules | grep -v __pycache__
```

Document the choice in the rewriter's returned notes field, e.g.:

```
response_format: switched to tool_use (schema present at app.py:42); see bedrock-known-fixes for details
```

---

## Adding a new delta

When adding a delta to this reference:

1. Pick `resolution_kind` and (if `ux_choice`) `option_set_id` from the skill's defined sets.
2. Provide a `detect_grep` recipe narrow enough to avoid false positives. Test it on at least one real code sample.
3. For `ux_choice`, provide a code template per option in at least Python (and TS/JS if applicable).
4. Update the "last verified" date in this file's header.
