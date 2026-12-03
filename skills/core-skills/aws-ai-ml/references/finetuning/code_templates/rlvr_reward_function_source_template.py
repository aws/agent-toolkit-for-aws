"""
Provide your custom reward function code below. Learn about the available libraries and templates that you can use
at: https://docs.aws.amazon.com/sagemaker/latest/dg/customize-model.html.

- You must add your evaluation logic in the reward_function() function
- Do not remove the lambda_handler() function or modify its schema as it is required to create the reward function
"""
# NOTEBOOK_EXEMPT: standalone Lambda reward function source, not a notebook template.


import json  # For JSON parsing - adjust imports based on your use case
import re  # For pattern matching and validation
import signal  # For the per-sample deadline in the handler section
import threading  # For the per-sample deadline in the handler section
from typing import Any, Dict, List, Optional  # For type hints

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
#     DO NOT use this code as-is. It will not work until you uncomment and customize it.
# =========================================================================================


# =========================================================================================
# SECTION 1: Helper function 1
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
            return float(matches[-1])  # Return last number instead of first
        except ValueError:
            return None

    return None


# =========================================================================================
# SECTION 2: Helper function 2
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
# SECTION 3: Sample reward function
# =========================================================================================
# TODO: UPDATE or REMOVE the reward function as per YOUR use case
# Note the below lines of code are examples and will not work for your use case
# You MUST update them to match YOUR use case
def reward_function(sample: Dict[str, Any], index: int) -> Dict[str, Any]:
    """
    Args:
        sample: Dictionary containing messages and reference_answer
        index: Sample index in batch

    Returns:
        Dictionary with reward scores and metrics
    """
    # ========================================================================
    # SECTION 4: Parse input
    # ========================================================================
    # TODO: UPDATE logic to parse the input as per YOUR use case
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case
    # Extract the response and reference (the Response and Gold rules in
    # finetuning/references/rlvr_reward_function.md). sample_response() in the handler
    # section reads the response.
    messages = sample.get("messages") or sample.get("prompt") or []
    if not isinstance(messages, list):
        messages = []
    reward_model = sample.get("reward_model") if isinstance(sample.get("reward_model"), dict) else {}
    reference = sample.get("reference_answer")
    if "ground_truth" in reward_model:
        reference_answer = reward_model.get("ground_truth")
    elif isinstance(reference, dict):
        reference_answer = reference.get("text", "")
    else:
        reference_answer = reference
    if reference_answer is None:
        reference_answer = ""
    elif not isinstance(reference_answer, str):
        reference_answer = json.dumps(reference_answer)

    # Get the question (training shape) and the response to score
    question = ""
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "user":
            question = msg.get("content", "")
    response = sample_response(sample)

    # Extract numerical answers
    predicted = extract_number(response)
    expected = extract_number(reference_answer)

    # Compute metrics
    exact_match = 0.0
    answer_present = 0.0
    reasoning_quality = compute_reasoning_quality(response)

    if predicted is not None and expected is not None:
        exact_match = 1.0 if abs(predicted - expected) < 1e-6 else 0.0
        answer_present = 1.0

    # ========================================================================
    # SECTION 5: Compute reward scores
    # ========================================================================
    # TODO: UPDATE logic to compute aggregate score
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case
    # Aggregate reward computation
    aggregate_reward = 0.7 * exact_match + 0.3 * reasoning_quality

    # ========================================================================
    # SECTION 6: Form the metrics list
    # ========================================================================
    # TODO: UPDATE logic to compute metrics list
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case
    metrics = [
        {"name": "exact_match", "value": float(exact_match), "type": "Reward"},
        {"name": "answer_present", "value": float(answer_present), "type": "Metric"},
        {"name": "reasoning_quality", "value": float(reasoning_quality), "type": "Metric"},
    ]

    # ========================================================================
    # SECTION 7: Return output
    # ========================================================================
    # TODO: UPDATE the return statement to return YOUR outout
    # UPDATE the key before creating the evaluator
    # Note the below lines of code are examples and will not work for your use case
    # You MUST update them to match YOUR use case

    return {
        "id": sample_id(sample, index),  # Use formatted index as fallback
        "aggregate_reward_score": float(aggregate_reward),
        "metrics_list": metrics,
    }


# =========================================================================================
# HANDLER SECTION: copy everything below unchanged; set only REWARD_FLOOR and the id key
# =========================================================================================
# The reward a sample gets when its scoring raises or runs past its deadline: the lowest
# score reward_function returns. The trainer scores a timed-out invocation 0.0, so a reward
# whose floor is 0.0 (a [0, 1] range) treats both alike.
REWARD_FLOOR = 0.0
# Per-sample deadline in seconds; keep it well below the trainer's reward timeout and the
# Lambda function's timeout.
SAMPLE_DEADLINE_SECONDS = 2.0
# The metric types the trainer accepts; exactly one metrics_list entry is a Reward.
METRIC_TYPES = ("Reward", "Metric")


def sample_id(sample: Any, index: int) -> str:
    """The sample's id: UPDATE the key to the id field of YOUR rows."""
    if isinstance(sample, dict) and sample.get("my_key") is not None:
        return str(sample["my_key"])
    return f"sample-{index:03d}"


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return ""


def sample_response(sample: Any) -> str:
    """The response to score: `model_response` (query/response rows), else `response` next
    to `reward_model` (Verl rows), else the last assistant message (training rows). In a
    query/response row `response` holds the gold, so it is never read there."""
    if not isinstance(sample, dict):
        return ""
    if isinstance(sample.get("model_response"), str):
        return sample["model_response"]
    reward_model = sample.get("reward_model")
    if isinstance(reward_model, dict) and reward_model and isinstance(sample.get("response"), str):
        return sample["response"]
    messages = sample.get("messages") or sample.get("prompt") or []
    response = ""
    for msg in messages if isinstance(messages, list) else []:
        if isinstance(msg, dict) and msg.get("role") == "assistant":
            response = _text(msg.get("content"))
    return response


def metrics_types_problems(result: Any) -> List[str]:
    """The self-test's metrics_types check on one result: every metrics_list[].type is one
    of METRIC_TYPES and exactly one entry is a Reward. Returns the problems; [] passes."""
    metrics = result.get("metrics_list") if isinstance(result, dict) else None
    if not isinstance(metrics, list):
        return ["metrics_list is not a list"]
    problems = []
    for i, metric in enumerate(metrics):
        kind = metric.get("type") if isinstance(metric, dict) else None
        if kind not in METRIC_TYPES:
            problems.append(f"metrics_list[{i}] has type {kind!r}, not one of {METRIC_TYPES}")
    rewards = sum(1 for m in metrics if isinstance(m, dict) and m.get("type") == "Reward")
    if rewards != 1:
        problems.append(f"metrics_list has {rewards} Reward entries; exactly one is required")
    return problems


class SampleDeadline(Exception):
    """A sample's scoring ran past SAMPLE_DEADLINE_SECONDS."""


def _on_deadline(signum: int, frame: Any) -> None:
    raise SampleDeadline()


def floor_result(sample: Any, index: int, error: str) -> Dict[str, Any]:
    """The result for a sample that could not be scored: the floor, with the error."""
    return {
        "id": sample_id(sample, index),
        "aggregate_reward_score": float(REWARD_FLOOR),
        "metrics_list": [],
        "metadata": {"error": error},
    }


def score_sample(sample: Any, index: int) -> Dict[str, Any]:
    """reward_function under the per-sample deadline; never raises."""
    timer = hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()
    previous = None
    try:
        if timer:
            previous = signal.signal(signal.SIGALRM, _on_deadline)
            signal.setitimer(signal.ITIMER_REAL, SAMPLE_DEADLINE_SECONDS)
        return reward_function(sample, index)
    except SampleDeadline:
        return floor_result(sample, index, f"deadline of {SAMPLE_DEADLINE_SECONDS} s exceeded")
    except Exception as e:  # noqa: BLE001 - one sample never fails the batch
        return floor_result(sample, index, f"{type(e).__name__}: {e}")
    finally:
        if timer:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)


def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """
    AWS Lambda Handler for reward function
    """
    try:
        # Extract batch from event
        batch = event.get("input", event) if isinstance(event, dict) else event
        if "batch" in event:
            batch = event.get("batch", [])
        elif "body" in event:
            body = json.loads(event.get("body", "{}"))
            batch = body.get("batch", [])

        if not batch:
            return {"error": "Missing or empty batch"}

        # Score each sample on its own: a sample that raises or runs past its deadline gets
        # the floor, and so does every sample left when the Lambda function's time runs out.
        results = []
        for i, sample in enumerate(batch):
            remaining = getattr(context, "get_remaining_time_in_millis", None)
            if callable(remaining) and remaining() < 1000 * SAMPLE_DEADLINE_SECONDS:
                results.append(floor_result(sample, i, "Lambda time limit reached"))
                continue
            results.append(score_sample(sample, i))

        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(results),
        }
    except Exception as e:
        return {"statusCode": 400, "body": json.dumps({"error": str(e)})}
