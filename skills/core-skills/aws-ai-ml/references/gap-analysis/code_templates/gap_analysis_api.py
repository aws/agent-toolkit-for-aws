# Cell 0 [markdown]: Gap Analysis Job via the SageMaker Python SDK
#
# Runs gap analysis as a managed `GapAnalysis` job. The service reads the analyzed model's
# completed model-evaluation jobs, classifies the failures, trends them against the prior gap
# analysis job, and gives context from the other evaluations the request lists: it sorts each
# into a repeat of the analyzed model (run-to-run variation) or a comparison model, and runs the
# health checks against the reference model. The request fields and the output files are in
# `references/io-contract.md`. This template checks the request before it is billed,
# submits the job with `DataPreparer.analyze()` (or attaches to a launched one), records
# it in the run log, waits, and downloads the contract files into the job folder
# `manifests/gap_analysis/{JOB_NAME}/`, plus the threshold derivation report when the
# service derived the key metric's threshold. It returns to the caller.
#
# Requires `sagemaker>=3.7.0` (for `set_attribution`), in an SDK and service that expose the
# GapAnalysis API (`JobCategory.GAP_ANALYSIS` and `DataPreparer.analyze()`). GapAnalysis
# publishes a single `GapAnalysis/v1_0_0` schema that the SDK fetches at run time; that schema
# carries the `KeyMetrics` objects (`{MetricName, RunToRunVariation?}`), `ContextualEvaluationJobArns`
# (`contextual_evaluation_job_arns`) and `HealthCheckReferenceEvaluationJobArn`
# (`health_check_reference_evaluation_job_arn`). The config fields are passed through to that
# schema and validated against it at submit time, not declared as static `DatasetJobConfig`
# fields. The placeholders are documented in `references/api-flow.md`.

# Cell 1: Configuration

import os
import re

REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

ROLE_ARN = "[ROLE_ARN]"            # execution role the job assumes
JOB_NAME = "[JOB_NAME]"            # job_name (references/io-contract.md)

# --- What to analyze: the request fields in references/io-contract.md (Inputs) ---
EVAL_JOB_ARNS = [EVAL_JOB_ARNS]    # ModelEvaluationJobArns: 1 or 2 evaluation jobs of the analyzed model
CONTEXTUAL_JOB_ARNS = [CONTEXTUAL_JOB_ARNS]  # ContextualEvaluationJobArns: 0-6 other evaluation jobs, or [] when nothing is compared
HEALTH_CHECK_REFERENCE = "[HEALTH_CHECK_REFERENCE]"  # HealthCheckReferenceEvaluationJobArn: one of CONTEXTUAL_JOB_ARNS (the reference model's evaluation), or ""
KEY_METRIC = "[KEY_METRIC]"        # KeyMetrics[0].MetricName
RUN_TO_RUN_VARIATION = [RUN_TO_RUN_VARIATION]  # KeyMetrics[0].RunToRunVariation: a number >= 0, or None to leave it out
PRIOR_GAP_ANALYSIS_JOB_ARN = "[PRIOR_GAP_ANALYSIS_JOB_ARN]"  # the PriorGapAnalysisJobArns entry (references/api-flow.md), or ""
EVALUATION_CRITERIA_ARN = "[EVALUATION_CRITERIA_ARN]"  # EvaluationCriteriaArn: version-qualified; schema version 0.1.0
EVAL_SPLIT_COUNTS = [EVAL_SPLIT_COUNTS]  # {split: rows} of the evaluated file (references/io-contract.md, Pre-submit split gate)

# --- Where the results go ---
S3_OUTPUT_PATH = "[S3_OUTPUT_PATH]"  # s3://bucket/prefix/

# --- Submit or collect ---
WAIT = [WAIT]                        # True: wait, download and validate the results. False: submit, print the ARN, and end
ATTACH_JOB_ARN = "[ATTACH_JOB_ARN]"  # "" to submit a new job; a launched GapAnalysis job's ARN to collect it instead

# --- Run log ---
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
READ_GAP_OUTPUT_DIR = "[READ_GAP_OUTPUT_DIR]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
RUN_LOG_STEP = "gap-analysis"
RUN_LOG_FIELDS = [RUN_LOG_FIELDS]  # the launch entry's join keys (references/io-contract.md, Run-log entries)

# Cell 2: Check the inputs

import sys

sys.path.insert(0, RUN_LOG_WRITER_DIR)
sys.path.insert(0, READ_GAP_OUTPUT_DIR)
from run_log import record_job
from read_gap_output import (load_category_summary, load_derivation_report, load_gap_rows,
                             load_pass_labels, load_pass_samples, require_submittable,
                             require_supported_criteria_version, require_valid_request)

from sagemaker.core import Attribution, set_attribution
from sagemaker.ai_registry import DataPreparer, DatasetJobConfig, JobCategory

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

if not hasattr(JobCategory, "GAP_ANALYSIS") or not hasattr(DataPreparer, "analyze"):
    raise RuntimeError(
        "This SDK has no JobCategory.GAP_ANALYSIS / DataPreparer.analyze. Install an "
        "SDK that exposes the GapAnalysis API to run gap analysis."
    )
# The GapAnalysis request fields (the KeyMetrics objects, ContextualEvaluationJobArns and
# HealthCheckReferenceEvaluationJobArn) are carried in the GapAnalysis/v1_0_0 Hub schema the
# SDK fetches at run time, not declared as static DatasetJobConfig fields: DatasetJobConfig
# takes them as extra kwargs and validates them against that schema at submit time. So there
# is nothing to introspect here; an SDK whose schema predates these fields fails at analyze()
# with a schema-validation error naming the field.

_ARN = r"^arn:aws[a-z-]*:sagemaker:[a-z0-9-]{9,16}:[0-9]{12}:job/%s/[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?$"
if not isinstance(EVAL_JOB_ARNS, list) or not 1 <= len(EVAL_JOB_ARNS) <= 2:
    raise ValueError("EVAL_JOB_ARNS must list 1 or 2 evaluation job ARNs, got %r" % (EVAL_JOB_ARNS,))
if not isinstance(CONTEXTUAL_JOB_ARNS, list):
    raise ValueError("CONTEXTUAL_JOB_ARNS must be a list, got %r" % (CONTEXTUAL_JOB_ARNS,))
# Every analyzed and contextual ARN names a GenAIEvaluation job.
for _arn in EVAL_JOB_ARNS + CONTEXTUAL_JOB_ARNS:
    if not isinstance(_arn, str) or not re.match(_ARN % "GenAIEvaluation", _arn):
        raise ValueError("every evaluation job ARN must be a GenAIEvaluation job ARN, got %r" % (_arn,))
if PRIOR_GAP_ANALYSIS_JOB_ARN and not re.match(_ARN % "GapAnalysis", PRIOR_GAP_ANALYSIS_JOB_ARN):
    raise ValueError(
        "PRIOR_GAP_ANALYSIS_JOB_ARN must be a GapAnalysis job ARN, got %r"
        % PRIOR_GAP_ANALYSIS_JOB_ARN
    )
if not re.match(
        r"^arn:aws[a-z-]*:sagemaker:[a-z0-9-]{9,16}:[0-9]{12}:hub-content/[^/]+/JsonDoc/[^/]+/[0-9]+\.[0-9]+\.[0-9]+$",
        EVALUATION_CRITERIA_ARN):
    raise ValueError(
        "EVALUATION_CRITERIA_ARN must be a JsonDoc hub-content ARN ending in a MAJOR.MINOR.PATCH "
        "version, got %r" % EVALUATION_CRITERIA_ARN
    )
if not KEY_METRIC.strip():
    raise ValueError("KEY_METRIC is empty; set it to the run's key metric (from KeyMetrics)")
if ATTACH_JOB_ARN and not re.match(_ARN % "GapAnalysis", ATTACH_JOB_ARN):
    raise ValueError("ATTACH_JOB_ARN must be a GapAnalysis job ARN, got %r" % ATTACH_JOB_ARN)


def _metric_slug(metric):
    # The service's filename rule: strip, then each char outside [A-Za-z0-9._-] -> "-".
    if not isinstance(metric, str) or not metric.strip():
        raise ValueError("metric name must be a non-empty string, got %r" % (metric,))
    slug = re.sub(r"[^A-Za-z0-9._-]", "-", metric.strip())
    if not slug.strip("-."):
        raise ValueError("metric name %r has no filename-safe characters" % (metric,))
    return slug


# Checked before submitting, so a metric name that cannot name the output files
# stops here instead of after a billed job.
_slug = _metric_slug(KEY_METRIC)

if not ATTACH_JOB_ARN:
    # These checks run before Cell 3, so a job the service would reject is never billed
    # (references/io-contract.md, Inputs, Pre-submit split gate and Criteria source).
    require_valid_request(EVAL_JOB_ARNS, CONTEXTUAL_JOB_ARNS, HEALTH_CHECK_REFERENCE, RUN_TO_RUN_VARIATION)
    if EVAL_SPLIT_COUNTS:  # {} when no entry records them: the service checks
        require_submittable(EVAL_SPLIT_COUNTS)
    from sagemaker.ai_registry.air_hub import AIRHub

    # The criteria's schema version (JsonContent SchemaVersion, else DocumentSchemaVersion) must be 0.1.0; the caller's credentials need
    # sagemaker:DescribeHubContent on it (references/api-flow.md).
    _hub, _name, _version = re.match(
        r".*:hub-content/([^/]+)/JsonDoc/([^/]+)/([^/]+)$", EVALUATION_CRITERIA_ARN).groups()
    try:
        _criteria = AIRHub.describe_hub_content("JsonDoc", _name, hub_content_version=_version, hub_name=_hub)
    except Exception as exc:
        raise ValueError("cannot describe EvaluationCriteria %s: %s" % (EVALUATION_CRITERIA_ARN, exc)) from exc
    require_supported_criteria_version(_criteria, EVALUATION_CRITERIA_ARN)

# Cell 3: Submit the job, or attach to a launched one

if ATTACH_JOB_ARN:
    # The job's launched entry was written when it was submitted; attach without
    # blocking so Cell 4 records the result on every terminal state.
    JOB = DataPreparer.attach(ATTACH_JOB_ARN, wait=False)
    print("Attached to gap analysis job:", JOB.job_arn)
else:
    key_metric = {"MetricName": KEY_METRIC}
    if RUN_TO_RUN_VARIATION is not None:
        key_metric["RunToRunVariation"] = RUN_TO_RUN_VARIATION
    config_kwargs = {
        "job_category": JobCategory.GAP_ANALYSIS,
        "model_evaluation_job_arns": EVAL_JOB_ARNS,
        "key_metrics": [key_metric],
        "evaluation_criteria_arn": EVALUATION_CRITERIA_ARN,
        "output_data_config": {"S3OutputPath": S3_OUTPUT_PATH},
    }
    if PRIOR_GAP_ANALYSIS_JOB_ARN:
        config_kwargs["prior_gap_analysis_job_arns"] = [PRIOR_GAP_ANALYSIS_JOB_ARN]
    if CONTEXTUAL_JOB_ARNS:
        config_kwargs["contextual_evaluation_job_arns"] = CONTEXTUAL_JOB_ARNS
    # Blank or whitespace-only means "not set", as in require_valid_request().
    if HEALTH_CHECK_REFERENCE.strip():
        config_kwargs["health_check_reference_evaluation_job_arn"] = HEALTH_CHECK_REFERENCE.strip()

    preparer = DataPreparer(role=ROLE_ARN)
    JOB = preparer.analyze(DatasetJobConfig(**config_kwargs), job_name=JOB_NAME, wait=False)
    # The job is billed and running from here on: print its ARN before anything else can fail,
    # so a failed run-log write never leaves a running job nobody can attach to.
    print("Gap analysis job submitted:", JOB.job_arn)
    try:
        record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
                   status="launched", arn=JOB.job_arn, **RUN_LOG_FIELDS)
    except BaseException:
        print("The job is running but its launched entry was not written. Do not submit again: "
              "write the launched entry for", JOB.job_arn, "then collect it with ATTACH_JOB_ARN.")
        raise

# Cell 4: Wait for completion

if not WAIT:
    # Collect later by running this template with WAIT = True and ATTACH_JOB_ARN set.
    print("Not waiting. Collect later with ATTACH_JOB_ARN:", JOB.job_arn)
    raise SystemExit(0)

# wait() polls DescribeJob until the job is terminal; it does not raise on a
# terminal state other than Completed, so the status is checked here. When wait()
# itself raises (an SDK error, a timeout, an interrupt), the job's outcome is not known:
# no result entry is written, its launched entry stays pending, and the job is collected
# later with ATTACH_JOB_ARN.
try:
    JOB.wait()
except BaseException:
    print("The wait ended before the job did. Collect it later with ATTACH_JOB_ARN:", JOB.job_arn)
    raise
if JOB.job_status != "Completed":
    record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
               status="stopped" if JOB.job_status == "Stopped" else "failed",
               arn=JOB.job_arn, failure_reason=getattr(JOB, "failure_reason", None))
    raise RuntimeError("%s ended %s: %s" % (JOB.job_name, JOB.job_status,
                                            getattr(JOB, "failure_reason", None)))
print("Gap analysis job completed")

# Cell 5: Download the contract files

import json
from pathlib import Path

from sagemaker.core.s3 import S3Downloader


def _read_s3(uri):
    return S3Downloader.read_bytes(uri)


job_dir = Path(PROJECT_DIR) / "manifests" / "gap_analysis" / JOB.job_name
report_path = None
derivation_path = None
pass_labels_path = None
pass_samples_path = None
metadata_uri = None
try:
    # The job's index is the metadata.json that DescribeJob names as MetadataS3Uri in the
    # job's document; it sits in the job's result folder. Reports holds one entry per key
    # metric; an empty or missing URI means the file was not written.
    job_doc = json.loads(JOB.job_config_document or "{}")
    metadata_uri = job_doc.get("MetadataS3Uri")
    if not metadata_uri:
        raise RuntimeError("Completed job %s has no MetadataS3Uri" % JOB.job_name)
    metadata = json.loads(_read_s3(metadata_uri))
    # The service echoes the criteria it read; a different one means the outputs are not
    # this request's.
    if metadata.get("EvaluationCriteriaArn") != EVALUATION_CRITERIA_ARN:
        raise RuntimeError("metadata.json at %s echoes EvaluationCriteriaArn %r, not %r"
                           % (metadata_uri, metadata.get("EvaluationCriteriaArn"), EVALUATION_CRITERIA_ARN))
    entries = metadata.get("Reports") or []
    matches = [e for e in entries if isinstance(e, dict) and e.get("MetricName") == KEY_METRIC]
    if len(matches) != 1:
        raise RuntimeError("metadata.json at %s has %d Reports entries for %r; expected one"
                           % (metadata_uri, len(matches), KEY_METRIC))
    reports = matches[0]
    for name in ("GapAnalysisReportS3Uri", "GapRowsS3Uri"):
        if not reports.get(name):
            raise RuntimeError("metadata.json at %s has no %s for %r" % (metadata_uri, name, KEY_METRIC))

    # Only the Reports entries are downloaded (references/io-contract.md, Outputs).
    # Each file keeps the service's name (the basename of its URI) in this job's own
    # folder, so another job's files are never overwritten.
    job_dir.mkdir(parents=True, exist_ok=True)

    def _download(uri):
        path = job_dir / uri.rsplit("/", 1)[-1]
        path.write_bytes(_read_s3(uri))
        return path

    summary_path = _download(reports["GapAnalysisReportS3Uri"])
    rows_path = _download(reports["GapRowsS3Uri"])

    # The formatted report is optional: download it when the service returns one.
    if reports.get("GapAnalysisProfileS3Uri"):
        report_path = _download(reports["GapAnalysisProfileS3Uri"])

    # The near-threshold passes with the judge's verdict; optional for readers.
    if reports.get("GapPassLabelsS3Uri"):
        pass_labels_path = _download(reports["GapPassLabelsS3Uri"])

    # A bounded sample of the passing seed and train_probe rows; optional for readers.
    if reports.get("GapPassSamplesS3Uri"):
        pass_samples_path = _download(reports["GapPassSamplesS3Uri"])

    # Set only when the service derived the key metric's threshold (the base's own job,
    # no threshold on the EvaluationCriteria); the user then approves or tunes it.
    if reports.get("ThresholdDerivationReportS3Uri"):
        derivation_path = _download(reports["ThresholdDerivationReportS3Uri"])

    # The loaders raise on a missing required field, so a report the service wrote
    # in another shape stops here instead of reaching the caller.
    summary = load_category_summary(str(summary_path))
    load_gap_rows(str(rows_path))
    if pass_labels_path:
        load_pass_labels(str(pass_labels_path))
    if pass_samples_path:
        load_pass_samples(str(pass_samples_path))
    if derivation_path:
        load_derivation_report(str(derivation_path))
except Exception as exc:
    # The job completed but its results cannot be used; the result entry records why.
    record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
               status="failed", arn=JOB.job_arn, failure_reason=str(exc),
               metadata_s3_uri=metadata_uri)
    raise

# Optional token_usage_report.json in metadata.json's folder (not in Reports); never fails the collection.
token_usage_path = None
token_usage_uri = metadata_uri.rsplit("/", 1)[0] + "/token_usage_report.json"
try:
    token_usage_path = _download(token_usage_uri)
    _token_usage = json.loads(token_usage_path.read_text())
    if not isinstance(_token_usage, dict) or not isinstance(_token_usage.get("aggregate"), dict):
        raise ValueError("no aggregate block")
except Exception as exc:
    if token_usage_path is not None:
        token_usage_path.unlink(missing_ok=True)
        token_usage_path = None
    # A missing key answers 404 (NoSuchKey): the job wrote no report. Anything else, a 403
    # included (a missing key without s3:ListBucket, or a real permission error), is not
    # known to be a missing report, so say only that none was read.
    if not any(code in str(exc) for code in ("NoSuchKey", "404")):
        print("No token usage report read for this job")

# The entry names the downloaded files; readers take the summary's values from `summary`.
completed_fields = {
    "metadata_s3_uri": metadata_uri,
    "summary": str(summary_path),
    "gap_rows": str(rows_path),
    "pass_labels": str(pass_labels_path) if pass_labels_path else None,
    "pass_samples": str(pass_samples_path) if pass_samples_path else None,
    "report": str(report_path) if report_path else None,
    "threshold_derivation_report": str(derivation_path) if derivation_path else None,
    "token_usage_report": str(token_usage_path) if token_usage_path else None,
}
record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status="completed",
           arn=JOB.job_arn, **{k: v for k, v in completed_fields.items() if v is not None})
print("Category summary:", summary_path)
print("Failing rows:", rows_path)
# A refused contextual evaluation is left out of the analysis; the job still completes.
for _entry in summary.get("contextual_evaluations") or []:
    if isinstance(_entry, dict) and _entry.get("treated_as") == "refused":
        print("Contextual evaluation refused (%s): %s %s"
              % (_entry.get("reason"), _entry.get("evaluation_job_arn"), _entry.get("detail") or ""))
if pass_labels_path:
    print("Pass labels:", pass_labels_path)
if pass_samples_path:
    print("Pass samples:", pass_samples_path)
if report_path:
    print("Report:", report_path)
if derivation_path:
    print("Threshold derivation report (approve or tune it):", derivation_path)
if token_usage_path:
    print("Token usage report:", token_usage_path)
