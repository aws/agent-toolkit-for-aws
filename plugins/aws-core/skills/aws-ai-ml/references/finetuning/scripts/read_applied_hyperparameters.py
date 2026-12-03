#!/usr/bin/env python3
"""Read a training job's applied hyperparameters back and report drift from the request.

DescribeTrainingJob returns ``HyperParameters`` as a string-to-string map. This script
types each value (int, float, bool, JSON list or object, otherwise the string), compares
it with the values that were requested, and writes one JSON report. A requested value
the job does not carry, or carries with a different value, is drift.

Usage:
    python3 read_applied_hyperparameters.py --training-job-name JOB \
        --requested requested.json [--region REGION] [--out report.json]

``--requested`` is a JSON object mapping hyperparameter name to requested value, or an
object (such as a recipe) whose ``hyperparameters`` object holds them. A requested
``null`` is not checked and is listed under ``unchecked``. Numeric strings on either side
are compared as numbers, so ``"1e-05"``, ``1e-5`` and ``"0.00001"`` agree, and ``3``
agrees with ``"3.0"``. The region is ``--region``, else the ``AWS_REGION`` environment
variable, else ``AWS_DEFAULT_REGION``, else the SDK's own configuration.

Report (written to ``--out``, which then prints a one-line summary; printed otherwise)::

    {"schema_version": "2.0", "training_job_name", "training_job_status",
     "applied": {name: typed value}, "applied_raw": {name: str},
     "requested": {name: value},
     "drift": [{"name", "requested", "applied", "reason": "missing" | "mismatch"}],
     "unchecked": [name],
     "job": {"customization_technique", "peft", "base_model_arn",
             "model_package_group_arn", "source_model_package_arn",
             "output_model_package_arn"}}

``job.source_model_package_arn`` is the parent model package of a continued
customization job (``None`` for a job trained from a hub base model).

Exit codes: 0 no drift; 2 invalid input or the job could not be described; 3 drift
found.

The module is importable: ``build_report(description, requested)`` works on a
DescribeTrainingJob response, and ``main(argv, client=...)`` accepts any object with a
``describe_training_job(TrainingJobName=...)`` method.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = "2.0"
EXIT_OK = 0
EXIT_INPUT = 2
EXIT_DRIFT = 3

_INT_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")
_REL_TOL = 1e-6


class InputError(Exception):
    """A contract violation in the script's inputs."""


def coerce(value: Any) -> Any:
    """Type one hyperparameter value; non-strings are returned unchanged."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    low = text.lower()
    if low in ("true", "false"):
        return low == "true"
    if _INT_RE.match(text):
        return int(text)
    if _FLOAT_RE.match(text):
        return float(text)
    if text[:1] in ("[", "{"):
        try:
            parsed = json.loads(text)
        except ValueError:
            return value
        if isinstance(parsed, (list, dict)):
            return parsed
    return value


def typed_hyperparameters(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Every applied value typed with ``coerce``."""
    return {str(k): coerce(v) for k, v in sorted((raw or {}).items())}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def values_match(requested: Any, applied: Any) -> bool:
    """Whether an applied value equals a requested one after typing both."""
    req, app = coerce(requested), coerce(applied)
    if isinstance(req, bool) or isinstance(app, bool):
        return isinstance(req, bool) and isinstance(app, bool) and req == app
    if _is_number(req) and _is_number(app):
        return math.isclose(float(req), float(app), rel_tol=_REL_TOL, abs_tol=0.0)
    return req == app


def compare(requested: Dict[str, Any], applied: Dict[str, Any]) -> Tuple[List[dict], List[str]]:
    """Drift entries and the names left unchecked (requested as null)."""
    drift: List[dict] = []
    unchecked: List[str] = []
    for name in sorted(requested):
        want = requested[name]
        if want is None:
            unchecked.append(name)
            continue
        if name not in applied:
            drift.append({"name": name, "requested": want, "applied": None, "reason": "missing"})
        elif not values_match(want, applied[name]):
            drift.append(
                {"name": name, "requested": want, "applied": applied[name], "reason": "mismatch"}
            )
    return drift, unchecked


def requested_from(obj: Any) -> Dict[str, Any]:
    """The flat name -> value map from a requested-values document."""
    if not isinstance(obj, dict):
        raise InputError("requested values must be a JSON object of name -> value")
    if "hyperparameters" not in obj:
        return dict(obj)
    inner = obj["hyperparameters"]
    if not isinstance(inner, dict):
        raise InputError("'hyperparameters' must be a JSON object of name -> value")
    return dict(inner)


def load_requested(path: str) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise InputError(f"requested file not found: {path}")
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise InputError(f"requested file is not valid JSON: {path}: {exc}") from exc
    return requested_from(obj)


def job_facts(description: Dict[str, Any]) -> Dict[str, Optional[str]]:
    """Technique and lineage facts of the job, for the caller's lineage check."""
    serverless = description.get("ServerlessJobConfig") or {}
    package_config = description.get("ModelPackageConfig") or {}
    return {
        "customization_technique": serverless.get("CustomizationTechnique"),
        "peft": serverless.get("Peft"),
        "base_model_arn": serverless.get("BaseModelArn"),
        "model_package_group_arn": package_config.get("ModelPackageGroupArn"),
        "source_model_package_arn": package_config.get("SourceModelPackageArn"),
        "output_model_package_arn": description.get("OutputModelPackageArn"),
    }


def build_report(description: Dict[str, Any], requested: Dict[str, Any]) -> Dict[str, Any]:
    """The read-back report for one DescribeTrainingJob response."""
    raw = description.get("HyperParameters") or {}
    if not isinstance(raw, dict):
        raise InputError("DescribeTrainingJob returned HyperParameters that is not a map")
    applied = typed_hyperparameters(raw)
    drift, unchecked = compare(requested, applied)
    return {
        "schema_version": SCHEMA_VERSION,
        "training_job_name": description.get("TrainingJobName"),
        "training_job_status": description.get("TrainingJobStatus"),
        "applied": applied,
        "applied_raw": {str(k): v for k, v in sorted(raw.items())},
        "requested": requested,
        "drift": drift,
        "unchecked": unchecked,
        "job": job_facts(description),
    }


def resolve_region(region: Optional[str] = None) -> Optional[str]:
    """``region``, else ``AWS_REGION``, else ``AWS_DEFAULT_REGION``; None leaves it to the
    SDK's configuration (botocore itself reads only ``AWS_DEFAULT_REGION``)."""
    return region or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")


def make_client(region: Optional[str] = None):
    """A SageMaker client (boto3 is imported only here)."""
    os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")
    import boto3  # noqa: PLC0415 - optional dependency, needed only for the live call

    region = resolve_region(region)
    if region:
        return boto3.client("sagemaker", region_name=region)
    return boto3.client("sagemaker")


def _parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read a training job's applied hyperparameters and report drift "
        "from the requested values."
    )
    parser.add_argument(
        "--training-job-name", required=True, help="Name of the training job to describe."
    )
    parser.add_argument(
        "--requested",
        required=True,
        help="JSON file: name -> requested value, or an object with a "
        "'hyperparameters' object (such as a recipe).",
    )
    parser.add_argument(
        "--region",
        default=None,
        help="AWS region of the training job (default: AWS_REGION, else "
        "AWS_DEFAULT_REGION, else the SDK's configuration).",
    )
    parser.add_argument("--out", default=None, help="Write the JSON report to this path.")
    return parser.parse_args(argv)


def _format(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def main(argv: Optional[List[str]] = None, client: Any = None) -> int:
    args = _parse_args(argv)
    try:
        requested = load_requested(args.requested)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT

    try:
        sm = client if client is not None else make_client(args.region)
        description = sm.describe_training_job(TrainingJobName=args.training_job_name)
    except Exception as exc:  # noqa: BLE001 - any SDK or network failure is reported the same way
        print(
            f"error: could not describe training job {args.training_job_name}: "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return EXIT_INPUT

    try:
        report = build_report(description, requested)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT

    text = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print(
            f"wrote {out}: {len(report['applied'])} applied, "
            f"{len(report['drift'])} drift, {len(report['unchecked'])} unchecked"
        )
    else:
        print(text)

    for entry in report["drift"]:
        print(
            f"drift: {entry['name']} requested {_format(entry['requested'])} "
            f"applied {_format(entry['applied'])} ({entry['reason']})",
            file=sys.stderr,
        )
    if report["drift"]:
        return EXIT_DRIFT
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
