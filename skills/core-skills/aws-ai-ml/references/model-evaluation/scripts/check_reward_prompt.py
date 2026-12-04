"""Check a RewardPrompt judge prompt on a few cases before registering it.

Fills the prompt in one pass with the evaluation job's placeholders, sends it to the
judge on Bedrock, and reads the reply by the job's RewardPrompt rule: the JSON
objects of the fenced blocks, or of the whole reply when nothing is fenced, the last
one holding the metric winning. It reports, per case, the value the job would record
for the metric or the reason it would leave the sample unscored.

Usage:
    python3 check_reward_prompt.py --prompt-file <path> --cases <cases.jsonl> \
        --metric <metric_name> [--metric-type number|categorical] \
        --judge-model <model-id> --region <region> [--temperature <value>] [--max-tokens <n>]

Each line of the cases file is a JSON object with `case_id`, `prompt`, `prediction`
and, optionally, `ground_truth`. Each output line is a JSON object with `case_id` and
either `value` (and `reasoning` when the judge gave one) or `error`.

Every case is one billed Bedrock call.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

import boto3
import botocore.config

PLACEHOLDER = re.compile(r"\{\{([^{}]*)\}\}")
ALLOWED = {"prompt", "response", "ground_truth"}
MAX_PROMPT_BYTES = 32 * 1024
JUDGE_TIMEOUT_SECONDS = 300
FENCED = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

EMPTY_RESPONSE = "EMPTY_RESPONSE"
JUDGE_CALL_FAILED = "JUDGE_CALL_FAILED"
JUDGE_OUTPUT_TRUNCATED = "JUDGE_OUTPUT_TRUNCATED"
JUDGE_OUTPUT_UNPARSABLE = "JUDGE_OUTPUT_UNPARSABLE"


def template_problems(template: str, raw_size: int) -> list:
    """What is wrong with the prompt, as messages. The evaluation job rejects only the size (and an
    empty or non-UTF-8 prompt, which reading the file catches). The placeholder rules are this
    check's: without {{response}} the judge never sees the response, and the job leaves any other
    placeholder as literal text."""
    problems = []
    if not template.strip():
        problems.append("the prompt is empty")
    if raw_size > MAX_PROMPT_BYTES:
        problems.append("the prompt is %d bytes; the limit is %d" % (raw_size, MAX_PROMPT_BYTES))
    found = set(PLACEHOLDER.findall(template))
    if "prediction" in found:
        problems.append("the prompt uses {{prediction}}; rename it to {{response}}")
    elif "response" not in found:
        problems.append("the prompt has no {{response}} placeholder")
    for name in sorted(found - ALLOWED - {"prediction"}):
        problems.append(
            "{{%s}} is not a placeholder; use {{prompt}}, {{response}} or {{ground_truth}}" % name
        )
    return problems


def fill(template: str, prompt: str, prediction: str, ground_truth: str) -> str:
    """The template with its placeholders filled in one pass, so a value that holds a
    placeholder stays literal text."""
    values = {"prompt": prompt, "response": prediction, "ground_truth": ground_truth}
    return PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def _objects(text: str) -> list:
    """Every JSON object in the reply, in order, nested ones included: in the fenced
    blocks, or in the whole reply when nothing is fenced."""
    decoder = json.JSONDecoder()
    found = []
    for source in FENCED.findall(text) or [text]:
        index = source.find("{")
        while index != -1:
            try:
                obj, end = decoder.raw_decode(source, index)
            except ValueError:
                index = source.find("{", index + 1)
                continue
            if isinstance(obj, dict):
                found.append(obj)
            # Try every "{", nested ones included, as the job does.
            index = source.find("{", index + 1)
    return found


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _label(value):
    """A class: a non-empty string, a boolean as "true"/"false", a whole number as its
    integer."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            return None
        return str(int(number)) if number.is_integer() else str(number)
    if isinstance(value, str):
        return value.strip() or None
    return None


def parse_reply(text: str, metric: str, metric_type: str = "number"):
    """The metric's value and the reasoning, from the last JSON object that holds a
    value of the metric's type, or None."""
    read = _label if metric_type == "categorical" else _number
    for obj in reversed(_objects(text or "")):
        value = read(obj.get(metric))
        if value is not None:
            reasoning = obj.get("reasoning")
            return value, reasoning.strip() if isinstance(reasoning, str) else None
    return None


def judge_case(
    client,
    model_id: str,
    template: str,
    metric: str,
    case: dict,
    metric_type: str = "number",
    temperature=None,
    max_tokens=None,
) -> dict:
    result = {"case_id": case.get("case_id")}
    prediction = str(case.get("prediction") or "")
    if not prediction:
        result["error"] = EMPTY_RESPONSE
        return result
    message = fill(
        template, str(case.get("prompt") or ""), prediction, str(case.get("ground_truth") or "")
    )
    request: dict[str, Any] = {
        "modelId": model_id,
        "messages": [{"role": "user", "content": [{"text": message}]}],
    }
    # inferenceConfig is sent only with the settings given: not every judge model accepts them.
    inference_config = {}
    if temperature is not None:
        inference_config["temperature"] = temperature
    if max_tokens is not None:
        inference_config["maxTokens"] = max_tokens
    if inference_config:
        request["inferenceConfig"] = inference_config
    try:
        response = client.converse(**request)
    except Exception as error:  # noqa: BLE001 - any failed call leaves the sample unscored
        # The service's message says which setting or permission the judge refused.
        result["error"] = JUDGE_CALL_FAILED
        result["detail"] = ("%s: %s" % (type(error).__name__, error))[:300]
        return result
    blocks = response.get("output", {}).get("message", {}).get("content", [])
    text = "".join(block.get("text", "") for block in blocks if isinstance(block, dict))
    if response.get("stopReason") == "max_tokens":
        result["error"] = JUDGE_OUTPUT_TRUNCATED
        return result
    parsed = parse_reply(text, metric, metric_type)
    if parsed is None:
        result["error"] = JUDGE_OUTPUT_UNPARSABLE
        result["reply"] = text[:500]
        return result
    result["value"], reasoning = parsed
    if reasoning:
        result["reasoning"] = reasoning[:500]
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--prompt-file", required=True)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--metric", required=True)
    parser.add_argument("--metric-type", choices=("number", "categorical"), default="number")
    parser.add_argument("--judge-model", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--temperature", type=float, default=None)
    parser.add_argument("--max-tokens", type=int, default=None)
    args = parser.parse_args(argv)

    raw = Path(args.prompt_file).read_bytes()
    try:
        template = raw.decode("utf-8")
    except UnicodeDecodeError:
        print("the prompt file is not UTF-8", file=sys.stderr)
        return 2
    problems = template_problems(template, len(raw))
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        return 2

    cases = [json.loads(line) for line in Path(args.cases).read_text().splitlines() if line.strip()]
    # The job allows a judge call 300 s; botocore's default read timeout is 60 s.
    client = boto3.client(
        "bedrock-runtime",
        region_name=args.region,
        config=botocore.config.Config(read_timeout=JUDGE_TIMEOUT_SECONDS),
    )
    for case in cases:
        print(
            json.dumps(
                judge_case(
                    client,
                    args.judge_model,
                    template,
                    args.metric,
                    case,
                    args.metric_type,
                    args.temperature,
                    args.max_tokens,
                )
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
