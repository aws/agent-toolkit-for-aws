"""
Read and check the GapAnalysis job's files for the client.

A GapAnalysis job writes its contract files per job (see
``gap-analysis/references/api-output-schema.md``); ``gap_analysis_api.py`` downloads
them into the job folder ``manifests/gap_analysis/<job_name>/`` under the
service's own names:

- ``gap_analysis_{metric-name}.json`` — the category summary.
- ``gap_rows_{metric-name}.jsonl`` — one record per labeled FAILING row.
- ``gap_pass_labels_{metric-name}.jsonl`` — one record per near-threshold
  pass, with the judge's pass verdict.
- ``gap_pass_samples_{metric-name}.jsonl`` — a bounded sample of the passing
  seed and train_probe rows, with their content.
- ``threshold_derivation_{metric-name}.json`` — the derivation report, only
  when the service derived the key metric's threshold.

This module loads them, checks a request before it is submitted
(``check_submittable`` / ``require_submittable`` on the evaluated file's recorded
split counts, ``check_request`` / ``require_valid_request`` on the request's evaluation
ARNs, ``HealthCheckReferenceEvaluationJobArn`` and ``RunToRunVariation``,
``require_supported_criteria_version`` on the criteria's DescribeHubContent
response), and does the client's arithmetic on the outputs, from ids and summary
numbers only (``gap-analysis/references/io-contract.md``, How the client uses the
outputs):

- ``failing_ids`` / ``passing_ids`` and the ``ids`` subcommand: the row-id files of
  the SDG input roles (``seed_failure``, ``train_failure``, ``seed_pass``,
  ``train_pass``); never a dev id.
- ``find_comparison`` / ``prior_comparison`` / ``reference_model``: the summary's
  ``comparisons[]`` entry of one model, found by its model identity
  ``{ModelId, InputModelPackageArn}``. The service does not know what each model is;
  the client does (the `init_from` model, the base, the previous iteration's pick).
- ``selection_evidence`` and the ``select-evidence`` subcommand: the arms' sealed
  selection aggregates side by side (``splits.selection`` and the ``splits.selection``
  of each arm's `init_from` and base comparisons on its per-arm job), ranked in the
  metric's direction, with the cross-arm tie margin.
- ``validity_checks`` and the ``health-checks`` subcommand: the ``health.checks``
  entries a candidate's validity reads, with ``label_recall_drop_vs_init``
  taken from the entry against the `init_from` model only.

The comparisons, the noise band, the MDE, output health and the budget gate are the
service's (``comparisons``, ``splits.dev.mde``, ``health`` in the summary); nothing
here recomputes them. No evaluation row is read: the evaluation itself is the
managed job's.

Failure is NOT recomputed here. A row's membership in the failing-rows file is
the failure marker — ``gap-analysis`` already applied the key metric's per-sample
(per-row) pass condition on its EvaluationCriteria, not an aggregate/dataset-level
threshold, and wrote only the failing rows it labeled
(``diff_class`` ``persistent`` or ``regressed``; resolved/maintained rows are
omitted). The ``score`` field is checked for shape only; it is never compared
against a threshold here. No default is ever filled in for a missing required
field — a missing field is an error (see the reader rules in
``gap-analysis/references/api-output-schema.md``).

Stdlib only: the loaders and the subcommands never import boto3, so they run and
test without AWS.
"""

import argparse
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

# Required keys on the category summary (gap_analysis_{metric-name}.json).
_SUMMARY_REQUIRED = ("scoring_method", "overall_comparison", "diff_counts", "provenance")
# Required keys whose value may be null: a job with no dev row (an arm's selection-phase
# evaluation, a reopen slice-0 evaluation) has ``overall_comparison`` null.
_SUMMARY_NULLABLE = ("overall_comparison",)
# Required fields on every failing-row record (gap_rows_{metric-name}.jsonl).
_ROW_REQUIRED = ("id", "split", "category", "type", "score", "diff_class")
# Required fields on every pass-label record (gap_pass_labels_{metric-name}.jsonl).
_PASS_REQUIRED = ("id", "split", "verdict", "score", "margin", "judge_explanation")

# The service's vocabulary, as the client mirror lists it
# (``gap-analysis/references/taxonomy.md``).
STRUCTURAL_CATEGORIES = (
    "placeholder_output",
    "type_mismatch",
    "length_too_verbose",
    "length_too_terse",
    "class_distribution_skew",
)
SEMANTIC_CATEGORIES = (
    "parametric_knowledge_leakage",
    "entity_misattribution",
    "temporal_fiscal_confusion",
    "math_error_correct_extraction",
    "miscalibrated_refusal",
    "incomplete_multipart_extraction",
    "incomplete_required_work",
    "span_boundary_mismatch",
    "surface_cue_overreliance",
    "low_freq_label_undercoverage",
    "ambiguous_edgecase_routing",
    "ground_truth_noise",
    "output_contract_violation",
    "scorer_false_negative",
)
PASS_VERDICTS = ("pass_confirmed", "scorer_false_positive")
# The splits a GapAnalysis job analyzes besides test, which it only reports, and
# selection, which it seals. The service analyzes train_probe as its own split; the
# pre-submit split gate uses this tuple too.
SERVER_SPLITS = ("seed", "dev", "train_probe")
# The splits a job counts without analyzing them.
COUNTED_SPLITS = ("test",)
# The splits a job accepts and seals: it reports their aggregates only, never their
# content or ids (api-output-schema.md, Sealed selection split).
SEALED_SPLITS = ("selection",)
# The most ContextualEvaluationJobArns a request may name (io-contract.md, Inputs); the
# service's request check uses the same limit.
MAX_CONTEXTUAL_EVALUATIONS = 6
# The two fields of a model identity, as the summary's comparisons[].model,
# health.reference.model and health.checks[].model carry it.
MODEL_IDENTITY_KEYS = ("ModelId", "InputModelPackageArn")
# Where a comparisons[] entry comes from: the previous iteration's pick (the prior job's own
# evaluations) or a model of the request's contextual evaluations.
COMPARISON_SOURCES = ("prior", "contextual")
# The health check that runs against every comparison model; the client keeps the entry
# against the `init_from` model (io-contract.md, Health and the budget gate).
RECALL_VS_INIT_CHECK = "label_recall_drop_vs_init"
# The closed set of `health.checks[].outcome` values (api-output-schema.md).
CHECK_OUTCOMES = ("passed", "tripped", "warned", "unknown")
# The metric directions a summary's provenance.metric_direction can name.
METRIC_DIRECTIONS = ("higher_is_better", "lower_is_better")
# The SDG input roles and the split each reads (never dev: dev rows are held out). A failure role
# lists the split's failing ids, a pass role its passing ids.
SDG_ROLES = {
    "seed_failure": "seed",
    "train_failure": "train_probe",
    "seed_pass": "seed",
    "train_pass": "train_probe",
}
# Required fields on every pass-sample record (gap_pass_samples_{metric-name}.jsonl);
# `prediction` may be null.
_SAMPLE_REQUIRED = ("id", "split", "score", "margin", "prompt", "answer", "gold")
# A judge-proposed category: "extended." + lowercase letters, digits, underscores.
EXTENDED_RE = r"^extended\.[a-z0-9_]+$"

# The derivation report's closed values (gap-analysis/references/io-contract.md).
_DERIVATION_REQUIRED = (
    "schema_version",
    "metric",
    "split",
    "suggested_expression",
    "operator",
    "threshold",
    "n_rows",
)
_EXPRESSION_REQUIRED = ("Language", "ReturnType", "AggregationLevel", "Label", "Value")
_DERIVATION_OPERATORS = (">=", "<=")
_DERIVATION_METHODS = ("binary", "full_credit", "sweep")
_DIRECTIONS = {">=": "higher_is_better", "<=": "lower_is_better"}
_DIRECTION_SOURCES = ("evaluator", "default", "sweep")
_EXPRESSION_VALUE = re.compile(
    r"^\s*(?P<label>[A-Za-z_][A-Za-z0-9_]*)\s*(?P<op>>=|<=|>|<)\s*"
    r"(?P<num>[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*$"
)

# The EvaluationCriteria schema versions this client sends (0.1.0 only), and the tail of
# its error for any other version.
SUPPORTED_CRITERIA_SCHEMA_VERSIONS = ("0.1.0",)
_SUPPORTED_CRITERIA_SCHEMA_TEXT = (
    "this client sends EvaluationCriteria schema version 0.1.0 only "
    "(the criteria's JsonContent SchemaVersion, else its DocumentSchemaVersion)"
)


def _finite_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _read_jsonl(path: str, what: str) -> List[Dict[str, Any]]:
    """One JSON object per non-empty line, in file order; ``ValueError`` names the line."""
    records: List[Dict[str, Any]] = []
    for line_number, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"malformed JSON in {path} at line {line_number}: {exc.msg}") from exc
        if not isinstance(record, dict):
            raise ValueError(f"{what} in {path} at line {line_number} is not a JSON object")
        records.append(record)
    return records


def load_category_summary(path: str) -> Dict[str, Any]:
    """Load the category summary ``gap_analysis_{metric-name}.json``.

    Validates the required top-level keys and that ``gap_taxonomy.categories``
    is present as a list. ``overall_comparison`` must be present but may be null:
    a job with no dev row has none. When a split's labeling was sampled, its
    ``splits.<split>.labeling.unlabeled_ids`` must be a list of strings; the
    optional ``splits.train_probe`` block, present only when the job had
    train_probe rows, follows the same rule, and the optional
    ``pass_verdicts.train_probe`` is accepted as it is. The optional
    ``splits.<split>.passing_ids`` (seed and train_probe blocks) must be a list
    of strings too, and ``passing_excluded_false_positive`` an integer. The sealed
    ``splits.selection`` block and the ``comparisons``, ``contextual_evaluations``,
    ``repeats``, ``run_to_run_variation``, ``health`` and ``test`` blocks are accepted
    as the service wrote them; ``find_comparison`` and the other readers check the
    parts they read. Raises
    ``ValueError`` naming the first missing or malformed field — never fills in
    a default.

    Args:
        path: Path to the category summary JSON.

    Returns:
        The parsed summary dict.

    Raises:
        ValueError: A required key is missing (or null, except
            ``overall_comparison``), ``gap_taxonomy.categories`` is absent or not
            a list, or an ``unlabeled_ids`` or ``passing_ids`` list is not a list
            of strings.
    """
    summary = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(summary, dict):
        raise ValueError(f"category summary {path} is not a JSON object")
    for key in _SUMMARY_REQUIRED:
        if key in _SUMMARY_NULLABLE:
            if key not in summary:
                raise ValueError(f"category summary {path} is missing required key {key!r}")
        elif summary.get(key) is None:
            raise ValueError(
                f"category summary {path} is missing required key {key!r} (absent or null)"
            )
    taxonomy = summary.get("gap_taxonomy")
    if not isinstance(taxonomy, dict) or "categories" not in taxonomy:
        raise ValueError(
            f"category summary {path} is missing required key 'gap_taxonomy.categories'"
        )
    if not isinstance(taxonomy["categories"], list):
        raise ValueError(f"category summary {path}: 'gap_taxonomy.categories' must be a list")
    splits = summary.get("splits")
    if isinstance(splits, dict):
        for split, block in splits.items():
            if not isinstance(block, dict):
                continue
            labeling = block.get("labeling")
            if isinstance(labeling, dict) and "unlabeled_ids" in labeling:
                ids = labeling["unlabeled_ids"]
                if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                    raise ValueError(
                        f"category summary {path}: 'splits.{split}.labeling.unlabeled_ids' "
                        "must be a list of strings"
                    )
            if "passing_ids" in block:
                ids = block["passing_ids"]
                if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                    raise ValueError(
                        f"category summary {path}: 'splits.{split}.passing_ids' "
                        "must be a list of strings"
                    )
            excluded = block.get("passing_excluded_false_positive")
            if excluded is not None and (
                isinstance(excluded, bool) or not isinstance(excluded, int)
            ):
                raise ValueError(
                    f"category summary {path}: 'splits.{split}.passing_excluded_false_positive' "
                    "must be an integer"
                )
    return summary


def load_gap_rows(path: str) -> List[Dict[str, Any]]:
    """Load the failing-rows file ``gap_rows_{metric-name}.jsonl``.

    Reads one JSON record per non-empty line and validates that each record
    carries every required field (``id``, ``split``, ``category``, ``type``,
    ``score``, ``diff_class``) with a non-null value. Raises ``ValueError``
    naming the missing or null field and the line number — never fills in a
    default. The optional ``structural_flags``, ``margin`` and
    ``truncated_class`` are accepted as they are.

    Args:
        path: Path to the failing-rows JSONL file.

    Returns:
        The failing rows in file order (deterministic).

    Raises:
        ValueError: A line is not valid JSON / not an object, or a record is
            missing a required field or has it set to null.
    """
    rows: List[Dict[str, Any]] = []
    for line_number, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"malformed JSON in {path} at line {line_number}: {exc.msg}") from exc
        if not isinstance(record, dict):
            raise ValueError(f"row in {path} at line {line_number} is not a JSON object")
        # A JSON null counts as missing: every required field is non-null.
        for field in _ROW_REQUIRED:
            if record.get(field) is None:
                raise ValueError(
                    f"row in {path} at line {line_number} is missing required "
                    f"field {field!r} (absent or null)"
                )
        score = record["score"]
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
        ):
            raise ValueError(
                f"row in {path} at line {line_number} has an invalid 'score' "
                f"{score!r}: expected a finite number"
            )
        rows.append(record)
    return rows


def load_pass_labels(path: str) -> List[Dict[str, Any]]:
    """Load the pass-label file ``gap_pass_labels_{metric-name}.jsonl``.

    Every record needs ``id``, ``split``, ``verdict``, ``score``, ``margin`` and
    ``judge_explanation`` (non-null), a ``verdict`` in ``PASS_VERDICTS``, a
    finite ``score`` and a finite ``margin`` >= 0. An empty file is valid: the
    job had no near-threshold pass. Every violation is collected and raised as
    one ``ValueError``.

    Args:
        path: Path to the pass-label JSONL file.

    Returns:
        The pass labels in file order.

    Raises:
        ValueError: A line is not a JSON object, or any record breaks a rule above.
    """
    records = _read_jsonl(path, "pass label")
    problems: List[str] = []
    for index, record in enumerate(records, start=1):
        where = f"pass label {index} ({record.get('id')!r})"
        missing = [f for f in _PASS_REQUIRED if record.get(f) is None]
        if missing:
            problems.append(f"{where} is missing {', '.join(missing)} (absent or null)")
        verdict = record.get("verdict")
        if verdict is not None and verdict not in PASS_VERDICTS:
            problems.append(
                f"{where} has verdict {verdict!r}; expected one of {list(PASS_VERDICTS)}"
            )
        score = record.get("score")
        if score is not None and not _finite_number(score):
            problems.append(f"{where} has score {score!r}; expected a finite number")
        margin = record.get("margin")
        if margin is not None and (not _finite_number(margin) or margin < 0):
            problems.append(f"{where} has margin {margin!r}; expected a finite number >= 0")
    if problems:
        raise ValueError(f"pass-label file {path} is invalid: " + "; ".join(problems))
    return records


def load_pass_samples(path: str) -> List[Dict[str, Any]]:
    """Load the pass-sample file ``gap_pass_samples_{metric-name}.jsonl``.

    Every record needs ``id``, ``split``, ``score``, ``margin``, ``prompt``,
    ``answer`` and ``gold`` (non-null) and a ``prediction`` key (its value may be
    null). An empty file is valid: neither seed nor train_probe had a pass. The
    service caps the file at a few rows per split, so it is a sample the client may
    read in full (R-11's gold-form check reads it). Every missing field is
    collected and raised as one ``ValueError``.

    Args:
        path: Path to the pass-sample JSONL file.

    Returns:
        The pass samples in file order.

    Raises:
        ValueError: A line is not a JSON object, or a record lacks a required field.
    """
    records = _read_jsonl(path, "pass sample")
    problems: List[str] = []
    for index, record in enumerate(records, start=1):
        missing = [f for f in _SAMPLE_REQUIRED if record.get(f) is None]
        if "prediction" not in record:
            missing.append("prediction")
        if missing:
            problems.append(
                f"pass sample {index} ({record.get('id')!r}) is missing " f"{', '.join(missing)}"
            )
    if problems:
        raise ValueError(f"pass-sample file {path} is invalid: " + "; ".join(problems))
    return records


def load_derivation_report(path: str) -> Dict[str, Any]:
    """Load the threshold derivation report ``threshold_derivation_{metric-name}.json``.

    Checks the fields the client reads (``gap-analysis/references/io-contract.md``):
    the required keys; ``split`` ``dev``; a ``suggested_expression`` object at
    ``AggregationLevel`` ``sample`` whose ``Value`` is ``<Label> <operator>
    <threshold>``; ``operator`` ``>=`` or ``<=``; a finite ``threshold``; an
    optional ``method`` (absent means ``sweep``); ``direction`` and
    ``direction_source`` together or not at all, the direction agreeing with the
    operator; ``judge_model`` and P/R/F1 null exactly for the ``binary`` method,
    P/R/F1 otherwise in [0, 1]; ``suggested_metric_aggregation`` an object or
    null; ``definition`` a string or null. Every violation is collected and
    raised as one ``ValueError``.

    Args:
        path: Path to the derivation report JSON.

    Returns:
        The parsed report dict.

    Raises:
        ValueError: The file is not a JSON object, or any rule above is broken.
    """
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError(f"threshold derivation report {path} is not a JSON object")
    problems: List[str] = []
    for key in _DERIVATION_REQUIRED:
        if report.get(key) is None:
            problems.append(f"missing required key {key!r} (absent or null)")
    if report.get("schema_version") is not None and not isinstance(report["schema_version"], str):
        problems.append(f"schema_version {report['schema_version']!r} must be a string")
    metric = report.get("metric")
    if metric is not None and (not isinstance(metric, str) or not metric.strip()):
        problems.append(f"metric {metric!r} must be a non-empty string")
    if report.get("split") is not None and report["split"] != "dev":
        problems.append(f"split {report['split']!r} must be 'dev'")
    operator = report.get("operator")
    if operator is not None and operator not in _DERIVATION_OPERATORS:
        problems.append(f"operator {operator!r} must be one of {list(_DERIVATION_OPERATORS)}")
    threshold = report.get("threshold")
    if threshold is not None and not _finite_number(threshold):
        problems.append(f"threshold {threshold!r} must be a finite number")
    n_rows = report.get("n_rows")
    if n_rows is not None and (
        isinstance(n_rows, bool) or not isinstance(n_rows, int) or n_rows < 0
    ):
        problems.append(f"n_rows {n_rows!r} must be a non-negative integer")

    expression = report.get("suggested_expression")
    if expression is not None:
        if not isinstance(expression, dict):
            problems.append("suggested_expression must be an object")
        else:
            missing = [k for k in _EXPRESSION_REQUIRED if expression.get(k) is None]
            if missing:
                problems.append(f"suggested_expression is missing {', '.join(missing)}")
            if expression.get("AggregationLevel") not in (None, "sample"):
                problems.append(
                    f"suggested_expression.AggregationLevel {expression['AggregationLevel']!r} must be 'sample'"
                )
            value = expression.get("Value")
            if value is not None:
                match = _EXPRESSION_VALUE.match(value) if isinstance(value, str) else None
                if match is None:
                    problems.append(
                        f"suggested_expression.Value {value!r} is not '<Label> <op> <number>'"
                    )
                else:
                    if (
                        expression.get("Label") is not None
                        and match["label"] != expression["Label"]
                    ):
                        problems.append(
                            f"suggested_expression.Value {value!r} does not use its Label "
                            f"{expression['Label']!r}"
                        )
                    if operator is not None and match["op"] != operator:
                        problems.append(
                            f"suggested_expression.Value {value!r} uses {match['op']!r}, "
                            f"not the operator {operator!r}"
                        )
                    number = float(match["num"])
                    if not math.isfinite(number):
                        problems.append(
                            f"suggested_expression.Value {value!r} has a non-finite literal"
                        )
                    elif _finite_number(threshold) and not math.isclose(
                        number, threshold, rel_tol=1e-9, abs_tol=1e-12  # type: ignore[arg-type]
                    ):
                        problems.append(
                            f"suggested_expression.Value {value!r} does not match threshold {threshold!r}"
                        )

    method = report.get("method", "sweep")
    if method not in _DERIVATION_METHODS:
        problems.append(f"method {method!r} must be one of {list(_DERIVATION_METHODS)}")
    has_direction = report.get("direction") is not None
    has_source = report.get("direction_source") is not None
    if has_direction != has_source:
        problems.append("direction and direction_source must be both present or both absent")
    if has_direction:
        direction = report["direction"]
        if direction not in _DIRECTIONS.values():
            problems.append(f"direction {direction!r} must be higher_is_better or lower_is_better")
        elif operator in _DIRECTIONS and _DIRECTIONS[operator] != direction:
            problems.append(f"direction {direction!r} disagrees with operator {operator!r}")
    if has_source and report["direction_source"] not in _DIRECTION_SOURCES:
        problems.append(
            f"direction_source {report['direction_source']!r} must be one of {list(_DIRECTION_SOURCES)}"
        )

    binary = method == "binary"
    if binary:
        set_fields = [
            k for k in ("judge_model", "precision", "recall", "f1") if report.get(k) is not None
        ]
        if set_fields:
            problems.append(f"{', '.join(set_fields)} must be null for the binary method")
    else:
        if report.get("judge_model") is None:
            problems.append(f"judge_model must be set for the {method} method")
        for key in ("precision", "recall", "f1"):
            value = report.get(key)
            if not _finite_number(value) or not 0 <= value <= 1:  # type: ignore[operator]
                problems.append(
                    f"{key} {value!r} must be a number in [0, 1] for the {method} method"
                )

    aggregation = report.get("suggested_metric_aggregation")
    if aggregation is not None and not isinstance(aggregation, dict):
        problems.append("suggested_metric_aggregation must be an object or null")
    definition = report.get("definition")
    if definition is not None and not isinstance(definition, str):
        problems.append("definition must be a string or null")

    if problems:
        raise ValueError(f"threshold derivation report {path} is invalid: " + "; ".join(problems))
    return report


def check_submittable(split_counts: Dict[str, Any]) -> List[str]:
    """Why a GapAnalysis job on this evaluation would be rejected, from its split counts.

    ``split_counts`` is ``{split: rows}`` of the file the evaluation job scored, as
    the run log records it (``gap-analysis/references/io-contract.md``, Pre-submit
    split gate): metadata, never the rows. The violations are a count that is not a
    non-negative integer, a split with rows
    outside ``SERVER_SPLITS``, ``COUNTED_SPLITS`` and ``SEALED_SPLITS`` (for example
    ``train``), and a file with no row of ``SERVER_SPLITS`` or ``SEALED_SPLITS``. A
    selection-phase or slice-0 evaluation holds selection rows and no dev row; the
    service seals them and accepts the job.

    Returns:
        Every violation, as messages; an empty list when the job may be submitted.
    """
    violations: List[str] = []
    counts = split_counts if isinstance(split_counts, dict) else {}
    accepted = SERVER_SPLITS + SEALED_SPLITS
    analyzed = ", ".join(SERVER_SPLITS[:-1]) + " and " + SERVER_SPLITS[-1]
    for split, count in sorted(counts.items()):
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            violations.append(
                f"the {split} count {count!r} is not a row count (a non-negative integer)"
            )
            continue
        if split in accepted or split in COUNTED_SPLITS:
            continue
        if count > 0:
            violations.append(
                f"the evaluation has {count} {split} row(s); GapAnalysis analyzes only "
                f"{analyzed} rows, seals selection rows and counts test rows"
            )
    if not any(
        isinstance(counts.get(s), int) and not isinstance(counts.get(s), bool) and counts.get(s) > 0  # type: ignore[operator]
        for s in accepted
    ):
        violations.append(
            f"the evaluation has no {analyzed} or selection row (split counts {counts or {}})"
        )
    return violations


def require_submittable(split_counts: Dict[str, Any]) -> None:
    """Raise ``ValueError`` when ``split_counts`` fail ``check_submittable``."""
    violations = check_submittable(split_counts)
    if violations:
        raise ValueError("GapAnalysis would reject this evaluation: " + "; ".join(violations))


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def check_request(
    eval_job_arns: Sequence[str],
    contextual_job_arns: Sequence[str],
    health_check_reference: Optional[str],
    run_to_run_variation: Any,
) -> List[str]:
    """Why the service would refuse these request fields, before the job is billed.

    The rules are the service's request rules (``gap-analysis/references/io-contract.md``,
    Inputs): ``ModelEvaluationJobArns`` names
    distinct jobs; ``ContextualEvaluationJobArns`` is a list of at most
    ``MAX_CONTEXTUAL_EVALUATIONS`` distinct ARNs, none of which is also one of
    ``ModelEvaluationJobArns``; ``HealthCheckReferenceEvaluationJobArn``, when set, is one
    of the contextual ARNs; and ``KeyMetrics[0].RunToRunVariation``, when set, is a finite
    number of 0 or more. A blank ``health_check_reference`` and a ``None``
    ``run_to_run_variation`` mean the field is not sent. The ARN patterns are checked by
    the template.

    Returns:
        Every violation, as messages; an empty list when the fields may be sent.
    """
    problems: List[str] = []
    analyzed = list(eval_job_arns) if isinstance(eval_job_arns, (list, tuple)) else []
    for i, arn in enumerate(analyzed):
        if arn in analyzed[:i]:
            problems.append(f"ModelEvaluationJobArns[{i}] {arn!r} is listed twice")
    if not isinstance(contextual_job_arns, (list, tuple)):
        problems.append(f"ContextualEvaluationJobArns must be a list, got {contextual_job_arns!r}")
        contextual: List[Any] = []
    else:
        contextual = list(contextual_job_arns)
    if len(contextual) > MAX_CONTEXTUAL_EVALUATIONS:
        problems.append(
            f"ContextualEvaluationJobArns names {len(contextual)} jobs; "
            f"at most {MAX_CONTEXTUAL_EVALUATIONS} are accepted"
        )
    seen = set()
    for i, arn in enumerate(contextual):
        if arn in seen:
            problems.append(f"ContextualEvaluationJobArns[{i}] {arn!r} is listed twice")
        seen.add(arn)
        if arn in analyzed:
            problems.append(
                f"ContextualEvaluationJobArns[{i}] {arn!r} is also one of "
                "ModelEvaluationJobArns; an analyzed job is not context"
            )
    if not _blank(health_check_reference) and health_check_reference not in contextual:
        problems.append(
            f"HealthCheckReferenceEvaluationJobArn {health_check_reference!r} is not one of "
            "ContextualEvaluationJobArns"
        )
    if run_to_run_variation is not None and (
        not _finite_number(run_to_run_variation) or run_to_run_variation < 0
    ):
        problems.append(
            f"KeyMetrics[0].RunToRunVariation {run_to_run_variation!r} must be a "
            "finite number of 0 or more"
        )
    return problems


def require_valid_request(
    eval_job_arns: Sequence[str],
    contextual_job_arns: Sequence[str],
    health_check_reference: Optional[str],
    run_to_run_variation: Any,
) -> None:
    """Raise ``ValueError`` when the request fields fail ``check_request``."""
    problems = check_request(
        eval_job_arns, contextual_job_arns, health_check_reference, run_to_run_variation
    )
    if problems:
        raise ValueError("GapAnalysis would refuse this request: " + "; ".join(problems))


def _criteria_entity(describe_response: Dict[str, Any]) -> Dict[str, Any]:
    """The criteria entity inside a DescribeHubContent response; ``{}`` when it cannot be decoded.

    ``HubContentDocument`` is JSON text whose ``JsonContent`` is JSON text (or an
    object). A malformed envelope is left to the service, which reports it.
    """
    try:
        document = json.loads(describe_response.get("HubContentDocument"))  # type: ignore[arg-type]
        entity = document.get("JsonContent")
        entity = json.loads(entity) if isinstance(entity, str) else entity
    except (TypeError, ValueError, AttributeError):
        return {}
    return entity if isinstance(entity, dict) else {}


def require_supported_criteria_version(describe_response: Dict[str, Any], arn: str) -> str:
    """Raise ``ValueError`` unless the criteria's schema version is 0.1.0.

    ``describe_response`` is the DescribeHubContent response for ``arn``. The
    version is read as the service reads it: the entity's ``SchemaVersion`` when
    ``JsonContent`` has one, else the response's ``DocumentSchemaVersion``.

    Returns:
        The schema version string, without surrounding spaces.
    """
    response = describe_response if isinstance(describe_response, dict) else {}
    entity = _criteria_entity(response)
    value = (
        entity["SchemaVersion"]
        if "SchemaVersion" in entity
        else response.get("DocumentSchemaVersion")
    )
    found = value.strip() if isinstance(value, str) else value
    if not isinstance(found, str) or found not in SUPPORTED_CRITERIA_SCHEMA_VERSIONS:
        raise ValueError(
            f"EvaluationCriteria {arn!r}: schema version {found!r} is not supported; {_SUPPORTED_CRITERIA_SCHEMA_TEXT}"
        )
    return found


def _split_block(summary: Dict[str, Any], split: str) -> Dict[str, Any]:
    splits = summary.get("splits") if isinstance(summary, dict) else None
    block = splits.get(split) if isinstance(splits, dict) else None
    return block if isinstance(block, dict) else {}


def failing_ids(
    summary: Dict[str, Any],
    gap_rows: Sequence[Dict[str, Any]],
    split: str,
    categories: Optional[Sequence[str]] = None,
) -> List[str]:
    """The failing ids of ``split``: the failing-rows file's ids of that split, then the
    split's ``labeling.unlabeled_ids`` (failing rows the judge did not label), each once.

    With ``categories``, only the labeled rows in one of them: an unlabeled row has no
    category, so ``unlabeled_ids`` are left out.
    """
    wanted = set(categories) if categories else None
    out: List[str] = []
    seen = set()
    for record in gap_rows:
        if record.get("split") != split or (
            wanted is not None and record.get("category") not in wanted
        ):
            continue
        row_id = str(record["id"])
        if row_id not in seen:
            seen.add(row_id)
            out.append(row_id)
    if wanted is None:
        labeling = _split_block(summary, split).get("labeling")
        unlabeled = labeling.get("unlabeled_ids") if isinstance(labeling, dict) else None
        for row_id in unlabeled or []:
            if row_id not in seen:
                seen.add(row_id)
                out.append(row_id)
    return out


def passing_ids(summary: Dict[str, Any], split: str) -> List[str]:
    """``splits.<split>.passing_ids`` of a ``seed`` or ``train_probe`` split.

    Raises:
        ValueError: ``split`` is another split (dev passes are never listed: dev rows are held out), or
            the summary has no ``passing_ids`` for it.
    """
    if split not in ("seed", "train_probe"):
        raise ValueError(f"passing ids exist only for seed and train_probe, not {split!r}")
    block = _split_block(summary, split)
    if not isinstance(block.get("passing_ids"), list):
        raise ValueError(f"the category summary has no splits.{split}.passing_ids")
    return [str(i) for i in block["passing_ids"]]


def role_ids(
    role: str,
    summary: Dict[str, Any],
    gap_rows: Sequence[Dict[str, Any]],
    categories: Optional[Sequence[str]] = None,
    exclude: Sequence[str] = (),
) -> List[Dict[str, str]]:
    """The ``{row_id, split}`` records of an SDG input role (``SDG_ROLES``).

    A failure role lists ``failing_ids`` of its split (``categories`` narrows it to
    labeled rows); a pass role lists ``passing_ids``. Ids in ``exclude`` are left out.

    Raises:
        ValueError: An unknown role, or ``categories`` on a pass role.
    """
    split = SDG_ROLES.get(role)
    if split is None:
        raise ValueError(f"unknown role {role!r}; use one of {sorted(SDG_ROLES)}")
    if role.endswith("_pass"):
        if categories:
            raise ValueError(f"{role}: passing rows have no category")
        ids = passing_ids(summary, split)
    else:
        ids = failing_ids(summary, gap_rows, split, categories)
    dropped = set(exclude)
    return [{"row_id": i, "split": split} for i in ids if i not in dropped]


def model_identity(value: Any, what: str = "model") -> Dict[str, Optional[str]]:
    """``{ModelId, InputModelPackageArn}`` of a model, as the summary names models.

    ``value`` is an object with a non-blank string ``ModelId`` and an optional
    ``InputModelPackageArn`` (a string, or absent, null or blank for a model that is not a
    model package): the ``[MODEL_ID]`` and ``[INPUT_MODEL_PACKAGE_ARN]`` the model's
    evaluations were submitted with, which their launch entries record as ``model`` and
    ``model_package``. Any other key is refused, so a typo is not read as "no package".

    Raises:
        ValueError: ``value`` is not such an object.
    """
    if not isinstance(value, dict):
        raise ValueError(
            f"{what} must be an object {{ModelId, InputModelPackageArn}}, got {value!r}"
        )
    unknown = sorted(set(value) - set(MODEL_IDENTITY_KEYS))
    if unknown:
        raise ValueError(f"{what} has unknown keys {unknown}; expected {list(MODEL_IDENTITY_KEYS)}")
    model_id = value.get("ModelId")
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError(f"{what} needs a non-blank ModelId, got {model_id!r}")
    package = value.get("InputModelPackageArn")
    if package is not None and not isinstance(package, str):
        raise ValueError(f"{what}.InputModelPackageArn must be a string or null, got {package!r}")
    return {
        "ModelId": model_id.strip(),
        "InputModelPackageArn": package.strip() if package and package.strip() else None,
    }


def same_model(model: Any, other: Any) -> bool:
    """Whether two model identities name one model: the same ``ModelId`` and the same
    ``InputModelPackageArn`` (both absent counts as the same), compared exactly, as the
    service compares them."""
    if not isinstance(model, dict) or not isinstance(other, dict):
        return False
    return all((model.get(key) or None) == (other.get(key) or None) for key in MODEL_IDENTITY_KEYS)


def _comparisons(summary: Dict[str, Any]) -> List[Dict[str, Any]]:
    comparisons = summary.get("comparisons") if isinstance(summary, dict) else None
    if comparisons is None:
        return []
    if not isinstance(comparisons, list) or not all(isinstance(e, dict) for e in comparisons):
        raise ValueError(
            "the category summary's comparisons must be a list of objects "
            "(GapAnalysis output schema 2.0)"
        )
    return comparisons


def find_comparison(
    summary: Dict[str, Any], model: Dict[str, Optional[str]], source: str = "contextual"
) -> Optional[Dict[str, Any]]:
    """The summary's ``comparisons[]`` entry of ``model`` with ``source``, else None.

    ``model`` is a ``model_identity``; ``source`` is ``contextual`` (a model of the
    request's contextual evaluations) or ``prior`` (the previous iteration's pick). The prior's entry
    is never merged with a contextual entry of the same model, so the source picks one.

    Raises:
        ValueError: an unknown ``source``, ``comparisons`` that is not a list, or two
            entries of the same source naming the model.
    """
    if source not in COMPARISON_SOURCES:
        raise ValueError(f"source {source!r} must be one of {list(COMPARISON_SOURCES)}")
    found = [
        entry
        for entry in _comparisons(summary)
        if entry.get("source") == source and same_model(entry.get("model"), model)
    ]
    if len(found) > 1:
        raise ValueError(
            f"{len(found)} {source} comparisons name model {model}: "
            + ", ".join(repr(e.get("key")) for e in found)
        )
    return found[0] if found else None


def prior_comparison(summary: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The ``comparisons[]`` entry of the previous iteration's pick (``source`` ``prior``), else None."""
    found = [entry for entry in _comparisons(summary) if entry.get("source") == "prior"]
    return found[0] if found else None


def reference_model(summary: Dict[str, Any]) -> Optional[Dict[str, Optional[str]]]:
    """``health.reference.model``: the model the request's ``HealthCheckReferenceEvaluationJobArn``
    named.

    In the loop it is always the base (``gap-analysis/references/io-contract.md``, Which
    ARNs each kind of job sends), so the base's comparison is the contextual entry of this
    model. None when the job had no ``HealthCheckReferenceEvaluationJobArn``.
    """
    health = summary.get("health") if isinstance(summary, dict) else None
    reference = health.get("reference") if isinstance(health, dict) else None
    model = reference.get("model") if isinstance(reference, dict) else None
    return model if isinstance(model, dict) else None


def _refusal(summary: Dict[str, Any], model: Dict[str, Optional[str]]) -> str:
    """Why the service left out ``model``'s contextual evaluations, from
    ``contextual_evaluations[]``; empty when none of them was refused."""
    entries = summary.get("contextual_evaluations") if isinstance(summary, dict) else None
    reasons = [
        f"{e.get('evaluation_job_arn')}: {e.get('reason')}"
        + (f" ({e.get('detail')})" if e.get("detail") else "")
        for e in entries or []
        if isinstance(e, dict)
        and e.get("treated_as") == "refused"
        and same_model(e.get("model"), model)
    ]
    return "; the service refused " + "; ".join(reasons) if reasons else ""


def _interval(block: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """``{delta, ci95, half_width}`` of a ``comparisons[].splits.selection`` block."""
    if not block:
        return None
    return {key: block.get(key) for key in ("delta", "ci95", "half_width")}


def _worse(ci95: Any, direction: str) -> Optional[bool]:
    """Whether a raw current − other interval says current is worse, in ``direction``:
    wholly below zero under ``higher_is_better``, wholly above it under
    ``lower_is_better``; None without an interval."""
    if not (isinstance(ci95, list) and len(ci95) == 2 and all(_finite_number(v) for v in ci95)):
        return None
    return ci95[1] < 0 if direction == "higher_is_better" else ci95[0] > 0


def _split_of(entry: Optional[Dict[str, Any]], split: str) -> Dict[str, Any]:
    splits = entry.get("splits") if isinstance(entry, dict) else None
    block = splits.get(split) if isinstance(splits, dict) else None
    return block if isinstance(block, dict) else {}


def metric_direction(summary: Dict[str, Any]) -> Optional[str]:
    """``provenance.metric_direction`` when it names a direction, else None."""
    provenance = summary.get("provenance") if isinstance(summary, dict) else None
    direction = provenance.get("metric_direction") if isinstance(provenance, dict) else None
    return direction if direction in METRIC_DIRECTIONS else None


def run_to_run_variation(summary: Dict[str, Any], metric: str) -> Optional[float]:
    """``run_to_run_variation[].value`` of ``metric``: how much its mean dev score moves by
    chance between repeated evaluations of one model. Iteration 0's measured value is what later
    jobs send as ``KeyMetrics[0].RunToRunVariation``. None when the job reports none.
    """
    entries = summary.get("run_to_run_variation") if isinstance(summary, dict) else None
    for entry in entries or []:
        if isinstance(entry, dict) and entry.get("MetricName") == metric:
            value = entry.get("value")
            return value if _finite_number(value) else None
    return None


def _selection_comparison(
    arm_id: str, summary: Dict[str, Any], model: Dict[str, Optional[str]], what: str
) -> Dict[str, Any]:
    """The arm's ``splits.selection`` comparison with ``model``, which must score every slice
    row: the selection assessment requires this of the `init_from` model and the base."""
    entry = find_comparison(summary, model)
    if entry is None:
        raise ValueError(
            f"arm {arm_id!r}: its per-arm job has no comparison with {what} {model}"
            f"{_refusal(summary, model)}; send that model's selection-phase "
            "evaluation in ContextualEvaluationJobArns"
        )
    block = _split_of(entry, "selection")
    missing = block.get("missing")
    n_paired = block.get("n_paired")
    if not block or not isinstance(n_paired, int) or isinstance(n_paired, bool) or n_paired == 0:
        raise ValueError(
            f"arm {arm_id!r}: {what} {model} has no score on the selection slice; "
            "it needs a score on every slice row"
        )
    if isinstance(missing, int) and not isinstance(missing, bool) and missing > 0:
        raise ValueError(
            f"arm {arm_id!r}: {what} {model} has no score on {missing} slice row(s); "
            "it needs a score on every slice row"
        )
    return block


def selection_evidence(
    arms: Dict[str, Dict[str, Any]],
    inits: Dict[str, Dict[str, Optional[str]]],
    direction: Optional[str] = None,
) -> Dict[str, Any]:
    """The arms' sealed selection aggregates side by side, from their per-arm jobs' summaries.

    ``arms`` maps an arm id to the category summary of its per-arm GapAnalysis job (its
    selection-phase evaluation, with its `init_from` model and the base as contextual
    evaluations and the base as ``HealthCheckReferenceEvaluationJobArn``). ``inits`` maps
    every arm id to its ``init_from`` model's ``model_identity``; the base is
    each summary's ``reference_model``, which must be one model across the arms. The
    `init_from` model's and the base's comparisons are found by those identities, and each
    must score every slice row (no ``splits.selection.missing``), else the evidence is
    refused. When the `init_from` model is the base, both are the same entry.

    Pass the arms whose gated entries are valid: validity is the agent's, from those
    entries, and ``none_beats_init`` is over the arms passed. Per arm: ``selection_score``
    (``splits.selection.mean_score``), ``n``, ``vs_init`` and ``vs_base`` (``{delta, ci95,
    half_width}`` of the two comparisons' ``splits.selection``), and ``worse_than_init``
    (``vs_init.ci95`` wholly on the worse side of zero in ``direction``; null without an
    interval). ``ranking`` lists the arm ids best first in ``direction`` (an arm without a
    score last), ties by arm id. ``tie_margin`` is (max − min of every arm's
    ``splits.selection.score_range`` and each of the two comparisons'
    ``splits.selection.other_score_range``, or 1 when that range is 0) / n, n being the
    slice's rows. ``none_beats_init`` is true when every arm is worse than its ``init_from``
    model, false when one is not, and null when an arm has no interval.

    ``direction`` defaults to the summaries' ``provenance.metric_direction``, else
    ``higher_is_better``. Aggregates only: no row and no id is read.

    Raises:
        ValueError: no arm, an arm without a `init_from` model, a summary without a
            reference model or with another one than the other arms', a missing or
            incomplete comparison, or an unknown ``direction``.
    """
    if not arms:
        raise ValueError("select-evidence needs at least one arm")
    if set(inits) != set(arms):
        raise ValueError(
            f"every arm needs its `init_from` model, and only arms have one: arms "
            f"{sorted(arms)}, `init_from` models for {sorted(inits)}"
        )
    if direction is None:
        named = [metric_direction(s) for s in arms.values()]
        direction = next((d for d in named if d is not None), "higher_is_better")
    if direction not in METRIC_DIRECTIONS:
        raise ValueError(f"direction {direction!r} must be one of {list(METRIC_DIRECTIONS)}")
    base = None
    for arm_id in sorted(arms):
        reference = reference_model(arms[arm_id])
        if reference is None:
            raise ValueError(
                f"arm {arm_id!r}: its per-arm job has no health.reference.model; send "
                "the base's evaluation as HealthCheckReferenceEvaluationJobArn"
            )
        if base is not None and not same_model(reference, base):
            raise ValueError(
                f"the arms name different base models ({base} and {reference}); "
                "one selection compares every arm with one base"
            )
        base = base or reference
    out_arms: Dict[str, Any] = {}
    observed: List[float] = []
    sizes: List[int] = []
    for arm_id in sorted(arms):
        summary = arms[arm_id]
        init = model_identity(inits[arm_id], f"arm {arm_id!r} `init_from` model")
        block = _split_block(summary, "selection")
        init_block = _selection_comparison(arm_id, summary, init, "its `init_from` model")
        base_block = _selection_comparison(arm_id, summary, base, "the base")  # type: ignore[arg-type]
        n = block.get("n")
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            sizes.append(n)
        for pair in (
            block.get("score_range"),
            init_block.get("other_score_range"),
            base_block.get("other_score_range"),
        ):
            if isinstance(pair, list):
                observed.extend(v for v in pair if _finite_number(v))
        vs_init = _interval(init_block)
        score = block.get("mean_score")
        out_arms[arm_id] = {
            "selection_score": score if _finite_number(score) else None,
            "n": n,
            "vs_init": vs_init,
            "vs_base": _interval(base_block),
            "worse_than_init": _worse((vs_init or {}).get("ci95"), direction),
        }
    sign = -1 if direction == "higher_is_better" else 1
    ranking = sorted(
        out_arms,
        key=lambda a: (
            out_arms[a]["selection_score"] is None,
            sign * (out_arms[a]["selection_score"] or 0.0),
            a,
        ),
    )
    n_slice = max(sizes) if sizes else None
    scale = (max(observed) - min(observed)) if observed else 0
    worse = [arm["worse_than_init"] for arm in out_arms.values()]
    none_beats = None if any(w is None for w in worse) else all(worse)
    return {
        "direction": direction,
        "n": n_slice,
        "tie_margin": round((scale or 1) / n_slice, 6) if n_slice else None,
        "arms": out_arms,
        "ranking": ranking,
        "none_beats_init": none_beats,
    }


def validity_checks(
    summary: Dict[str, Any], trained_from: Dict[str, Optional[str]], reported: Sequence[str] = ()
) -> Dict[str, Any]:
    """The ``health.checks`` entries a candidate's validity reads, and the tripped ones.

    The service runs ``label_recall_drop_vs_init`` against every comparison model and names
    the model in each entry; the client's validity rule runs it against the ``init_from``
    model only. So this keeps every other check, and of ``label_recall_drop_vs_init`` only
    the entries whose ``model`` is ``trained_from`` (a ``model_identity``). When the
    `init_from` model is the base, its entries are ``unknown`` (``same_as_reference``):
    the check is skipped then. ``tripped`` lists ``<check>:<split>`` of each kept entry
    with ``outcome`` ``tripped``; the default bands apply, and a recipe's
    ``intended_changes`` band is the agent's to apply to ``value`` and ``other_value``.
    A check named in ``reported`` is reported, never a gate: its tripped entries are listed
    under ``reported_tripped`` instead of ``tripped`` (for example
    ``length_ratio`` on an output contract that thinks).

    Raises:
        ValueError: ``health.checks`` is not a list, a kept entry's ``outcome`` is outside
            ``CHECK_OUTCOMES``, or no ``label_recall_drop_vs_init`` entry names the
            `init_from` model (its evaluations were not sent).
    """
    model = model_identity(trained_from, "`init_from` model")
    health = summary.get("health") if isinstance(summary, dict) else None
    checks = health.get("checks") if isinstance(health, dict) else None
    if not isinstance(checks, list) or not all(isinstance(c, dict) for c in checks):
        raise ValueError("the category summary has no health.checks list")
    kept = [
        c
        for c in checks
        if c.get("check") != RECALL_VS_INIT_CHECK or same_model(c.get("model"), model)
    ]
    if not any(c.get("check") == RECALL_VS_INIT_CHECK for c in kept):
        raise ValueError(
            f"no {RECALL_VS_INIT_CHECK} entry names the `init_from` model {model}; "
            "send its evaluations in ContextualEvaluationJobArns" + _refusal(summary, model)
        )
    unexpected = sorted(
        {repr(c.get("outcome")) for c in kept if c.get("outcome") not in CHECK_OUTCOMES}
    )
    if unexpected:
        raise ValueError(
            f"health.checks has outcome(s) {', '.join(unexpected)}; expected one of "
            + ", ".join(CHECK_OUTCOMES)
        )
    reported = set(reported)  # type: ignore[assignment]
    trips = [c for c in kept if c.get("outcome") == "tripped"]
    return {
        "trained_from": model,
        "checks": kept,
        "tripped": [
            f"{c.get('check')}:{c.get('split')}" for c in trips if c.get("check") not in reported
        ],
        "reported_tripped": [
            f"{c.get('check')}:{c.get('split')}" for c in trips if c.get("check") in reported
        ],
    }


def _write_atomic(path: str, records: Sequence[Dict[str, Any]]) -> None:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=out.name + ".", suffix=".tmp", dir=str(out.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, sort_keys=True) + "\n")
        os.replace(tmp, out)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _read_id_file(path: str) -> List[str]:
    """The ids of an id-list file: one ``{row_id}`` (or ``{id}``, or a bare id) per line."""
    ids: List[str] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text:
            continue
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = text
        if isinstance(value, dict):
            value = value.get("row_id", value.get("id"))
        if value is not None:
            ids.append(str(value))
    return ids


def cmd_ids(args: argparse.Namespace) -> int:
    """Write the id file of an SDG input role."""
    if args.role.endswith("_failure") and not args.gap_rows:
        print("error: a failure role needs --gap-rows", file=sys.stderr)
        return 2
    try:
        summary = load_category_summary(args.summary)
        rows = load_gap_rows(args.gap_rows) if args.gap_rows else []
        exclude = [i for path in args.exclude_ids for i in _read_id_file(path)]
        records = role_ids(args.role, summary, rows, args.category, exclude)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _write_atomic(args.out, records)
    print(
        json.dumps(
            {
                "role": args.role,
                "split": SDG_ROLES[args.role],
                "rows": len(records),
                "out": args.out,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _arm_pairs(values: Sequence[str], what: str = "SUMMARY") -> Dict[str, str]:
    """``ID=VALUE`` pairs, each id once."""
    pairs: Dict[str, str] = {}
    for value in values:
        key, sep, path = value.partition("=")
        if not sep or not key or not path or key in pairs:
            raise ValueError(f"expected a unique ID={what} for each arm, got {value!r}")
        pairs[key] = path
    return pairs


def _model_arg(text: str, what: str) -> Dict[str, Optional[str]]:
    """A model identity given on the command line as a JSON object."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f'{what} must be a JSON object {{"ModelId": ..., "InputModelPackageArn": ...}}, '
            f"got {text!r}: {exc.msg}"
        ) from exc
    return model_identity(value, what)


def _print_result(result: Dict[str, Any], out: Optional[str]) -> None:
    text = json.dumps(result, indent=2, sort_keys=True)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + "\n", encoding="utf-8")
    print(text)


def cmd_select_evidence(args: argparse.Namespace) -> int:
    """Print (and with --out write) ``selection_evidence`` of the arms' per-arm summaries."""
    try:
        arms = {arm: load_category_summary(path) for arm, path in _arm_pairs(args.arm).items()}
        inits = {
            arm: _model_arg(text, f"--init {arm}")
            for arm, text in _arm_pairs(args.init, "MODEL").items()
        }
        result = selection_evidence(arms, inits, args.direction)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _print_result(result, args.out)
    return 0


def cmd_health_checks(args: argparse.Namespace) -> int:
    """Print (and with --out write) ``validity_checks`` of one job's summary."""
    try:
        result = validity_checks(
            load_category_summary(args.summary),
            _model_arg(args.trained_from, "--trained-from"),
            args.reported,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _print_result(result, args.out)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    sub = parser.add_subparsers(dest="command", required=True)

    ids = sub.add_parser("ids", help="write the {row_id, split} id file of an SDG input role")
    ids.add_argument(
        "--summary",
        required=True,
        help="the job's category summary (the completed entry's summary)",
    )
    ids.add_argument(
        "--gap-rows",
        help="the job's failing-rows file (the completed entry's gap_rows); "
        "needed by a failure role",
    )
    ids.add_argument("--role", required=True, choices=sorted(SDG_ROLES))
    ids.add_argument(
        "--category",
        action="append",
        default=[],
        help="a failure role's category (repeatable); leaves out the unlabeled ids",
    )
    ids.add_argument(
        "--exclude-ids",
        action="append",
        default=[],
        help="an id-list file whose ids are left out (repeatable), such as a seed repair",
    )
    ids.add_argument("--out", required=True, help="the id file to write (JSONL)")
    ids.set_defaults(func=cmd_ids)

    evidence = sub.add_parser(
        "select-evidence", help="the arms' sealed selection aggregates, ranked, with the tie margin"
    )
    evidence.add_argument(
        "--arm",
        action="append",
        required=True,
        metavar="ID=SUMMARY",
        help="an arm id and its per-arm job's category summary (repeatable)",
    )
    evidence.add_argument(
        "--init",
        action="append",
        required=True,
        metavar="ID=MODEL",
        help="an arm id and its `init_from` model as a JSON object "
        '{"ModelId": ..., "InputModelPackageArn": ...} (the model and '
        "model_package of that model's evaluation launch entry); one per arm",
    )
    evidence.add_argument(
        "--direction",
        choices=METRIC_DIRECTIONS,
        help="the metric's direction (default: the summaries' provenance.metric_direction)",
    )
    evidence.add_argument("--out", help="also write the evidence here (JSON)")
    evidence.set_defaults(func=cmd_select_evidence)

    health = sub.add_parser(
        "health-checks", help="the health checks a candidate's validity reads, and the tripped ones"
    )
    health.add_argument("--summary", required=True, help="the candidate's job's category summary")
    health.add_argument(
        "--trained-from",
        required=True,
        metavar="MODEL",
        help="the candidate's `init_from` model as a JSON object "
        '{"ModelId": ..., "InputModelPackageArn": ...}',
    )
    health.add_argument(
        "--reported",
        action="append",
        default=[],
        metavar="CHECK",
        help="a check that is reported, never a gate (repeatable): its trips are listed "
        "under reported_tripped, not tripped",
    )
    health.add_argument("--out", help="also write the result here (JSON)")
    health.set_defaults(func=cmd_health_checks)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
