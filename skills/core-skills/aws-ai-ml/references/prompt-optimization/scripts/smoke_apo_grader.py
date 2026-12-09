#!/usr/bin/env python3
"""Verify that a deployed APO grader runs in both response modes."""

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


class SmokeCheckError(ValueError):
    """Raised when a grader response violates the smoke-check contract."""


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SmokeCheckError(f"{label} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise SmokeCheckError(f"{label} must be finite")
    return number


def load_cases(path: Path) -> Dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise SmokeCheckError("cases document must be an object")

    cases = document.get("cases")
    if not isinstance(cases, list) or not cases:
        raise SmokeCheckError("cases must contain at least one entry")

    normalized: List[Dict[str, Any]] = []
    gold_presence = []
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise SmokeCheckError(f"cases[{index}] must be an object")
        pred = case.get("pred")
        if not isinstance(pred, str):
            raise SmokeCheckError(f"cases[{index}].pred must be a string")
        has_gold = "gold" in case
        gold = case.get("gold")
        if has_gold and not isinstance(gold, str):
            raise SmokeCheckError(f"cases[{index}].gold must be a string")
        gold_presence.append(has_gold)
        normalized.append({"pred": pred, "gold": gold})

    if any(gold_presence) and not all(gold_presence):
        raise SmokeCheckError("either every case or no case must provide gold")

    return {"cases": normalized, "has_golds": all(gold_presence)}


def _invoke(client: Any, function_name: str, event: Dict[str, Any]) -> Any:
    response = client.invoke(
        FunctionName=function_name,
        InvocationType="RequestResponse",
        Payload=json.dumps(event).encode("utf-8"),
    )
    if response.get("StatusCode") != 200:
        raise SmokeCheckError("Lambda invocation did not return HTTP 200")
    if response.get("FunctionError"):
        raise SmokeCheckError("Lambda invocation returned FunctionError")
    payload = response.get("Payload")
    if payload is None or not hasattr(payload, "read"):
        raise SmokeCheckError("Lambda invocation returned no readable payload")
    try:
        return json.loads(payload.read())
    except (TypeError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SmokeCheckError("Lambda payload is not valid JSON") from error


def _check_batch(result: Any, case_count: int) -> Dict[str, Any]:
    if not isinstance(result, dict):
        raise SmokeCheckError("batch response must be an object")
    if "error" in result:
        raise SmokeCheckError("batch response contains an error field")
    scores = result.get("scores")
    if not isinstance(scores, list) or len(scores) != case_count:
        raise SmokeCheckError("batch scores count does not match cases")
    actual_scores = [_number(score, f"batch scores[{index}]") for index, score in enumerate(scores)]
    return {
        "score": _number(result.get("score"), "batch score"),
        "scores": actual_scores,
    }


def _check_per_sample(result: Any, case_count: int) -> List[float]:
    if not isinstance(result, list) or len(result) != case_count:
        raise SmokeCheckError("per_sample response count does not match cases")
    actual_scores = []
    for index, item in enumerate(result):
        if not isinstance(item, dict):
            raise SmokeCheckError(f"per_sample result {index} must be an object")
        if "error" in item:
            raise SmokeCheckError(f"per_sample result {index} contains an error field")
        actual_scores.append(_number(item.get("score"), f"per_sample score[{index}]"))
    return actual_scores


def run_smoke(client: Any, function_name: str, config: Dict[str, Any]) -> Dict[str, Any]:
    cases = config["cases"]
    event = {"preds": [case["pred"] for case in cases]}
    if config["has_golds"]:
        event["golds"] = [case["gold"] for case in cases]

    batch = _invoke(client, function_name, event)
    per_sample = _invoke(client, function_name, {"mode": "per_sample", **event})
    batch_result = _check_batch(batch, len(cases))
    per_sample_scores = _check_per_sample(per_sample, len(cases))
    for index, (batch_score, sample_score) in enumerate(
        zip(batch_result["scores"], per_sample_scores)
    ):
        if not math.isclose(batch_score, sample_score, rel_tol=1e-9, abs_tol=1e-12):
            raise SmokeCheckError(f"batch and per_sample differ for case {index}")

    return {
        "function": function_name,
        "cases": len(cases),
        "batch_score": batch_result["score"],
        "status": "passed",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--function", required=True, help="Lambda function name or ARN")
    parser.add_argument("--cases", required=True, type=Path, help="Smoke cases JSON")
    parser.add_argument("--region", required=True, help="AWS region")
    args = parser.parse_args()

    try:
        config = load_cases(args.cases)
        client = boto3.client(
            "lambda",
            region_name=args.region,
            config=Config(read_timeout=905, retries={"max_attempts": 0}),
        )
        result = run_smoke(client, args.function, config)
    except (OSError, json.JSONDecodeError, SmokeCheckError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    except (BotoCoreError, ClientError) as error:
        code = getattr(error, "response", {}).get("Error", {}).get("Code", "AWS error")
        print(f"ERROR: Lambda invocation failed: {code}", file=sys.stderr)
        return 1

    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
