"""
SQuAD F1 Custom Scorer for SageMaker Model Evaluation.

Computes the token-level F1 score (and exact match as a secondary metric) by
normalizing the model's response and reference answer, tokenizing both, and
measuring bag-of-words overlap. This is the standard SQuAD F1 metric from
Rajpurkar et al. 2016.

Reference implementation:
    https://github.com/rajpurkar/SQuAD-explorer/blob/master/evaluate-v2.0.py

This scorer is intended for use as a Lambda-backed custom metric in the
SageMaker evaluation framework.
"""

import json
import logging
import re
import string
from collections import Counter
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
# SECTION 1: Helper — text normalization and tokenization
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
    Normalize text following the official SQuAD evaluation script
    (rajpurkar/SQuAD-explorer evaluate-v2.0.py):
      1. Coerce to string, reading an answer wrapped in a code block from inside it
      2. Lowercase
      3. Remove punctuation
      4. Remove articles (a, an, the)
      5. Collapse whitespace

    Args:
        text: Raw text to normalize (coerced to str if non-string)

    Returns:
        Cleaned, lowercased text suitable for token comparison
    """
    if text is None:
        return ""

    # Coerce to string to handle non-str inputs (numbers, lists, etc.)
    text = strip_code_fence(str(text))
    # Step 1: Lowercase
    text = text.lower()
    # Step 2: Remove all punctuation characters
    text = "".join(ch for ch in text if ch not in string.punctuation)
    # Step 3: Remove articles (a, an, the) — replace with space, then collapse
    text = re.sub(r"\b(a|an|the)\b", " ", text, flags=re.UNICODE)
    # Step 4: Collapse multiple whitespace into single space and strip
    text = " ".join(text.split())
    return text


def get_tokens(text: str) -> List[str]:
    """
    Tokenize normalized text by splitting on whitespace.

    Args:
        text: Normalized text to tokenize

    Returns:
        List of whitespace-delimited tokens
    """
    normalized = normalize_text(text)
    if not normalized:
        return []
    return normalized.split()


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
# SECTION 3: Metric computation
# =========================================================================================


def compute_f1(prediction: str, reference: str) -> float:
    """
    Compute token-level F1 score between prediction and reference.

    Uses bag-of-words overlap (intersection of token multisets) to calculate
    precision, recall, and their harmonic mean (F1).

    Args:
        prediction: Model-generated answer text
        reference: Ground-truth reference answer text

    Returns:
        F1 score between 0.0 and 1.0
    """
    prediction_tokens = get_tokens(prediction)
    reference_tokens = get_tokens(reference)

    # Official SQuAD edge case: if either is empty, F1 is 1 if both are empty, 0 otherwise
    if len(prediction_tokens) == 0 or len(reference_tokens) == 0:
        return float(int(prediction_tokens == reference_tokens))

    # Count common tokens using multiset intersection
    prediction_counter = Counter(prediction_tokens)
    reference_counter = Counter(reference_tokens)
    common = prediction_counter & reference_counter
    num_common = sum(common.values())

    # No tokens in common
    if num_common == 0:
        return 0.0

    # Precision: fraction of prediction tokens that appear in reference
    precision = 1.0 * num_common / len(prediction_tokens)
    # Recall: fraction of reference tokens that appear in prediction
    recall = 1.0 * num_common / len(reference_tokens)

    # F1: harmonic mean of precision and recall
    f1 = (2 * precision * recall) / (precision + recall)

    return f1


def compute_exact_match(prediction: str, reference: str) -> float:
    """
    Compute binary exact match between prediction and reference.

    Args:
        prediction: Model-generated answer text
        reference: Ground-truth reference answer text

    Returns:
        1.0 if normalized texts are identical, 0.0 otherwise
    """
    return 1.0 if normalize_text(prediction) == normalize_text(reference) else 0.0


# =========================================================================================
# SECTION 4: Reward function
# =========================================================================================


def reward_function(sample: Dict[str, Any], index: int) -> Dict[str, Any]:
    """
    Compute SQuAD F1 reward and exact match metric for a single evaluation sample.

    Args:
        sample: Dictionary containing model_response, reference_answer, and id
        index: Sample index in the batch (used for fallback ID generation)

    Returns:
        Dictionary with id, aggregate_reward_score, and metrics_list
    """
    # Extract model response and reference using format-aware helper
    model_response, reference_answer = extract_response_and_reference(sample)

    # Compute token-level F1 score (primary metric)
    f1_score: float = compute_f1(model_response, reference_answer)

    # Compute exact match (secondary metric)
    em_score: float = compute_exact_match(model_response, reference_answer)

    return {
        "id": str(sample.get("id", f"sample-{index:03d}")),
        "aggregate_reward_score": float(f1_score),
        "metrics_list": [
            {
                "name": "squad_f1",
                "value": float(f1_score),
                "type": "Reward",
            },
            {
                "name": "exact_match",
                "value": float(em_score),
                "type": "Metric",
            },
        ],
    }


# =========================================================================================
# SECTION 5: Lambda handler
# =========================================================================================


def lambda_handler(event, context):
    """
    AWS Lambda handler for the SQuAD F1 scorer.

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
