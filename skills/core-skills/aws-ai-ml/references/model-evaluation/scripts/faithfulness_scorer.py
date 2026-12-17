"""
Faithfulness Custom Scorer for SageMaker Model Evaluation (LLM-as-a-Judge).

Evaluates the factual faithfulness of a model-generated response against a
source document using Amazon Bedrock as the judge. Faithfulness measures whether
every factual claim in the model response is supported by the source context.

The scorer extracts factual claims from the model response, verifies each claim
against the source context, and computes a faithfulness score based on the ratio
of supported claims to total claims, with penalties for fabricated claims.

A response with no answer (empty, or only a reasoning trace) is a wrong answer: it
scores 0 without the evaluation_error flag, which marks only a failed evaluation.

This scorer is intended for use as a Lambda-backed custom metric in the
SageMaker evaluation framework.
"""

import json
import logging
import os
import random
import re
import time
from typing import Any, Dict, List, Optional

import boto3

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
# SECTION 1: Configuration
# =========================================================================================

# TODO: Set to the judge the user chose from ../references/supported-judge-models.md, as listed there
# (for example "us.anthropic.claude-haiku-4-5-20251001-v1:0")
JUDGE_MODEL_ID = "[JUDGE_MODEL_ID]"

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")

# Module-level Bedrock client for Lambda warm-start reuse
bedrock_runtime = boto3.client("bedrock-runtime", region_name=AWS_REGION)


# =========================================================================================
# SECTION 2: Faithfulness evaluation prompt
# =========================================================================================

FAITHFULNESS_PROMPT = """\
You are an expert evaluator assessing the factual faithfulness of a model-generated \
response against a source document.

You will be given:
- A Question (the task prompt, which may include source context such as a conversation \
or document)
- A Reference Response (the gold-standard answer)
- A Model Response (the answer to evaluate)

## Question
{prompt}

## Reference Response
{reference}

## Model Response
{prediction}

## Evaluation Instructions

Your task is to assess whether the Model Response is **factually faithful** to the \
source context provided in the Question. Faithfulness means every factual claim in the \
Model Response is supported by the source context.

**Important**: Evaluate factual correctness SEPARATELY from style or length. A response \
that is factually correct but more verbose or differently formatted than the reference \
should NOT be penalized. Conversely, a response that matches the reference style but \
introduces unsupported facts should be penalized.

### Step 1: Identify the source context
The Question contains the source material (e.g., a doctor-patient conversation, a \
financial document, or other context). This is the ground truth for faithfulness checking.

### Step 2: Extract factual claims from the Model Response
List each distinct factual claim. For very short responses (1-10 words), treat the \
entire response as a single claim.

### Step 3: Verify each claim against the source context
For each claim, determine if it is:
- **Supported (1)**: The claim can be directly inferred from the source context
- **Unsupported (0)**: The claim cannot be inferred from the source context
- **Fabricated (-1)**: The claim directly contradicts the source context or introduces \
specific details (names, numbers, diagnoses) not present in the source

### Step 4: Compute the faithfulness score
- Base score = (number of supported claims) / (total claims)
- Apply a -0.15 penalty per fabricated claim (claims that contradict or invent specific \
details)
- Clamp the final score to [0.0, 1.0]

### Scoring guidelines
- A factually correct response that is longer or more detailed than the reference: \
score based on claim accuracy, do NOT penalize length or style
- A response that is shorter than the reference but factually correct for what it \
covers: score based on claim accuracy
- A response that matches the reference style perfectly but adds unsupported details: \
penalize the unsupported claims
- A very short reference (e.g., 'unremarkable', 'normal') with a model response that \
elaborates correctly from the source: score the elaboration based on source support, \
not reference brevity

Return ONLY this JSON (no other text):
{{"score": <float 0.0-1.0>, "supported": <int>, "unsupported": <int>, \
"fabricated": <int>, "total": <int>, "reasoning": "<brief justification>"}}"""


# =========================================================================================
# SECTION 3: Bedrock judge caller
# =========================================================================================


def call_bedrock_judge(prompt: str) -> Optional[str]:
    """
    Call Amazon Bedrock's converse API to get a judge evaluation.

    Uses exponential backoff retry (max 3 attempts) to handle throttling.
    The Bedrock client and model ID are initialized at module level for
    Lambda warm-start reuse.

    Args:
        prompt: The fully formatted evaluation prompt to send to the judge

    Returns:
        The raw text response from Bedrock, or None if all retries fail
    """
    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = bedrock_runtime.converse(
                modelId=JUDGE_MODEL_ID,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"temperature": 0.0, "maxTokens": 1024},
            )
            output = response["output"]["message"]["content"][0]["text"]
            return output
        except Exception as e:
            error_code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
            if error_code == "ThrottlingException" and attempt < max_retries - 1:
                # Jitter keeps concurrent Lambdas that were throttled together from retrying in lockstep
                sleep_time = (2**attempt) + random.uniform(0, 1)
                logger.warning(
                    "Bedrock throttled (attempt %d/%d), retrying in %.1fs: %s",
                    attempt + 1,
                    max_retries,
                    sleep_time,
                    e,
                )
                time.sleep(sleep_time)
            else:
                logger.error(
                    "Bedrock call failed (attempt %d/%d): %s",
                    attempt + 1,
                    max_retries,
                    e,
                )
                return None
    return None


# =========================================================================================
# SECTION 4: Response parser
# =========================================================================================


def parse_judge_response(response: str) -> Optional[Dict[str, Any]]:
    """
    Parse the JSON output from the LLM judge response.

    Attempts direct JSON parsing first, then falls back to regex extraction
    for cases where the judge includes extra text around the JSON.

    Args:
        response: Raw text response from the Bedrock judge

    Returns:
        Dictionary with keys: score, supported, unsupported, fabricated, total, reasoning.
        Returns None if parsing fails completely.
    """
    if response is None:
        return None

    # Try direct JSON parsing first
    try:
        parsed = json.loads(response)
        if isinstance(parsed, dict) and "score" in parsed:
            return {
                "score": float(parsed.get("score", 0.0)),
                "supported": int(parsed.get("supported", 0)),
                "unsupported": int(parsed.get("unsupported", 0)),
                "fabricated": int(parsed.get("fabricated", 0)),
                "total": int(parsed.get("total", 0)),
                "reasoning": str(parsed.get("reasoning", "")),
            }
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

    # Fallback: extract JSON object from response using regex
    try:
        start = response.find("{")
        end = response.rfind("}")
        if start != -1 and end > start:
            parsed = json.loads(response[start : end + 1])
            if isinstance(parsed, dict) and "score" in parsed:
                return {
                    "score": float(parsed.get("score", 0.0)),
                    "supported": int(parsed.get("supported", 0)),
                    "unsupported": int(parsed.get("unsupported", 0)),
                    "fabricated": int(parsed.get("fabricated", 0)),
                    "total": int(parsed.get("total", 0)),
                    "reasoning": str(parsed.get("reasoning", "")),
                }
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError):
        pass

    logger.warning("Failed to parse judge response: %s", response[:200])
    return None


# =========================================================================================
# SECTION 5: Error result helper
# =========================================================================================


def _error_result(sample_id: str, error_msg: str) -> Dict[str, Any]:
    """
    Build a zero-score result dict for error cases.

    Args:
        sample_id: Unique identifier for the sample
        error_msg: Human-readable error description

    Returns:
        Standard result dict with all scores zeroed and error message attached
    """
    return {
        "id": sample_id,
        "aggregate_reward_score": 0.0,
        "metrics_list": [
            {"name": "faithfulness", "value": 0.0, "type": "Reward"},
            {"name": "supported_claims", "value": 0, "type": "Metric"},
            {"name": "unsupported_claims", "value": 0, "type": "Metric"},
            {"name": "fabricated_claims", "value": 0, "type": "Metric"},
            {"name": "evaluation_error", "value": 1, "type": "Metric"},
        ],
        "error": error_msg,
    }


def _no_answer_result(sample_id: str) -> Dict[str, Any]:
    """
    Build the result for a response with no answer: empty, or only a reasoning trace.

    Args:
        sample_id: Unique identifier for the sample

    Returns:
        A judged result's shape with every score zero and no evaluation_error
    """
    return {
        "id": sample_id,
        "aggregate_reward_score": 0.0,
        "metrics_list": [
            {"name": "faithfulness", "value": 0.0, "type": "Reward"},
            {"name": "supported_claims", "value": 0, "type": "Metric"},
            {"name": "unsupported_claims", "value": 0, "type": "Metric"},
            {"name": "fabricated_claims", "value": 0, "type": "Metric"},
        ],
    }


# =========================================================================================
# SECTION 6: Reward function
# =========================================================================================


def reward_function(sample: Dict[str, Any], index: int) -> Dict[str, Any]:
    """
    Compute faithfulness reward for a single evaluation sample using LLM-as-a-Judge.

    Extracts the model response, reference answer, and original prompt, then sends
    them to an Amazon Bedrock judge model for faithfulness evaluation. The judge
    returns a structured assessment with claim counts and a faithfulness score.

    Args:
        sample: Dictionary containing model_response, reference_answer, and id
        index: Sample index in the batch (used for fallback ID generation)

    Returns:
        Dictionary with id, aggregate_reward_score, and metrics_list containing
        faithfulness score and claim breakdown metrics
    """
    sample_id = str(sample.get("id", "unknown"))

    # ====================================================================
    # Parse input fields
    # ====================================================================
    # The evaluation framework sends each sample with these fields:
    #   model_response: str — the model's generated text
    #   query: str — the original prompt sent to the model
    #   response: str — ground truth from the dataset
    #   reference_answer: dict {"text": str} OR str — ground truth (type varies)
    #   id: str — unique sample identifier
    # A sample without model_response is in another dataset format or lost the model's
    # output. Raise so the handler reports the sample as failed rather than scoring it 0.
    if "model_response" not in sample:
        raise ValueError(
            "sample has no 'model_response'; the dataset must be in SageMaker AI Evaluation format"
        )
    response = answer_text(sample["model_response"])
    question = sample.get("query", "")

    # reference_answer may be a dict or a plain string — handle both
    ref_answer = sample.get("reference_answer", "")
    if isinstance(ref_answer, dict):
        reference_answer = ref_answer.get("text", "") or sample.get("response", "")
    else:
        reference_answer = ref_answer or sample.get("response", "")

    # A response that is present but has no answer, empty or only a reasoning trace, is a
    # wrong answer: it scores 0, not an evaluation error, and there is nothing to send to the judge.
    if not response:
        return _no_answer_result(sample_id)

    # ====================================================================
    # Call the LLM judge
    # ====================================================================
    formatted_prompt = FAITHFULNESS_PROMPT.format(
        prompt=question,
        reference=reference_answer,
        prediction=response,
    )

    judge_response = call_bedrock_judge(formatted_prompt)

    if judge_response is None:
        logger.error("Bedrock judge returned no response for sample %s", sample_id)
        return _error_result(sample_id, "Bedrock judge call failed")

    # ====================================================================
    # Parse judge output
    # ====================================================================
    parsed = parse_judge_response(judge_response)

    if parsed is None:
        logger.error("Failed to parse judge response for sample %s", sample_id)
        return _error_result(sample_id, "Failed to parse judge response")

    # Clamp score to [0.0, 1.0]
    score = max(0.0, min(1.0, parsed["score"]))

    return {
        "id": sample_id,
        "aggregate_reward_score": float(score),
        "metrics_list": [
            {"name": "faithfulness", "value": float(score), "type": "Reward"},
            {"name": "supported_claims", "value": int(parsed["supported"]), "type": "Metric"},
            {"name": "unsupported_claims", "value": int(parsed["unsupported"]), "type": "Metric"},
            {"name": "fabricated_claims", "value": int(parsed["fabricated"]), "type": "Metric"},
            {"name": "evaluation_error", "value": 0, "type": "Metric"},
        ],
    }


# =========================================================================================
# SECTION 7: Lambda handler
# =========================================================================================


def lambda_handler(event, context):
    """
    AWS Lambda handler for the faithfulness scorer.

    The SageMaker evaluation framework sends a list of samples, usually a
    single-element list: [{sample_dict}]. Every sample in the list is scored, and
    the response holds one result per input row, in the same order.

    Args:
        event: Lambda event payload — a list of sample dictionaries, or one sample
            dictionary
        context: Lambda context (unused)

    Returns:
        Response dict with statusCode, headers, and JSON body
    """
    try:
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
                # Isolate per-sample failures so one bad record doesn't abort the batch
                logger.warning("Sample %d failed: %s", idx, sample_err, exc_info=True)
                sample_id = (
                    str(sample.get("id", f"sample-{idx:03d}"))
                    if isinstance(sample, dict)
                    else f"sample-{idx:03d}"
                )
                results.append(_error_result(sample_id, type(sample_err).__name__))

        return {
            "statusCode": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(results),
        }
    except Exception as e:
        return {
            "statusCode": 400,
            "body": json.dumps({"error": str(e)}),
        }
