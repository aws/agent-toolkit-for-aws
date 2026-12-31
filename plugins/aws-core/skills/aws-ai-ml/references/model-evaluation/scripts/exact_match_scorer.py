"""
Exact Match Custom Scorer for SageMaker Model Evaluation.

Computes a binary exact-match reward by normalizing and comparing the model's
response against the reference answer. Returns 1.0 when the normalized texts
are identical, 0.0 otherwise.

Normalization applies lowercase, punctuation removal, and whitespace collapse
(equivalent to HuggingFace evaluate's exact_match with ignore_case=True and
ignore_punctuation=True). Article removal is intentionally omitted — for
QA-specific exact match with article removal, use squad_f1_scorer.py instead.

Reference implementation:
    https://github.com/huggingface/evaluate/blob/main/metrics/exact_match/exact_match.py

This scorer is intended for use as a Lambda-backed custom metric in the
SageMaker evaluation framework.
"""

import json
import logging
import re
import string
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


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
# SECTION 1: Helper — text normalization
# =========================================================================================

# An answer the model wrapped whole in a Markdown code block (```, ```json, ```text) is
# read from inside the block.
# A language tag counts only when a newline follows it, so ```Lyon``` is the answer "Lyon".
_CODE_FENCE = re.compile(r"^\s*```(?:[A-Za-z0-9_+-]*[ \t]*\n)?(.*?)\n?\s*```\s*$", re.DOTALL)


def strip_code_fence(text: str) -> str:
    """The text inside a code block that wraps the whole answer, or the text unchanged."""
    match = _CODE_FENCE.match(text)
    return match.group(1) if match else text


def normalize_text(text) -> str:
    """
    Normalize text for comparison by coercing to string, stripping whitespace,
    lowercasing, removing punctuation, and collapsing multiple spaces.

    Args:
        text: Raw text to normalize (coerced to str if non-string)

    Returns:
        Cleaned, lowercased text suitable for exact comparison
    """
    if text is None:
        return ""

    # Coerce to string to handle non-str inputs (numbers, lists, etc.)
    text = strip_code_fence(str(text))
    text = text.strip()
    text = text.lower()
    # Remove all punctuation characters
    text = text.translate(str.maketrans("", "", string.punctuation))
    # Collapse multiple whitespace characters into a single space
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# =========================================================================================
# SECTION 2: Format detection — extract model response and reference from any format
# =========================================================================================


def extract_response_and_reference(sample: Dict[str, Any]) -> tuple:
    """
    Detect the dataset format of the sample and extract model response + reference answer.

    Supports five formats (checked in priority order):
      1. verl format — reward_model key present
      2. OpenAI Chat format — messages key (list) present
      3. HuggingFace Prompt-Completion / Preference format — completion key present
      4. SageMaker AI Evaluation format — model_response key present (default)
      5. Fallback — best-effort extraction from any available fields

    Format-to-field mapping:
      +--------------------------------------+---------------------------+--------------------------------------------+
      | Format                               | Model Response Field      | Ground Truth Field                         |
      +--------------------------------------+---------------------------+--------------------------------------------+
      | verl                                 | response                  | extra_info.reference_answer.text            |
      |                                      |                           |   (fallback: reward_model.ground_truth)    |
      | OpenAI Chat                          | messages[-1] (assistant)  | reference_answer.text                      |
      | HuggingFace Prompt-Completion/Pref   | completion                | reference_answer.text                      |
      | SageMaker AI Evaluation              | model_response            | reference_answer.text (or response)        |
      | Fallback                             | model_response/completion | reference_answer.text (or response)        |
      +--------------------------------------+---------------------------+--------------------------------------------+

    Args:
        sample: A single evaluation sample dictionary

    Returns:
        Tuple of (model_response: str, reference_answer: str)
    """
    # --- Format A: verl format (has 'reward_model' key) ---
    # verl stores the model output in 'response' and ground truth in nested extra_info
    if "reward_model" in sample:
        model_response = sample.get("response", "")
        # Primary: extra_info.reference_answer.text; fallback: reward_model.ground_truth
        reference_answer = sample.get("extra_info", {}).get("reference_answer", {}).get(
            "text", ""
        ) or sample.get("reward_model", {}).get("ground_truth", "")
        return answer_text(model_response), str(reference_answer)

    # --- Format B: OpenAI Chat format (has 'messages' list) ---
    # The model response is the last assistant message in the conversation
    if "messages" in sample and isinstance(sample["messages"], list):
        messages = sample["messages"]
        # Find last assistant message content
        model_response = ""
        for msg in reversed(messages):
            if isinstance(msg, dict) and msg.get("role") == "assistant":
                model_response = msg.get("content", "")
                break
        # Reference stored in top-level reference_answer dict
        ref = sample.get("reference_answer", {})
        reference_answer = ref.get("text", "") if isinstance(ref, dict) else str(ref)
        return answer_text(model_response), str(reference_answer)

    # --- Format C: HuggingFace Prompt-Completion / Preference format (has 'completion' key) ---
    # The model output is in 'completion'; reference in reference_answer
    if "completion" in sample:
        model_response = sample["completion"]
        ref = sample.get("reference_answer", "")
        if isinstance(ref, dict):
            reference_answer = ref.get("text", "") or sample.get("response", "")
        else:
            reference_answer = ref or sample.get("response", "")
        return answer_text(model_response), str(reference_answer)

    # --- Format D: SageMaker AI Evaluation format (has 'model_response' key) ---
    # Standard format used by SageMaker evaluation framework
    if "model_response" in sample:
        model_response = sample["model_response"]
        ref = sample.get("reference_answer", "")
        if isinstance(ref, dict):
            reference_answer = ref.get("text", "") or sample.get("response", "")
        else:
            reference_answer = ref or sample.get("response", "")
        return answer_text(model_response), str(reference_answer)

    # --- Format E: Fallback — best-effort extraction from any available fields ---
    model_response = str(
        sample.get("model_response", "")
        or sample.get("completion", "")
        or sample.get("response", "")
        or ""
    )
    ref = sample.get("reference_answer", "")
    if isinstance(ref, dict):
        reference_answer = ref.get("text", "") or sample.get("response", "")
    else:
        reference_answer = ref or sample.get("response", "")
    return answer_text(model_response), str(reference_answer)


# =========================================================================================
# SECTION 3: Reward function
# =========================================================================================


def reward_function(sample: Dict[str, Any], index: int) -> Dict[str, Any]:
    """
    Compute exact-match reward for a single evaluation sample.

    Args:
        sample: Dictionary containing model_response, reference_answer, and id
        index: Sample index in the batch (used for fallback ID generation)

    Returns:
        Dictionary with id, aggregate_reward_score, and metrics_list
    """
    # Extract model response and reference using format-aware helper
    model_response, reference_answer = extract_response_and_reference(sample)

    # Normalize both texts for fair comparison
    normalized_response = normalize_text(model_response)
    normalized_reference = normalize_text(reference_answer)

    # Binary exact match: 1.0 if identical after normalization, 0.0 otherwise.
    # A sample with no reference cannot match anything, so it scores 0.0 even when
    # the response is empty too.
    exact_match: float = (
        1.0 if normalized_reference and normalized_response == normalized_reference else 0.0
    )

    return {
        "id": str(sample.get("id", f"sample-{index:03d}")),
        "aggregate_reward_score": float(exact_match),
        "metrics_list": [
            {
                "name": "exact_match",
                "value": float(exact_match),
                "type": "Reward",
            }
        ],
    }


# =========================================================================================
# SECTION 4: Lambda handler
# =========================================================================================


def lambda_handler(event, context):
    """
    AWS Lambda handler for the exact-match scorer.

    The SageMaker evaluation framework invokes this Lambda once per sample,
    passing the event as a single-element list: [{sample_dict}].

    Args:
        event: Lambda event payload — a list containing one sample dictionary
        context: Lambda context (unused)

    Returns:
        Response dict with statusCode, headers, and JSON body
    """
    try:
        # The evaluation framework sends a list with one sample: [{...}]
        samples = event if isinstance(event, list) else [event]

        if not samples:
            logger.error("Empty input — no samples to evaluate")
            return {
                "statusCode": 400,
                "body": json.dumps({"error": "Empty input — no samples to evaluate"}),
            }

        results: List[Dict[str, Any]] = []
        for idx, sample in enumerate(samples):
            try:
                results.append(reward_function(sample, idx))
            except Exception as sample_err:
                # Isolate per-sample failures so one bad record doesn't abort the batch. The row is
                # reported as an error entry, not scored: a default 0.0 would read as a real score.
                logger.warning("Sample %d failed: %s", idx, sample_err, exc_info=True)
                results.append(
                    {
                        "id": (
                            str(sample.get("id", f"sample-{idx:03d}"))
                            if isinstance(sample, dict)
                            else f"sample-{idx:03d}"
                        ),
                        "errorCode": "ROW_NOT_SCORED",
                        "errorMessage": type(sample_err).__name__,
                    }
                )

        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(results),
        }
    except Exception as e:
        logger.error("Lambda handler failed: %s", e, exc_info=True)
        return {
            "statusCode": 400,
            "body": json.dumps({"error": str(e)}),
        }
