"""
Provide your custom reward function code below. Learn about the available libraries and templates that you can use
at: https://docs.aws.amazon.com/sagemaker/latest/dg/customize-model.html.

- You must add your evaluation logic in the reward_function() function
- Do not remove the lambda_handler() function or modify its schema as it is required to create the reward function
- Keep the INPUT SHAPES block at the end of this file, and the calls to it in reward_function() and lambda_handler()
"""

import json  # For JSON parsing - adjust imports based on your use case
import math  # For finite-number checks
import re  # For pattern matching and validation
from typing import Any, Dict, List, Optional, Tuple  # For type hints

# Add any other imports your use case requires

# ========================================================================================
#  NOTE: INITIAL SUGGESTION ONLY - MUST BE CUSTOMIZED
#
#     YOU MUST:
#     1. Review and update each section per YOUR use case
#     2. Customize the logic for YOUR SPECIFIC requirements
#     3. Replace example values (field names, thresholds, etc.) with your actual values
#     4. Test thoroughly before using
#
#     DO NOT use this code as-is. It will not work until you customize it.
# =========================================================================================


# =========================================================================================
# Reasoning-trace removal
# =========================================================================================
# Strip the model's reasoning trace before anything reads the response. Set
# STRIP_THINKING = False only when the metric plan records `score reasoning`: the
# metric scores the reasoning itself. Keep this section unchanged otherwise.
STRIP_THINKING = True

# Paired reasoning blocks, removed wherever they appear.
#   <think>…</think>               Qwen3, Qwen3.5/3.6, DeepSeek-R1-Distill, Nemotron 3 Nano
#   <|channel>thought…<channel|>   Gemma 4
_PAIRED_BLOCKS = [
    re.compile(r"<think>.*?</think>", re.DOTALL),
    re.compile(r"<\|channel>thought.*?<channel\|>", re.DOTALL),
]
# A closer with no opener means the chat template put the opening tag in the prompt
# (DeepSeek forces "<think>\n"), so everything before the last closer is reasoning.
_ORPHAN_CLOSERS = ["</think>", "<channel|>"]
# An opener with no closer means the trace was truncated — there is no answer after it.
_ORPHAN_OPENERS = ["<think>", "<|channel>thought"]
# GPT-OSS Harmony channels.
_HARMONY_FINAL = "<|channel|>final<|message|>"
_HARMONY_STOPS = ["<|return|>", "<|end|>", "<|call|>"]


def _flatten(content: Any) -> str:
    """Flatten a message's content, which may be a string or a list of blocks."""
    if isinstance(content, dict):
        content = [content]
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                # Nova 2 carries the trace in its own block type.
                if "reasoningContent" in block:
                    continue
                parts.append(str(block.get("text", "")))
            else:
                parts.append(str(block))
        return "".join(parts)
    return "" if content is None else str(content)


def strip_thinking_trace(response: Any) -> str:
    """Remove the model's reasoning trace and return only the final answer text.

    Covers `<think>` tags (Qwen3, DeepSeek-R1-Distill, Nemotron), Gemma 4's
    thought channel, GPT-OSS Harmony channels (special tokens kept or decoded
    away), and Nova 2's `reasoningContent` blocks. Output from a non-reasoning
    model passes through unchanged apart from `.strip()`.

    Returns "" when the response holds *only* reasoning — a truncated trace, or
    Harmony output with no final channel — so the caller scores it as no answer
    rather than scoring the reasoning as if it were one.
    """
    text = _flatten(response)

    # Harmony with special tokens intact: the answer is the last final-channel message.
    if _HARMONY_FINAL in text:
        text = text.rsplit(_HARMONY_FINAL, 1)[1]
        for stop in _HARMONY_STOPS:
            text = text.split(stop, 1)[0]
        return text.strip()
    if "<|channel|>" in text:
        return ""  # analysis/commentary channels only, no final answer
    # Harmony decoded with skip_special_tokens=True: "analysis…assistantfinal…".
    if text.lstrip().startswith("analysis") and "assistantfinal" in text:
        return text.rsplit("assistantfinal", 1)[1].strip()

    for pattern in _PAIRED_BLOCKS:
        text = pattern.sub("", text)
    for closer in _ORPHAN_CLOSERS:
        if closer in text:
            text = text.rsplit(closer, 1)[1]
    for opener in _ORPHAN_OPENERS:
        if opener in text:
            text = text.split(opener, 1)[0]

    return text.strip()


def answer_text(response: Any) -> str:
    """The response text every check reads, per STRIP_THINKING."""
    return strip_thinking_trace(response) if STRIP_THINKING else _flatten(response).strip()


# =========================================================================================
# SECTION 1: Helper function — answer extraction
# =========================================================================================
# TODO: UPDATE or REMOVE the helper function as per YOUR use case
# Note the below lines of code are examples and will not work for your use case
# You MUST update them to match YOUR use case
#
# Read the answer only where the output contract puts it: a response with no marker,
# more than one, or an empty one has no answer, so it can neither score by luck nor by
# listing several answers.
ANSWER_MARKER = re.compile(r"Answer:", re.IGNORECASE)  # TODO: the output contract's marker


def extract_answer(text: str) -> Optional[str]:
    """
    The answer after the output contract's marker, or None.

    Args:
        text: The response, its reasoning trace already removed

    Returns:
        The rest of the marker's line, or None when the marker is missing,
        repeated, or followed by nothing
    """
    markers = list(ANSWER_MARKER.finditer(text or ""))
    if len(markers) != 1:
        return None
    rest = text[markers[0].end() :].strip()
    # TODO: this example takes the marker's line; decide whether the contract
    # allows text after the answer.
    answer = rest.splitlines()[0].strip() if rest else ""
    return answer or None


# =========================================================================================
# SECTION 2: Helper function — number parsing
# =========================================================================================
# TODO: UPDATE or REMOVE the helper function as per YOUR use case
# Note the below lines of code are examples and will not work for your use case
# You MUST update them to match YOUR use case
_CURRENCY = re.compile(r"(?i)\\?\$|[€£¥]|\b(?:usd|eur|gbp|jpy|dollars?)\b")
_BOXED = re.compile(r"\\boxed\{(.*)\}")
_LATEX_FRACTION = re.compile(r"\\d?frac\{([^{}]+)\}\{([^{}]+)\}")
_THOUSANDS = re.compile(
    r"(?<=\d)[,\u2009\u202f ](?=\d{3}(?!\d))"
)  # 2,125, 2 125 and thin-space grouping
_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


def parse_number(text: Optional[str]) -> Optional[float]:
    """
    Parse a number the output contract accepts, or None.

    Accepts thousands separators (2,125 is 2125, never 2), currency, a percent sign
    (removed, not divided by 100: "50%" is 50.0, so convert in the reward function when the
    plan counts 50% and 0.5 as the same answer),
    LaTeX \\boxed{} and \\frac{a}{b}, and a/b. The whole text must be the number:
    "2125 apples" is not a number here. NaN and infinities are not numbers.

    Args:
        text: The extracted answer

    Returns:
        The value as a finite float, or None
    """
    if not text:
        return None
    value = text.strip()
    boxed = _BOXED.fullmatch(value)
    if boxed:
        value = boxed.group(1).strip()
    value = _LATEX_FRACTION.sub(r"\1/\2", value)
    value = _CURRENCY.sub("", value)
    value = _THOUSANDS.sub("", value)
    # Only grouping spaces go (above); any other space is part of the text, so "1 2" is not 12.
    value = value.strip()
    if value.endswith("%"):
        value = value[:-1].rstrip()
    value = re.sub(r"\s*/\s*", "/", value)
    parts = value.split("/")
    if len(parts) > 2 or not all(_NUMBER.fullmatch(part) for part in parts):
        return None
    number = float(parts[0])
    if len(parts) == 2:
        denominator = float(parts[1])
        if denominator == 0:
            return None
        number /= denominator
    return number if math.isfinite(number) else None


# =========================================================================================
# SECTION 3: Sample reward function
# =========================================================================================
# TODO: UPDATE or REMOVE the reward function as per YOUR use case
# Note the below lines of code are examples and will not work for your use case
# You MUST update them to match YOUR use case
def reward_function(sample: Dict[str, Any], index: int) -> Dict[str, Any]:
    """
    Args:
        sample: A dataset row, or a row from online evaluation of a deployed endpoint (a span, or a {"id", "query", "model_response"} row)
        index: Sample index in batch

    Returns:
        Dictionary with reward scores and metrics, or an error entry from refusal() for a row that cannot be scored
    """
    # ========================================================================
    # SECTION 4: Parse input
    # ========================================================================
    # TODO: UPDATE logic to parse the input as per YOUR use case
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case, except the lines a comment below says to keep
    #
    # The evaluation framework sends each sample with these fields:
    #   model_response: str — the model's generated text
    #   query: str — the original prompt sent to the model
    #   response: str — ground truth from the dataset
    #   reference_answer: dict {"text": str} OR str — ground truth (type varies)
    #   id: str — unique sample identifier
    #
    # A span from online evaluation has none of these fields (it may carry an empty `reference_answer`):
    # read_span() takes its id, prompt and response from the span. Keep the `online` branch below, which
    # is the only code that reads a span.
    #
    # A row without model_response is in another dataset format. Raise so the
    # row is reported as a scoring failure instead of silently scoring 0.
    online = is_span(sample)
    if online:
        sample_id, question, response = read_span(sample)
        # Keep this check: a span with no response text is refused, because the service records an
        # error where a score of 0 would look real
        if not response.strip():
            return refusal(
                sample_id,
                "MODEL_RESPONSE_NOT_FOUND",
                f"No model response text was found in the {OUTPUT_MESSAGES} attribute of the {DETAILS_EVENT} event or of the span.",
            )
    else:
        if "model_response" not in sample:
            raise ValueError(
                "sample has no 'model_response'; the dataset must be in SageMaker AI Evaluation format"
            )
        sample_id = row_id(sample, index)
        response = sample.get("model_response", "")
        question = sample.get("query", "")

    # reference_answer may be a dict or a plain string — handle both
    ref_answer = sample.get("reference_answer", "")
    if isinstance(ref_answer, dict):
        reference_answer = ref_answer.get("text", "") or sample.get("response", "")
    else:
        reference_answer = ref_answer or sample.get("response", "")
    has_reference = bool(reference_answer)

    # Read the answer from the response with its reasoning trace removed
    answer = extract_answer(answer_text(response))
    predicted = parse_number(answer)
    expected = parse_number(str(reference_answer))

    # Compute only the metrics the plan names. exact_match is emitted only on rows
    # with a gold answer, so its mean is the accuracy over those rows.
    metric_values = {"format_valid": 1.0 if predicted is not None else 0.0}
    if expected is not None:
        metric_values["exact_match"] = (
            1.0
            if predicted is not None
            and math.isclose(predicted, expected, rel_tol=1e-9, abs_tol=1e-9)
            else 0.0
        )

    # ========================================================================
    # SECTION 5: Compute reward scores
    # ========================================================================
    # TODO: UPDATE logic to compute aggregate score
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case
    # Aggregate reward computation: exact_match where the row has a gold answer. Without one (online
    # evaluation sends no reference) there is no exact_match, so the aggregate is format_valid rather
    # than a 0 that would read as a real score
    aggregate_reward = metric_values.get("exact_match", metric_values.get("format_valid", 0.0))

    # ========================================================================
    # SECTION 6: Form the metrics list
    # ========================================================================
    # TODO: UPDATE logic to compute metrics list
    # Note the below lines of code are examples and will not work for your use case
    # When you replace these metrics, leave out any that needs the reference when the row has none: a 0 would read as a real score
    metrics = [
        {"name": name, "value": float(value), "type": "Metric"}
        for name, value in metric_values.items()
    ]

    # Keep this check when you replace the metrics: a row with no reference and no computed metric is refused, not scored 0
    if not has_reference and not metrics:
        return refusal(
            sample_id,
            "REFERENCE_REQUIRED",
            "No metric could be computed for this row without a reference answer.",
        )

    # ========================================================================
    # SECTION 7: Return output
    # ========================================================================
    # TODO: UPDATE the return statement to return YOUR output
    # UPDATE the key before creating the evaluator
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case

    return {
        "id": sample_id,  # Use the id from the evaluation framework
        "aggregate_reward_score": float(aggregate_reward),
        "metrics_list": metrics,
    }


def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """
    AWS Lambda Handler for reward function.
    The event is a list of rows, one row, or an object whose `body` holds either. The Lambda returns
    one entry per row, in input order, each echoing the row's id: reward_function()'s result, or an
    error entry. With several rows, a row that raises gets a ROW_NOT_SCORED entry and the others are scored.
    """
    try:
        rows = get_rows(event)
        results = []
        for index, row in enumerate(rows):
            try:
                results.append(reward_function(row, index))
            except Exception as e:
                if len(rows) == 1:
                    raise
                # The entry and the log name the exception's class only: a row is customer content
                print(f"[ERROR] reward_function failed on row {index}: {type(e).__name__}")
                results.append(
                    refusal(
                        row_id(row, index),
                        "ROW_NOT_SCORED",
                        f"The row could not be scored: {type(e).__name__}.",
                    )
                )

        # body MUST be a JSON string (not a parsed list).
        # The container rejects lists with:
        #   "Lambda response body must be a JSON string, got <class 'list'>"
        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(results),
        }
    except Exception as e:
        return {"statusCode": 400, "body": json.dumps({"error": str(e)})}


# =========================================================================================
# INPUT SHAPES: keep this block, and the calls to it in reward_function() and lambda_handler()
# =========================================================================================
# An evaluation job sends a dataset row with the model's response added: `model_response`, or an
# assistant turn in `messages`. Online evaluation of a deployed endpoint sends {"id", "query",
# "model_response"} rows, or the span the endpoint recorded, as stored. A span has `traceId`,
# `spanId`, and `events` or `attributes`, and none of the fields of a row. Its prompt and response
# are JSON strings of OpenTelemetry GenAI messages in the attributes below, set on the event named
# below or, from some producers, on the span itself. These names come from the OpenTelemetry GenAI
# semantic conventions (https://opentelemetry.io/docs/specs/semconv/gen-ai/) and may change.
DETAILS_EVENT = "gen_ai.client.inference.operation.details"
INPUT_MESSAGES = "gen_ai.input.messages"
OUTPUT_MESSAGES = "gen_ai.output.messages"
ROW_FIELDS = ("model_response", "messages", "response", "completion", "prompt", "query")


def has_row_field(row: Dict[str, Any]) -> bool:
    """True for a row: it holds the response or the prompt in a field of its own, which a span does not."""
    return any(field in row for field in ROW_FIELDS)


def is_span(row: Any) -> bool:
    """True for a span from online evaluation of a deployed endpoint."""
    return (
        isinstance(row, dict)
        and "traceId" in row
        and "spanId" in row
        and ("events" in row or "attributes" in row)
        and not has_row_field(row)
    )


def part_text(part: Any) -> str:
    """The text of a message part: a plain string, or a {"type": "text", "content" | "text": ...} part."""
    if isinstance(part, str):
        return part
    if not isinstance(part, dict) or part.get("type", "text") != "text":
        return ""
    content = part.get("content") if part.get("content") is not None else part.get("text")
    if content is None:
        return ""
    # A structured response arrives as an object
    return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)


def messages_text(messages: Any) -> str:
    """Join the text of GenAI messages: [{"role", "parts": [{"type": "text", "content"}]}].

    The text parts of a message are joined as they are, and the messages with a newline, without roles.
    A message without text in `parts` may hold it in `content`: a string, or a list of such parts.
    """
    if isinstance(messages, str):
        try:
            parsed = json.loads(messages)
        except ValueError:
            # Plain text is the text. A JSON value that does not parse, a truncated one, holds none
            return "" if messages.lstrip()[:1] in ("[", "{") else messages
        if isinstance(parsed, str):
            return parsed
        if not isinstance(parsed, (list, dict)):
            return messages
        messages = parsed
    if isinstance(messages, dict):
        messages = [messages]
    texts = []
    for message in messages if isinstance(messages, list) else []:
        if not isinstance(message, dict):
            continue
        parts = message.get("parts")
        found = [part_text(part) for part in parts] if isinstance(parts, list) else []
        if not any(found):
            content = message.get("content")
            found = [
                part_text(part) for part in (content if isinstance(content, list) else [content])
            ]
        texts.append("".join(found))
    return "\n".join(text for text in texts if text)


def span_text(span: Dict[str, Any], key: str) -> str:
    """Text of the attribute `key`: from the span's details event, else from the span's attributes."""
    sources = [
        event.get("attributes")
        for event in span.get("events") or []
        if isinstance(event, dict) and event.get("name") == DETAILS_EVENT
    ]
    sources.append(span.get("attributes"))
    for attributes in sources:
        text = messages_text(attributes.get(key)) if isinstance(attributes, dict) else ""
        if text.strip():
            return text
    return ""


def span_id(span: Dict[str, Any]) -> str:
    """The id of a span: its `id`, else `<traceId>/<spanId>`."""
    return str(span.get("id") or f"{span['traceId']}/{span['spanId']}")


def read_span(span: Dict[str, Any]) -> Tuple[str, str, str]:
    """Return (id, prompt, response) of a span."""
    return span_id(span), span_text(span, INPUT_MESSAGES), span_text(span, OUTPUT_MESSAGES)


def row_id(row: Any, index: int) -> str:
    """The id of a row: a span's id, else the row's `id`, else its position in the call."""
    if is_span(row):
        return span_id(row)
    return (
        str(row.get("id", f"sample-{index:03d}"))
        if isinstance(row, dict)
        else f"sample-{index:03d}"
    )


def refusal(sample_id: str, code: str, message: str) -> Dict[str, Any]:
    """The error entry for a row the Lambda does not score: the service records an error, not a score."""
    return {"id": sample_id, "errorCode": code, "errorMessage": message}


def get_rows(event: Any) -> List[Any]:
    """The rows of one call: a list, one row, or an object whose `body` holds either (as a list or a JSON string)."""
    # A row or a span is a row even when it has a `body` field of its own
    is_wrapper = isinstance(event, dict) and not is_span(event) and not has_row_field(event)
    body = event.get("body") if is_wrapper else None
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            body = None
    if isinstance(body, (list, dict)):
        event = body
    rows = event if isinstance(event, list) else [event]
    if not rows:
        raise ValueError("the event holds no sample")
    return rows
