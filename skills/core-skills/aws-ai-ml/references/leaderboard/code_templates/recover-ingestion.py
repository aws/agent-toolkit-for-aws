# NOTEBOOK_EXEMPT: recovery is a two-run script with a digest-bound approval checkpoint.
"""Recover one failed leaderboard ingestion from its MLflow run.

Dependencies: mlflow, sagemaker-mlflow, and the SageMaker Python SDK that
provides the Leaderboard and Candidate resources.

First run: leave APPROVED_REQUEST_SHA256 unfilled. The script validates the
PySDK resource inputs, resolves the execution role for the confirmation
record, and exits without writing. After the user approves that exact record,
replace the digest placeholder and run again.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from typing import Any

import mlflow
from botocore.exceptions import BotoCoreError, ClientError
from mlflow.tracking import MlflowClient

MLFLOW_TRACKING_URI = "[MLFLOW_TRACKING_URI]"
RUN_ID = "[RUN_ID]"
REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION
APPROVED_REQUEST_SHA256 = "[APPROVED_REQUEST_SHA256]"

from sagemaker.core import Attribution, set_attribution
from sagemaker.core.helper.session_helper import get_execution_role
from sagemaker.core.resources import Candidate
from sagemaker.core.shapes.shapes import (
    LeaderboardCandidateConfig,
    LeaderboardCustomerModelConfig,
    LeaderboardEvaluationResult,
)

try:
    from sagemaker.core.shapes.shapes import LeaderboardCandidateDimension
except ImportError:  # an SDK built before candidate Dimensions existed
    LeaderboardCandidateDimension = None

_TAG_PREFIX = "mlflow.sagemaker.leaderboard"
INGESTION_TAG_ARN = _TAG_PREFIX + ".arn"
INGESTION_TAG_CANDIDATE_ID = _TAG_PREFIX + ".candidate_id"
INGESTION_TAG_MODEL_REF = _TAG_PREFIX + ".subject.model_ref"
INGESTION_TAG_PROMPT_TEMPLATE_ARN = _TAG_PREFIX + ".subject.prompt_template_arn"
INGESTION_TAG_DATASET_ARN = _TAG_PREFIX + ".dataset_arn"
INGESTION_TAG_EVAL_CRITERIA_ARN = _TAG_PREFIX + ".eval_criteria_arn"
INGESTION_TAG_DISPLAY_NAME = _TAG_PREFIX + ".candidate.display_name"
INGESTION_TAG_EVALUATION_JOB_ARN = _TAG_PREFIX + ".reference.evaluation_job_arn"
INGESTION_TAG_REFERENCES = _TAG_PREFIX + ".references"
INGESTION_TAG_LABELS = _TAG_PREFIX + ".candidate.labels"
# A run evaluated with a Knowledge Base carries its RAG settings under these tags. Each is sent as
# the candidate Dimension it maps to; they are part of the candidate's identity, so without them
# the metrics would be added to the candidate of the same model evaluated without retrieval.
INGESTION_RAG_TAGS = {
    _TAG_PREFIX + ".subject.rag.knowledge_base_arn": "RAG_KNOWLEDGE_BASE_ARN",
    _TAG_PREFIX + ".subject.rag.knowledge_base_last_modified_time": (
        "RAG_KNOWLEDGE_BASE_LAST_MODIFIED_TIME"
    ),
    _TAG_PREFIX + ".subject.rag.number_of_results": "RAG_NUMBER_OF_RESULTS",
    _TAG_PREFIX + ".subject.rag.prompt_template_arn": "RAG_PROMPT_TEMPLATE_ARN",
}
DEFAULT_INGESTION_CRITERION = "default"
METRIC_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_\-/:.]{0,255}$")


def _require_filled(name: str, value: str) -> None:
    if not value or (value.startswith("[") and value.endswith("]")):
        raise ValueError(f"Fill {name} before running this script")


def _required_tag(tags: dict[str, str], name: str) -> str:
    value = tags.get(name, "").strip()
    if not value:
        raise ValueError(f"run is missing required leaderboard tag: {name}")
    return value


def _parse_string_map(raw: str | None, name: str) -> dict[str, str]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a JSON object") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return {str(key): str(item) for key, item in value.items()}


def _recorded_at(run: Any) -> datetime:
    end_time = run.info.end_time
    if not isinstance(end_time, (int, float)) or isinstance(end_time, bool):
        raise ValueError("the finished MLflow run has no valid end_time")
    return datetime.fromtimestamp(float(end_time) / 1000, tz=timezone.utc)


def _metrics(run: Any) -> dict[str, float]:
    metrics: dict[str, float] = {}
    invalid: list[str] = []
    for name, value in run.data.metrics.items():
        if not METRIC_NAME_PATTERN.fullmatch(str(name)):
            invalid.append(str(name))
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"MLflow metric {name!r} is not numeric")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"MLflow metric {name!r} is not finite")
        metrics[str(name)] = number
    if invalid:
        raise ValueError("MLflow metric names are invalid for Leaderboard: " + ", ".join(invalid))
    if not metrics:
        raise ValueError("the MLflow run has no metrics to publish")
    return metrics


def _references(tags: dict[str, str]) -> dict[str, str]:
    references = _parse_string_map(tags.get(INGESTION_TAG_REFERENCES), INGESTION_TAG_REFERENCES)
    evaluation_job_arn = tags.get(INGESTION_TAG_EVALUATION_JOB_ARN, "").strip()
    if evaluation_job_arn:
        references["EVALUATION_JOB"] = evaluation_job_arn
    return references


def _build_candidate_input(run: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    tags = {
        str(key): "" if value is None else str(value).strip()
        for key, value in run.data.tags.items()
    }
    leaderboard_arn = _required_tag(tags, INGESTION_TAG_ARN)
    model_ref = _required_tag(tags, INGESTION_TAG_MODEL_REF)
    dataset_arn = _required_tag(tags, INGESTION_TAG_DATASET_ARN)
    eval_criteria_arn = _required_tag(tags, INGESTION_TAG_EVAL_CRITERIA_ARN)

    config_kwargs = {
        "model_ref": model_ref,
        "dataset_arn": dataset_arn,
        "eval_criteria_arn": eval_criteria_arn,
    }
    prompt_template_arn = tags.get(INGESTION_TAG_PROMPT_TEMPLATE_ARN, "")
    if prompt_template_arn:
        config_kwargs["prompt_template_arn"] = prompt_template_arn
    dimensions = {
        key: tags[tag] for tag, key in INGESTION_RAG_TAGS.items() if tags.get(tag)
    }
    if dimensions:
        if LeaderboardCandidateDimension is None:
            raise ValueError(
                "the run was evaluated with a Knowledge Base, and the installed SageMaker Python SDK "
                "cannot send candidate Dimensions, so its metrics would be added to the candidate "
                "evaluated without retrieval. Upgrade the SageMaker Python SDK, then run this "
                "script again."
            )
        config_kwargs["dimensions"] = [
            LeaderboardCandidateDimension(key=key, value=value)
            for key, value in sorted(dimensions.items())
        ]
    candidate_config = LeaderboardCandidateConfig(
        customer_model_config=LeaderboardCustomerModelConfig(**config_kwargs)
    )

    metrics = _metrics(run)
    recorded_at = _recorded_at(run)
    references = _references(tags)
    result_kwargs: dict[str, Any] = {
        "criterion_name": DEFAULT_INGESTION_CRITERION,
        "metrics": metrics,
        "recorded_at": recorded_at,
        "producer": "MLFLOW",
        "source_id": run.info.run_id,
    }
    if references:
        result_kwargs["references"] = references
    evaluation_result = LeaderboardEvaluationResult(**result_kwargs)

    end_time = int(run.info.end_time)
    client_token = hashlib.sha256(f"{run.info.run_id}:{end_time}".encode("utf-8")).hexdigest()[:64]
    labels = _parse_string_map(tags.get(INGESTION_TAG_LABELS), INGESTION_TAG_LABELS)
    display_name = tags.get(INGESTION_TAG_DISPLAY_NAME) or run.info.run_name

    create_kwargs = {
        "leaderboard_arn": leaderboard_arn,
        "candidate_config": candidate_config,
        "evaluation_results": [evaluation_result],
        "client_token": client_token,
    }
    if display_name:
        create_kwargs["display_name"] = display_name
    if labels:
        create_kwargs["labels"] = labels

    approval_payload = {
        "leaderboard_arn": leaderboard_arn,
        "candidate_config": {
            "model_ref": model_ref,
            "dataset_arn": dataset_arn,
            "eval_criteria_arn": eval_criteria_arn,
            "prompt_template_arn": prompt_template_arn or None,
            "dimensions": dimensions,
        },
        "evaluation_results": [
            {
                "criterion_name": DEFAULT_INGESTION_CRITERION,
                "metrics": metrics,
                "recorded_at": recorded_at,
                "producer": "MLFLOW",
                "source_id": run.info.run_id,
                "references": references,
            }
        ],
        "display_name": display_name or None,
        "labels": labels,
        "client_token": client_token,
    }
    return create_kwargs, approval_payload


def _request_digest(payload: dict[str, Any]) -> str:
    def encode(value: Any) -> str:
        if isinstance(value, datetime):
            return value.astimezone(timezone.utc).isoformat()
        raise TypeError(f"unsupported request value: {type(value).__name__}")

    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        default=encode,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _summary(role_arn: str, payload: dict[str, Any], digest: str) -> dict[str, Any]:
    result = payload["evaluation_results"][0]
    return {
        "approval_required": True,
        "request_sha256": digest,
        "execution_role_arn": role_arn,
        "permission_used": f"sagemaker:AddCandidate on {payload['leaderboard_arn']}",
        "leaderboard_arn": payload["leaderboard_arn"],
        "candidate_config": payload["candidate_config"],
        "display_name": payload["display_name"],
        "metric_names": sorted(result["metrics"]),
        "recorded_at": result["recorded_at"].isoformat(),
        "writes": [
            "Append this run's metrics with SageMaker Candidate.create",
            "Replace this run's empty candidate_id tag with the returned CandidateId",
        ],
    }


def _metrics_match(actual: dict[str, Any], expected: dict[str, float]) -> bool:
    return all(
        isinstance(actual.get(name), (int, float))
        and not isinstance(actual.get(name), bool)
        and math.isclose(actual[name], value, rel_tol=1e-9, abs_tol=1e-12)
        for name, value in expected.items()
    )


def _verification_result(
    candidate: Any,
    run_id: str,
    expected_metrics: dict[str, float],
) -> dict[str, Any]:
    results = candidate.evaluation_results or []
    published = any(
        result.source_id == run_id and _metrics_match(result.metrics or {}, expected_metrics)
        for result in results
    )
    if not published:
        return {
            "status": "written_unverified",
            "candidate_id": candidate.candidate_id,
            "errors": [],
        }
    return {"status": "published", "candidate_id": candidate.candidate_id}


def _post_write_result(
    mlflow_client: MlflowClient,
    candidate: Any,
    run_id: str,
    expected_metrics: dict[str, float],
) -> dict[str, Any]:
    result = _verification_result(candidate, run_id, expected_metrics)
    try:
        mlflow_client.set_tag(run_id, INGESTION_TAG_CANDIDATE_ID, candidate.candidate_id)
    except Exception as exc:  # Candidate.create succeeded; preserve that irreversible result.
        return {
            "status": "written_unverified",
            "candidate_id": candidate.candidate_id,
            "errors": [
                {
                    "step": "SetMlflowCandidateIdTag",
                    "code": type(exc).__name__,
                    "message": str(exc),
                }
            ],
        }
    return result


def main() -> None:
    for name, value in (
        ("MLFLOW_TRACKING_URI", MLFLOW_TRACKING_URI),
        ("RUN_ID", RUN_ID),
        ("REGION", REGION),
    ):
        _require_filled(name, value)

    set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)
    mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
    mlflow_client = MlflowClient()
    run = mlflow_client.get_run(RUN_ID)

    role_arn = get_execution_role()
    create_kwargs, approval_payload = _build_candidate_input(run)
    digest = _request_digest(approval_payload)
    print(json.dumps(_summary(role_arn, approval_payload, digest), indent=2, sort_keys=True))

    if APPROVED_REQUEST_SHA256.startswith("["):
        print("No writes performed. Ask the user to approve this exact summary and digest.")
        return
    if APPROVED_REQUEST_SHA256 != digest:
        raise PermissionError("approved request digest does not match the validated request")

    try:
        candidate = Candidate.create(
            **create_kwargs,
            region=REGION,
        )
    except ClientError as exc:
        if exc.operation_name != "GetCandidate":
            raise
        result = {
            "status": "written_unverified",
            "candidate_id": None,
            "errors": [
                {
                    "step": "GetCandidate",
                    "code": exc.response.get("Error", {}).get("Code", "ClientError"),
                    "message": exc.response.get("Error", {}).get("Message", str(exc)),
                }
            ],
        }
        print(json.dumps(result, sort_keys=True))
        return
    except BotoCoreError as exc:
        result = {
            "status": "write_status_unknown",
            "candidate_id": None,
            "errors": [
                {
                    "step": "CandidateCreate",
                    "code": type(exc).__name__,
                    "message": str(exc),
                }
            ],
        }
        print(json.dumps(result, sort_keys=True))
        return

    if not candidate or not candidate.candidate_id:
        raise RuntimeError("Candidate.create returned no CandidateId")

    expected_metrics = approval_payload["evaluation_results"][0]["metrics"]
    result = _post_write_result(mlflow_client, candidate, RUN_ID, expected_metrics)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
