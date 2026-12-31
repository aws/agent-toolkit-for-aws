"""APO grader: score each prediction against its reference; higher is better.

# NOTEBOOK_EXEMPT: this is a standalone Lambda deploy artifact, not a notebook,
# so it deliberately carries no Cell markers.
"""
import logging
import math
from typing import Any, Dict, List

logger = logging.getLogger()
logger.setLevel(logging.INFO)


# --- ADD COMPONENT HELPERS HERE only for a deterministic composite ---
# Each helper must return one normalized, higher-is-better value in [0.0, 1.0].
# --- END COMPONENT HELPERS ---


def weighted_score(values: List[float], weights: List[float]) -> float:
    """Combine normalized deterministic component values with approved weights."""
    if not values or len(values) != len(weights):
        raise ValueError("component values and weights must have the same non-zero length")
    if any(not math.isfinite(value) or value < 0.0 or value > 1.0 for value in values):
        raise ValueError("component values must be finite and normalized to [0.0, 1.0]")
    if any(not math.isfinite(weight) or weight < 0.0 for weight in weights):
        raise ValueError("component weights must be finite and non-negative")
    if abs(sum(weights) - 1.0) > 1e-9:
        raise ValueError("component weights must sum to 1.0")
    return float(sum(value * weight for value, weight in zip(values, weights)))


def score_one(pred: str, gold: str) -> float:
    # --- REPLACE THIS with one metric or the approved deterministic composite ---
    # For a composite, call named component helpers, then weighted_score.
    # Every returned objective value must be higher-is-better.
    return 1.0 if pred.strip().lower() == gold.strip().lower() else 0.0
    # --- END REPLACE ---


def _score_result(pred: str, gold: str) -> Dict[str, Any]:
    try:
        return {"score": float(score_one(pred, gold))}
    except Exception:
        logger.exception("score_one failed for a sample; recording 0.0")
        return {"score": 0.0, "error": "sample scoring failed"}


def aggregate_scores(
    scores: List[float], preds: List[str], golds: List[str]
) -> float:
    # --- REPLACE THIS when the approved objective is not the sample mean ---
    # A composite must normalize each component aggregate before weighting.
    return (sum(scores) / len(scores)) if scores else 0.0
    # --- END OPTIONAL REPLACE ---


def compute_score(
    preds: List[str], golds: List[str], **_kwargs: Any
) -> Dict[str, Any]:
    """Return higher scores for outputs that better meet the approved objective."""
    results = [_score_result(pred, gold) for pred, gold in zip(preds, golds)]
    scores = [result["score"] for result in results]
    response = {
        "score": float(aggregate_scores(scores, preds, golds)),
        "scores": scores,
    }
    failures = sum(1 for result in results if "error" in result)
    if failures:
        response["error"] = f"{failures} sample score(s) failed"
    return response


def lambda_handler(event: Dict[str, Any], _context: Any) -> Any:
    preds: List[str] = []
    mode = "batch"
    try:
        if not isinstance(event, dict):
            raise TypeError("event must be an object")

        mode = event.get("mode", "batch")
        raw_preds = event.get("preds") or []
        raw_golds = event.get("golds") or []
        if not isinstance(raw_preds, list):
            raise TypeError("preds and golds must be arrays")
        preds = list(raw_preds)
        if not isinstance(raw_golds, list):
            raise TypeError("preds and golds must be arrays")
        golds = list(raw_golds)
        if not golds:
            golds = [""] * len(preds)
        if len(preds) != len(golds):
            raise ValueError("preds and golds have different lengths")

        if mode == "per_sample":
            return [
                _score_result(pred, gold)
                for pred, gold in zip(preds, golds)
            ]

        kwargs = event.get("kwargs") or {}
        if not isinstance(kwargs, dict):
            raise TypeError("kwargs must be an object")
        return compute_score(preds, golds, **kwargs)
    except Exception:
        logger.exception("invalid grader input or scoring failure; returning zero scores")
        if mode == "per_sample":
            return [
                {"score": 0.0, "error": "scoring failed"}
                for _ in preds
            ]
        return {
            "score": 0.0,
            "scores": [0.0] * len(preds),
            "error": "scoring failed",
        }
