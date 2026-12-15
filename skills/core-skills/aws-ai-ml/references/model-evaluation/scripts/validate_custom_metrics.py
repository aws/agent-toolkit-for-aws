"""Validate custom metrics JSON against the Bedrock LLM-as-Judge format.

Usage:
    "$VENV"/bin/python validate_custom_metrics.py '<json_string>'
    "$VENV"/bin/python validate_custom_metrics.py path/to/custom_metrics.json

The rules live in the SageMaker Python SDK: ``LLMAsJudgeEvaluator.validate_custom_metrics``
returns one message per violation, and the evaluator applies the same check when it
starts a job. Run the script with the ``sdk-getting-started`` environment, because the
SageMaker Python SDK may not be installed in system Python. The SDK import builds a SageMaker client in
the region of the shell (``AWS_REGION`` or ``AWS_DEFAULT_REGION``), the region
``sdk-getting-started`` resolved. With neither variable set, the script stops with one line
instead of validating against a region of its own.
"""

import json
import os
import sys

REGION_VARIABLES = ("AWS_REGION", "AWS_DEFAULT_REGION")
NO_REGION_MESSAGE = (
    "Error: no AWS region is configured. Export AWS_REGION (the region sdk-getting-started "
    "resolved) and run the script again."
)

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")


def configured_region():
    """The region of the shell: the first of ``REGION_VARIABLES`` that is set, else None."""
    for variable in REGION_VARIABLES:
        if os.environ.get(variable):
            return os.environ[variable]
    return None


REGION = configured_region()
if not REGION:
    print(NO_REGION_MESSAGE, file=sys.stderr)
    sys.exit(1)
# The SDK import builds a SageMaker client from AWS_DEFAULT_REGION alone.
os.environ["AWS_DEFAULT_REGION"] = REGION

from sagemaker.core import Attribution, set_attribution  # noqa: E402
from sagemaker.train.evaluate import LLMAsJudgeEvaluator  # noqa: E402

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)


def validate(raw: str) -> tuple[bool, list[str]]:
    """Validate a JSON string of custom metrics. Returns (ok, errors)."""
    errors = LLMAsJudgeEvaluator.validate_custom_metrics(raw)
    return len(errors) == 0, errors


def main():
    if len(sys.argv) < 2:
        print("Usage: python validate_custom_metrics.py '<json>' | file.json")
        sys.exit(1)

    arg = sys.argv[1]
    try:
        with open(arg, encoding="utf-8") as f:
            raw = f.read()
    except (FileNotFoundError, IsADirectoryError):
        raw = arg

    ok, errors = validate(raw)
    if ok:
        count = len(json.loads(raw))
        print(f"✅ Valid — {count} custom metric{'s' if count != 1 else ''} defined.")
    else:
        print("❌ Validation failed:")
        for err in errors:
            print(f"  - {err}")
        sys.exit(1)


if __name__ == "__main__":
    main()
