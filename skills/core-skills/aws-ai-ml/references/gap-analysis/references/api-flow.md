# API Flow — Gap Analysis as a Managed Job

Gap analysis runs as a `GapAnalysis` job submitted with the SageMaker Python SDK (`DataPreparer.analyze()`). The steps and the confirmation are in `overview.md` (*Run the GapAnalysis job*); the inputs, how to gather each, and the outputs are in `references/io-contract.md`. This file maps the placeholders of `code_templates/gap_analysis_api.py` to those fields.

## Placeholders

| Placeholder | Value |
|---|---|
| `[REGION]` | The project's region |
| `[ROLE_ARN]` | The execution role the project's other jobs use. It needs read access to the evaluation outputs and write access to `[S3_OUTPUT_PATH]`. The credentials that run the template also need `sagemaker:DescribeHubContent` on `[EVALUATION_CRITERIA_ARN]`: Cell 2 reads the criteria's schema version, and a denied call stops the template before the job is submitted |
| `[JOB_NAME]` | The job name (`job_name` in `references/io-contract.md`) |
| `[EVAL_JOB_ARNS]` | *Bare literal* list of 1 or 2 evaluation job ARNs, for example `["arn:aws:sagemaker:us-west-2:111122223333:job/GenAIEvaluation/eval-1"]`. Value: `ModelEvaluationJobArns` in `references/io-contract.md` (Inputs) |
| `[CONTEXTUAL_JOB_ARNS]` | *Bare literal* list of 0 to 6 evaluation job ARNs, `[]` when there are none. Value: `ContextualEvaluationJobArns` in `references/io-contract.md` (Inputs) |
| `[HEALTH_CHECK_REFERENCE]` | An evaluation job ARN, one of `[CONTEXTUAL_JOB_ARNS]`, or `""`. Value: `HealthCheckReferenceEvaluationJobArn` in `references/io-contract.md` (Inputs) |
| `[KEY_METRIC]` | The key metric (`KeyMetrics[0].MetricName` in `references/io-contract.md`) |
| `[RUN_TO_RUN_VARIATION]` | *Bare literal* number, or `None`. Value: `KeyMetrics[0].RunToRunVariation` in `references/io-contract.md` (Inputs) |
| `[PRIOR_GAP_ANALYSIS_JOB_ARN]` | A GapAnalysis job ARN, or `""`. Value: `PriorGapAnalysisJobArns` in `references/io-contract.md` (Inputs) |
| `[EVALUATION_CRITERIA_ARN]` | The EvaluationCriteria ARN (`EvaluationCriteriaArn` in `references/io-contract.md`), ending in its `MAJOR.MINOR.PATCH` version, for example `arn:aws:sagemaker:us-west-2:111122223333:hub-content/<hub>/JsonDoc/<name>/1.0.1` |
| `[EVAL_SPLIT_COUNTS]` | *Bare literal* dict `{split: rows}`, for example `{"seed": 40, "dev": 100, "train_probe": 200, "test": 50}`, or `{}`, which skips the gate. Value: *Pre-submit split gate* in `references/io-contract.md` |
| `[S3_OUTPUT_PATH]` | `OutputDataConfig.S3OutputPath` in `references/io-contract.md` |
| `[WAIT]` | `True` to wait for the job and download its results; `False` to submit it, print its ARN, and end |
| `[ATTACH_JOB_ARN]` | `""` to submit a new job; the ARN of a launched gap-analysis job (its `launched` run-log entry) to collect that job instead of submitting one. |
| `[PROJECT_DIR]` | `<project-dir>` |
| `[RUN_LOG_WRITER_DIR]` | Absolute path of `directory-management/scripts/` |
| `[READ_GAP_OUTPUT_DIR]` | Absolute path of `gap-analysis/scripts/` |
| `[RUN_LOG_ITERATION]` | A bare integer. Value: the run-log `iteration` (*Iterations* under Inputs in `references/io-contract.md`): the client's iteration, 0 for a project's first job. It is not a request field; it names the run-log entries only, and the files are named by the job |
| `[RUN_LOG_FIELDS]` | *Bare literal* dict of the launch entry's join keys: the `launched` fields of *Run-log entries* in `references/io-contract.md` other than `arn`, for example `{"eval_entry": "e-12", "eval_entries": ["e-12"], "contextual_entries": ["e-14"], "health_check_reference_entry": None, "criteria_entry": "e-9", "chain": "main", "chain_root": None, "prior_entry": None}` |
