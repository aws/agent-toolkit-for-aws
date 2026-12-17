"""Decode Hub criteria responses and validate a monitoring criteria.

These helpers inspect the returned document; they select no resource and write nothing.
The SDK has no monitoring-criteria validator, and the service creates a monitoring configuration without checking
whether its criteria has aggregations or benchmark conditions, so these checks keep out of a monitoring write a
document whose own fields show it is not a monitoring criteria. They set no upper limit on scorers or conditions:
those are the service's and can change. What needs each scorer's evaluator document is the workflow's check, not
this module's.
Dependencies come from the calling template's verified SDK environment.
"""

import json
import re


class CriteriaDocumentError(ValueError):
    """The Hub response is not a criteria document these helpers read."""


def hub_coordinates(arn, *, region, account_id, partition):
    """Validate the exact JsonDoc ARN against the confirmed target's coordinates."""
    parts = str(arn).split(":", 5)
    coordinates = parts[-1].split("/")
    if (
        len(parts) != 6
        or parts[:3] != ["arn", partition, "sagemaker"]
        or parts[3:5] != [region, account_id]
        or len(coordinates) != 5
        or coordinates[0] != "hub-content"
        or coordinates[2] != "JsonDoc"
        or not coordinates[1]
        or not coordinates[3]
        or not re.fullmatch(r"\d+\.\d+\.\d+", coordinates[4])
    ):
        raise ValueError(
            "Use a fully versioned JsonDoc criteria ARN in this target's account and region."
        )
    return tuple(coordinates[1:])


def _shown_version(version):
    """A registrant controls SchemaVersion: echo it only when it is a plain version."""
    known = isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version)
    return f"SchemaVersion {version!r}" if known else "an unrecognized SchemaVersion"


def _entity(content):
    """The entity inside an AWS/EvaluationCriteria Hub envelope."""
    try:
        document = json.loads(content["HubContentDocument"])
        if not isinstance(document, dict):
            raise TypeError
        if document.get("SubType") != "AWS/EvaluationCriteria":
            raise CriteriaDocumentError(
                f"its document has SubType {document.get('SubType')!r}, not AWS/EvaluationCriteria"
            )
        entity = document["JsonContent"]
        entity = json.loads(entity) if isinstance(entity, str) else entity
        if not isinstance(entity, dict):
            raise TypeError
        return entity
    except (TypeError, AttributeError, LookupError, json.JSONDecodeError):
        raise CriteriaDocumentError(
            "its document is not a readable AWS/EvaluationCriteria"
        ) from None


def _refusal(entity, scorers, conditions):
    """Why a v0.1.0 document is not a monitoring criteria (eval-criteria's monitoring-criteria-schema.md), or None."""
    levels = [
        field
        for field in (
            "PublicBenchmark",
            "MetricAggregations",
            "DerivedMetrics",
            "BenchmarkPassConditions",
        )
        if field in entity
    ]
    if levels:
        return (
            f"The criteria document sets {' and '.join(levels)}: it is an evaluation criteria, "
            "from which a monitoring criteria can be authored."
        )
    if not scorers or any(
        not isinstance(scorer, dict) or ("Evaluator" in scorer) == ("BuiltInEvaluator" in scorer)
        for scorer in scorers
    ):
        return (
            "The criteria document has no usable CustomBenchmark Scorers: monitoring needs scorers that each name "
            "exactly one of Evaluator or BuiltInEvaluator."
        )
    if not conditions:
        return "The criteria document has no usable PerSamplePassConditions, so no trace would be decided."
    if any(
        not isinstance(condition, dict) or condition.get("ReturnType") != "boolean"
        for condition in conditions
    ):
        return "A per-sample condition of the criteria document is not an object whose ReturnType is boolean."
    if "OutputDataConfig" in entity:
        return "The criteria document sets OutputDataConfig, which a monitoring criteria does not have."
    return None


def monitoring_criteria(content, *, gate=True):
    """Read the criteria document a monitoring configuration names.

    Returns {"schema_version": "0.1.0", "scorers": [...], "conditions": [the PerSamplePassConditions]}. Raises
    CriteriaDocumentError for a response that holds no v0.1.0 criteria document, one with no SchemaVersion included.
    With `gate`, the check before a configuration is created or switched to this criteria, it also raises ValueError
    for a document that is not a monitoring criteria: an evaluation criteria, unusable scorers, a missing or
    non-boolean per-sample condition, or an OutputDataConfig. The status collector passes gate=False to report what an
    existing configuration reads.
    """
    entity = _entity(content)
    if "SchemaVersion" not in entity:
        raise CriteriaDocumentError(
            "its document has no SchemaVersion, so it is not a monitoring criteria"
        )
    if entity["SchemaVersion"] != "0.1.0":
        raise CriteriaDocumentError(
            f"its document has {_shown_version(entity['SchemaVersion'])}, not 0.1.0"
        )
    benchmark = entity.get("CustomBenchmark")
    scorers = benchmark.get("Scorers") if isinstance(benchmark, dict) else None
    conditions = entity.get("PerSamplePassConditions")
    read = {
        "schema_version": "0.1.0",
        "scorers": scorers if isinstance(scorers, list) else [],
        "conditions": conditions if isinstance(conditions, list) else [],
    }
    refusal = _refusal(entity, read["scorers"], read["conditions"]) if gate else None
    if refusal:
        raise ValueError(refusal)
    return read
