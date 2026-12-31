"""
Provide your custom reward function code below. Learn about the available libraries and templates that you can use
at: https://docs.aws.amazon.com/sagemaker/latest/dg/customize-model.html.

- You must add your evaluation logic in the reward_function() function
- Do not remove the lambda_handler() function or modify its schema as it is required to create the reward function
- Keep the INPUT SHAPES block at the end of this file, and the calls to it in reward_function() and lambda_handler()
"""

import json  # For JSON parsing - adjust imports based on your use case
import re  # For pattern matching and validation
from typing import Any, Dict, List, Optional, Tuple, Union  # For type hints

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
# SECTION 1: Helper function — content normalization
# =========================================================================================
# Nova messages use content as a string, a list of {"type":"text","text":"..."} chunks,
# or a dict with a "text" key. This helper normalizes all forms to a plain string.
def content_to_text(content: Any) -> str:
    """
    Normalize Nova message content to a plain string.

    Args:
        content: String, list of text chunks, or dict with "text" key

    Returns:
        Plain text string
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(item["text"])
            else:
                parts.append(str(item))
        return "".join(parts)
    if isinstance(content, dict) and "text" in content:
        return content["text"]
    return str(content)


# =========================================================================================
# SECTION 2: Helper function — ground truth extraction
# =========================================================================================
# Nova reference_answer can be a dict with flexible keys (answer, label, sentiment, etc.),
# a JSON string, or a plain string.
def is_added_text(ground_truth: Dict[str, Any]) -> bool:
    """True when "text" is the JSON the evaluation framework added to an object
    that had no "text" of its own, rather than an answer the dataset supplied."""
    text = ground_truth.get("text")
    if not isinstance(text, str):
        return False
    try:
        return json.loads(text) == {k: v for k, v in ground_truth.items() if k != "text"}
    except ValueError:
        return False


def coerce_ground_truth(ground_truth: Union[str, Dict[str, Any], Any]) -> Optional[str]:
    """
    Extract the ground-truth answer as a string from reference_answer.

    Args:
        ground_truth: Dict, JSON string, or plain string

    Returns:
        Ground truth string, or None if not found
    """
    if ground_truth is None:
        return None

    if isinstance(ground_truth, str):
        s = ground_truth.strip()
        if not s:
            return None
        if s.startswith("{") or s.startswith("["):
            try:
                ground_truth = json.loads(s)
            except Exception:
                return s
        else:
            return s

    if isinstance(ground_truth, dict):
        for key in ("ground_truth", "answer", "label", "sentiment", "polarity", "target"):
            if key in ground_truth and ground_truth[key] is not None:
                return str(ground_truth[key])
        # The evaluation framework adds "text" to an object that had no "text" of its
        # own, set to that object's JSON, so a dataset object with one key arrives with
        # two. A "text" the dataset supplied is the answer; otherwise read the object's
        # one original key.
        text = ground_truth.get("text")
        if isinstance(text, str) and text.strip() and not is_added_text(ground_truth):
            return text
        others = [value for key, value in ground_truth.items() if key != "text"]
        if len(others) == 1 and others[0] is not None:
            return str(others[0])
        if isinstance(text, str) and text.strip():
            return text
        return None

    return str(ground_truth)


# =========================================================================================
# SECTION 3: Helper function — number extraction
# =========================================================================================
# TODO: UPDATE or REMOVE the helper function as per YOUR use case
# Note the below lines of code are examples and will not work for your use case
# You MUST update them to match YOUR use case
def extract_number(text: str) -> Optional[float]:
    """
    Extract numerical answer from text.
    Looks for numbers after answer keywords, or returns the last number found.

    Args:
        text: Text containing a numerical answer

    Returns:
        Extracted number as float, or None if no number found
    """
    if not text:
        return None

    # Try to find numbers after common answer keywords
    answer_patterns = [
        r"(?:equals|is|answer is|result is|=)\s*(-?\d+\.?\d*)",
        r"(?:answer|result|solution):\s*(-?\d+\.?\d*)",
    ]

    for pattern in answer_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                pass

    # Fallback: find all numbers and return the last one (likely the answer)
    pattern = r"-?\d+\.?\d*"
    matches = re.findall(pattern, text)

    if matches:
        try:
            return float(matches[-1])
        except ValueError:
            return None

    return None


# =========================================================================================
# SECTION 4: Helper function — reasoning quality
# =========================================================================================
# TODO: UPDATE or REMOVE the helper function as per YOUR use case
# Note the below lines of code are examples and will not work for your use case
# You MUST update them to match YOUR use case
def compute_reasoning_quality(response: str) -> float:
    """
    Compute reasoning quality score based on response characteristics.
    This is a simple heuristic - customize based on your needs.

    Args:
        response: The model's response text

    Returns:
        Quality score between 0.0 and 1.0
    """
    if not response:
        return 0.0

    score = 0.0

    # Check for reasoning indicators (customize these for your use case)
    reasoning_indicators = [
        "because",
        "therefore",
        "thus",
        "since",
        "so",
        "first",
        "second",
        "then",
        "finally",
        "step",
        "calculate",
        "compute",
        "equals",
    ]

    response_lower = response.lower()

    # Award points for reasoning indicators (max 0.55)
    indicator_count = sum(1 for indicator in reasoning_indicators if indicator in response_lower)
    score += min(indicator_count * 0.11, 0.55)

    # Award points for response length (indicates detailed reasoning, max 0.25)
    if len(response) > 30:
        score += 0.05
    if len(response) > 60:
        score += 0.1
    if len(response) > 120:
        score += 0.1

    # Award points for structured response (max 0.2)
    if "\n" in response or "." in response:
        score += 0.2

    return min(score, 1.0)


# =========================================================================================
# SECTION 5: Helper function — answer extraction
# =========================================================================================
# TODO: UPDATE or REMOVE the helper function as per YOUR use case
# Note the below lines of code are examples and will not work for your use case
# You MUST update them to match YOUR use case
def extract_answer(response: str) -> Optional[str]:
    """
    Extract the answer from a Nova model response.
    Looks for <|begin_of_solution|>...<|end_of_solution|> blocks and \\boxed{} patterns.

    Args:
        response: The model's response text

    Returns:
        Extracted answer string, or None if not found
    """
    if not response:
        return None

    # Try solution block first
    solution_match = re.search(
        r"<\|begin_of_solution\|>(.*?)<\|end_of_solution\|>",
        response,
        re.DOTALL,
    )
    if solution_match:
        boxed = re.findall(r"\\boxed\{([^}]+)\}", solution_match.group(1))
        if boxed:
            return boxed[-1].strip()

    # Fallback: boxed anywhere
    boxed = re.findall(r"\\boxed\{([^}]+)\}", response)
    if boxed:
        return boxed[-1].strip()

    return None


# =========================================================================================
# SECTION 6: Sample reward function
# =========================================================================================
# TODO: UPDATE or REMOVE the reward function as per YOUR use case
# Note the below lines of code are examples and will not work for your use case
# You MUST update them to match YOUR use case
def reward_function(sample: Dict[str, Any], index: int) -> Dict[str, Any]:
    """
    Args:
        sample: A dataset row (messages, reference_answer), or a row from online evaluation of a deployed endpoint
            (a span, or a {"id", "query", "model_response"} row)
        index: Sample index in batch

    Returns:
        Dictionary with reward scores and metrics, or an error entry from refusal() for a row that cannot be scored
    """
    # ========================================================================
    # SECTION 7: Parse input
    # ========================================================================
    # TODO: UPDATE logic to parse the input as per YOUR use case
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case, except the lines a comment below says to keep
    messages = sample.get("messages", [])
    ground_truth = sample.get("reference_answer", {})

    # A span from online evaluation has no `messages` (it may carry an empty `reference_answer`):
    # read_span() takes its id, prompt and response from the span. Keep the `online` branch below, which
    # is the only code that reads a span. An online {"id", "query", "model_response"} row has no
    # `messages`, and its response is `model_response`.
    #
    # A row with neither an assistant turn nor a model_response is in another dataset format.
    # Raise so the row is reported as a scoring failure instead of silently scoring 0.
    online = is_span(sample)
    question = ""  # The prompt of an online row; a dataset row's prompt is in `messages`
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
        sample_id = row_id(sample, index)
        response = ""
        if any(
            isinstance(m, dict) and m.get("role") in ("assistant", "nova_assistant")
            for m in messages
        ):
            # Get the assistant's response (last message with role assistant or nova_assistant)
            for msg in messages:
                role = msg.get("role", "")
                if role in ("assistant", "nova_assistant"):
                    response = content_to_text(msg.get("content", ""))
        elif "model_response" in sample:
            question = content_to_text(sample.get("query"))
            response = content_to_text(sample["model_response"])
        else:
            raise ValueError(
                "sample has no assistant turn in 'messages'; the dataset must be in OpenAI format"
            )

    # Extract numerical answers
    predicted = extract_number(response)
    expected_str = coerce_ground_truth(ground_truth)
    expected = extract_number(expected_str) if expected_str else None
    has_reference = bool(expected_str)

    # Compute metrics
    exact_match = 0.0
    answer_present = 0.0
    reasoning_quality = compute_reasoning_quality(response)

    if predicted is not None and expected is not None:
        exact_match = 1.0 if abs(predicted - expected) < 1e-6 else 0.0
        answer_present = 1.0

    # ========================================================================
    # SECTION 8: Compute reward scores
    # ========================================================================
    # TODO: UPDATE logic to compute aggregate score
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case
    # exact_match and reasoning_quality, weighted 0.7 and 0.3. Without a reference there is no exact_match,
    # so the aggregate is reasoning_quality
    if has_reference:
        aggregate_reward = 0.7 * exact_match + 0.3 * reasoning_quality
    else:
        aggregate_reward = reasoning_quality

    # ========================================================================
    # SECTION 9: Form the metrics list
    # ========================================================================
    # TODO: UPDATE logic to compute metrics list
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case, except the lines a comment below says to keep
    # When you replace these metrics, leave out any that needs the reference when the row has none: a 0 would read as a real score
    metrics = []
    if has_reference:
        metrics.append({"name": "exact_match", "value": float(exact_match), "type": "Reward"})
        metrics.append({"name": "answer_present", "value": float(answer_present), "type": "Metric"})
    metrics.append(
        {"name": "reasoning_quality", "value": float(reasoning_quality), "type": "Metric"}
    )

    # Keep this check when you replace the metrics: a row with no reference and no computed metric is refused, not scored 0
    if not has_reference and not metrics:
        return refusal(
            sample_id,
            "REFERENCE_REQUIRED",
            "No metric could be computed for this row without a reference answer.",
        )

    # ========================================================================
    # SECTION 10: Return output
    # ========================================================================
    # TODO: UPDATE the return statement to return YOUR output
    # UPDATE the key before creating the evaluator
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case

    return {
        "id": sample_id,
        "aggregate_reward_score": float(aggregate_reward),
        "metrics_list": metrics,
    }


def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """
    AWS Lambda Handler for reward function.
    The event is a list of rows, one row, or an object whose `body` holds either. The Lambda returns
    one entry per row, in input order, each echoing the row's id: reward_function()'s result, or an
    error entry. With several rows, a row that raises gets a ROW_NOT_SCORED entry and the others are scored.
    Must return {"statusCode": 200, "body": results} where body is a parsed list.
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
    except Exception as e:
        # Report the failure rather than a 0 score, so the framework counts the
        # row as a scoring failure instead of a legitimately low score.
        print(f"[ERROR] reward_function failed: {e}")
        return {"statusCode": 400, "body": json.dumps({"error": str(e)})}

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": results,  # Must be a parsed list, NOT json.dumps()
    }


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
