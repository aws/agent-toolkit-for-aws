# IO Contract — Gap Analysis

What `gap-analysis` sends in the `GapAnalysis` request, how to gather each value, the checks it runs before submission, what it downloads and records, and how the client uses the outputs. This file is the only source for those facts; other skills name the handoff and link here. The field-level shapes of the downloaded files are in `references/api-output-schema.md`.

Inputs are job ARNs, a criteria ARN and an output location, not local files — the service reads the referenced jobs directly. The client never reads, downloads or iterates an evaluation's output rows: the managed jobs process the datasets, and the client reads their references (ids, ARNs, S3 URIs), metadata (summaries, manifests, run-log entries) and the bounded samples they return.

## Inputs

The skill submits a `GapAnalysis` job against the `GapAnalysis/v1_0_0` schema; the SDK fetches that schema at run time and validates the request fields (the `KeyMetrics` objects, `ContextualEvaluationJobArns` and `HealthCheckReferenceEvaluationJobArn`) against it at submit time (*Prerequisites* in `overview.md`). An evaluation or criteria with a run-log entry is sent as that entry's `arn` (the launch entry's join keys, *Run-log entries* below, name those entries); *Use on an evaluated model* in `overview.md` says where each value comes from.

| Input | Required | Cardinality | What it holds | How to gather it |
|---|---|---|---|---|
| `ModelEvaluationJobArns` | yes | 1–2 | The completed `GenAIEvaluation` jobs of the analyzed model whose per-row results are analyzed: one job, or two of the same model, with the same settings and disjoint row ids. Every row carries its split (`seed`, `dev`, `train_probe`, `test` or `selection`), or none does and the service reads them as one `dev` set; *What is sent* lists what the service does with each | The evaluation of the model the user, or the calling plan step, wants diagnosed |
| `EvaluationCriteriaArn` | yes | 1 | The versioned EvaluationCriteria whose per-sample pass condition on the key metric holds the threshold (*Threshold*, below). Its schema version must be 0.1.0; Cell 2 checks it before submission | *Criteria source*, below. Always version-qualified: `arn:aws:sagemaker:<region>:<account>:hub-content/<hub>/JsonDoc/<name>/<MAJOR.MINOR.PATCH>`; the service reads the criteria at that version |
| `KeyMetrics` | yes | 1 | A list with exactly one object `{MetricName, RunToRunVariation?}`. `MetricName` is the metric to analyze; it must match a metric name in the eval results and carries no threshold. `RunToRunVariation` (optional, a number of 0 or more, in the metric's units) is the run-to-run variation (*Run-to-run variation* in `references/api-output-schema.md`); the service uses it in every dev noise band, and not on a job without dev rows | `MetricName`: the metric the user names. `RunToRunVariation`: the value the chain's first job measured from a repeat of the analyzed model's evaluation, once its summary holds one (*Noise band and MDE (R-8)*, below); left out on the job that measures it, and when no earlier job measured one |
| `ContextualEvaluationJobArns` | no | 0–6 | Other completed `GenAIEvaluation` jobs that give the analysis context: repeat evaluations of the analyzed model, and evaluations of other models to compare with. None may also be in `ModelEvaluationJobArns`. The request does not say what each one is: the service reads each job's configuration and sorts it (*Contextual evaluations*, below). They feed the summary's `comparisons`, `repeats`, `run_to_run_variation`, `health` and `contextual_evaluations` | The evaluations the user, or the calling plan step, wants compared with: another model's evaluation of the same file under the same criteria, or a repeat of the analyzed model's. Omit when there is nothing to compare with |
| `HealthCheckReferenceEvaluationJobArn` | no | 0–1 | One of the `ContextualEvaluationJobArns`: the ARN of one evaluation job of the reference model, a model known to be healthy (usually the base). The service reads the model from that job; the health checks compare the analyzed model with that model, using every contextual evaluation of it. Without it, the checks against a healthy model are `unknown`; the budget gate always runs | The evaluation of the model the user, or the calling plan step, names as healthy (usually the base), when it is among the contextual evaluations. Omit on the base's own job and when no contextual evaluation is of another model |
| `PriorGapAnalysisJobArns` | no | 0–1 | The prior job, the baseline for trends, each row's `diff_class` and the comparison with the prior job's model (the `comparisons` entry with `source` `prior`). The prior must be a 1.x job (its `metadata.json` `SchemaVersion` is 1.x). Nothing about the noise band is carried from it | The latest `completed` job of the project's main chain when the user, or the calling plan step, wants trends against it (*Chains*, below). Omit for a chain's first job |
| `OutputDataConfig` | yes | 1 | `S3OutputPath` (`s3://<bucket>/<prefix>/`) for the output artifacts | `S3OutputPath` under the project's S3 output location |
| `MlflowConfig` | no | 0–1 | A SageMaker-managed MLflow logging target | Not sent by the template |
| Job name (`job_name` of `DataPreparer.analyze()`) | yes | 1 | The job's name: unique in the account and region, matching `^[a-zA-Z0-9](-*[a-zA-Z0-9])*$`. A failed job's name cannot be reused | Chosen by the agent, e.g. `<project>-gap-iter-<N>`, with a suffix for a rerun at the same iteration. The name is the client's own and carries the client's iteration; the service never reads it |

**Threshold.** The key metric's per-sample pass condition is the criteria's one `PerSamplePassConditions` entry on the key metric (0.1.0 criteria): a single comparison such as `squad_f1 >= 0.05`, with `>`, `>=`, `<` or `<=`. It is a success condition: a row passes when it holds and fails when it does not, so its operator also says which way the metric improves. An aggregate bar over the dataset (a mean, a pass rate) is not a per-sample condition and is not used. The service reads it from the criteria named by `EvaluationCriteriaArn`, and reads the metric's definition and `Direction` from the Evaluator the criteria references. There is no threshold request field. When the criteria has no per-sample pass condition for the metric, *Criteria source* says which job the service derives one for (Case A2) and which jobs fail; a derived threshold comes with the derivation report, and `references/threshold-approval-workflow.md` has the user approve or tune it and registers it.

**Iterations.** The service's output carries no iteration number, and its file names don't either. The client numbers its iterations in the run log (each entry's `iteration`) and finds each output file only through the job's `metadata.json` `Reports` (*Outputs*). The one exception is the token usage report, a separate file in the same folder as `metadata.json` that `Reports` does not list (*Token usage report*).

### Contextual evaluations

The client lists the other evaluations a job needs in `ContextualEvaluationJobArns` and does not say what each one is. The service reads each job's configuration (its model, decoding settings, dataset and criteria) and sorts it:

- **Repeat**: the analyzed model again, with the same settings, holding every dev row of the analyzed jobs (a dev-only dataset is fine). Its dev change against the analyzed rows is run-to-run variation (`repeats`, `run_to_run_variation`).
- **Comparison**: another model. All the contextual evaluations of one model make one comparison model, one `comparisons` entry.
- **Refused**: left out, with the reason in `contextual_evaluations` (for example another criteria entity, a different judge model when both jobs name one, the analyzed model with other settings, rows shared with another evaluation of the same model, or a comparison model that holds some, but not all, of the analyzed model's selection rows). The job continues without it. A refused `HealthCheckReferenceEvaluationJobArn` fails the job.

The service does not know which model is the base, the `init_from` model or the prior job's model; the client does. It finds each model's output by its **model identity** `{ModelId, InputModelPackageArn}`: the `[MODEL_ID]` and `[INPUT_MODEL_PACKAGE_ARN]` its evaluation was submitted with, the `MODEL_ID` and `INPUT_MODEL_PACKAGE_ARN` constants of that evaluation's filled script under `<project-dir>/scripts/` (`model-evaluation/code_templates/genai_evaluation_sdk.py`; `InputModelPackageArn` is null for a model that is not a model package). So the client keeps these rules:

- Use one form of each model's id, and one set of settings per model, in every evaluation of a run: the decoding settings (`InferenceParams`), `EvaluationCandidate.RagConfiguration` and the judge model. The service compares them exactly as stored.
- One model's evaluations in a request hold disjoint row ids.
- Send repeats only on the job that starts a main chain (*Chains*), with or without comparison models. Later jobs send its measured value instead, so the repeats' rows are read once.
- Send the `init_from` model's evaluations even when that model is the prior job's model: the prior's entry (`source` `prior`) is kept apart from the contextual one, and the per-label recall check runs on contextual comparison models only.

**Pre-submit request check.** Cell 2 runs `require_valid_request()` from `scripts/read_gap_output.py` before submission: at most 6 distinct contextual ARNs (the request schema's limit, which the SDK checks again at submit), none of them an analyzed ARN; analyzed ARNs that are distinct; a `HealthCheckReferenceEvaluationJobArn` that is one of the contextual ARNs; a `RunToRunVariation` that is a finite number of 0 or more. A violation raises `ValueError`, and nothing is submitted.

**Which ARNs each kind of job sends.** "The repeats" are repeats of the analyzed model's evaluation: unseeded re-runs on the same file with the same settings. "The first job's value" is `run_to_run_variation[].value` of the key metric in the summary of the chain's newest `completed` job that measured it (`run_to_run_variation()` in `scripts/read_gap_output.py`); `None` when none did.

| Job | `ModelEvaluationJobArns` | `ContextualEvaluationJobArns` | `HealthCheckReferenceEvaluationJobArn` | `RunToRunVariation` | Prior |
|---|---|---|---|---|---|
| the chain's first job | [the analyzed evaluation] | the repeats, when the user measures the run-to-run variation | — | — (measured from the repeats) | — |
| a comparison job | [the analyzed evaluation] | the other models' evaluations of the same file under the same criteria (*Use on an evaluated model*, step 3, in `overview.md`); on the chain's first job, also the repeats when the user measures the run-to-run variation | the one the user names as healthy, usually the base | on the chain's first job with repeats, — (measured from the repeats); else the first job's value, or `None` when none | the chain's latest `completed` job, when the user wants trends |
| a later job on a new evaluation | [the new evaluation] | as a comparison job, when it compares | as a comparison job | the first job's value | the chain's latest `completed` job, when the user wants trends |

- When the `init_from` model is the reference model, list its evaluation once. Its `label_recall_drop_vs_init` entry is then `unknown` (`same_as_reference`): the check is skipped.
- The service refuses the later of two evaluations of one model that share ids (`shares_rows`).
- When the analyzed jobs hold `selection` rows, the reference model's evaluations must hold every one of them, or the job fails; a comparison model that holds some but not all of them is refused (`selection_rows_not_covered`).
- Threshold case (*Criteria source*): a job with no prior and only repeats is Case A1 or A2; a job with a comparison model and no prior is Case A3; a job with a prior is Case B or C.

## Criteria source

The per-sample pass condition is set once, on the dev rows of the analyzed model's job with no contextual evaluation of another model (the base model's own job). Only that job may have the service derive it; every other job must name a criteria version that already holds it. The service applies exactly one case, checked in this order: whether a prior job is passed (then the prior summary's `provenance.threshold_source` picks B or C, whatever the contextual evaluations are), else whether the request has a contextual evaluation of another model (A3), else A1 or A2 by whether the criteria holds a threshold. Repeats of the analyzed model do not count as another model.

| Case | When | `EvaluationCriteriaArn` to send |
|---|---|---|
| **A1 / A2** | No prior, no contextual evaluation of another model: the chain's first job, its rerun after a tune, or a job that compares with no other model | The criteria the evaluation ran with; on a rerun after a tune, the new version (the approval's `criteria_entry`): the service uses its threshold (A1), or derives one when it has none (A2; deriving needs dev rows, and without them the job fails, asking for a criteria version that holds the threshold) |
| **A3** | No prior, a contextual evaluation of another model: a job that compares with another model | The criteria the `criteria_entry` of the latest `derive-thresholds` `approval` names, which carries the approved threshold, or the criteria the evaluations ran with when it already held the threshold. The service never derives here: without a per-sample pass condition in that version the job fails, and the message asks for the version that holds one |
| **B** | The prior's threshold was derived (the prior summary's `provenance.threshold_source` `derived`) | The version registered with the approved threshold: the criteria the latest `derive-thresholds` `approval` names as `criteria_entry`. Only the version differs from the prior's. The service's control plane checks that (same criteria name, another version); the analysis inside the job does not compare the two ARNs. Without a per-sample pass condition in it, the job fails |
| **C** | The prior's threshold came from the criteria (the prior summary's `provenance.threshold_source` `evaluation_criteria`) | The prior job's `EvaluationCriteriaArn`, unchanged (same criteria, same version). Any other ARN fails the job |

Each contextual evaluation must have run the same criteria entity (hub and name, at any version) as the analyzed job; the service refuses it otherwise. When both jobs name a judge model and the two differ, the service refuses it (`different_judge_model`); when either job leaves the judge to the criteria, the judges are not compared. Another version of the same criteria is fine: the base is evaluated before its threshold is registered as a new version.

**Criteria schema check.** Before submission, Cell 2 calls DescribeHubContent on the ARN's hub, name and version (`HubContentType` `JsonDoc`) and runs `require_supported_criteria_version()` from `scripts/read_gap_output.py` on the response. The criteria's schema version is its `JsonContent` `SchemaVersion` (a 0.1.0 criteria carries `"SchemaVersion": "0.1.0"`), else the response's `DocumentSchemaVersion`. Any version other than 0.1.0, or none, raises `ValueError` saying this client sends 0.1.0 only, and nothing is submitted; so does a failed describe call.

## Pre-submit split gate

The service rejects every row whose split is not `seed`, `dev`, `train_probe`, `test` or `selection` (*What is sent*). It reads a job none of whose rows has a split as one `dev` set, and fails a job that mixes rows with and without a split. When the client knows the split counts, the gate refuses an invalid request before it is billed.

- **Where a row's split is read.** The service takes the first present of the row's `split`, its `metadata.split`, and the `row_split` of its gold payload (`response`, when it is a JSON object or a string that decodes to one). A null or blank value is absent. A present value that is not a string, or two present values that differ, fails the job.

- **Input (`[EVAL_SPLIT_COUNTS]`).** `{split: rows}` summed over the files the `ModelEvaluationJobArns` jobs scored, as the run log records them: metadata the client wrote when it built the files; no evaluation output is read. It is the `splits` of the evaluated file's `tag-eval-splits` `artifact` entry (*Use on an evaluated model*, step 2, in `overview.md`): list them with `directory-management/scripts/run_log.py list --project-dir <project-dir> --kind artifact --step tag-eval-splits` and take the one whose `s3_uri` is the file the evaluation scored (the `DATASET` value of that evaluation's script under `<project-dir>/scripts/`), when there is one; else `{}`, which skips the gate and leaves the check to the service when the job runs. Never count the rows on the client to fill it.
- **Check.** `check_submittable()` in `scripts/read_gap_output.py` returns every violation: a split count that is not a non-negative integer, a split with rows other than `seed`, `dev`, `train_probe`, `test` or `selection`, or a file with no `seed`, `dev`, `train_probe` or `selection` row. `require_submittable()` raises them as one `ValueError`.
- **On refusal.** Cell 2 raises before Cell 3, so no job is submitted and no `gap-analysis` `job` entry is written. The calling step fixes the input and submits again.

## Chains

- Every launch entry carries `chain` (`main`), `chain_root` (null for a chain's first job, else the `id` of that first job's launch entry) and `prior_entry` (the `id` of the prior job's `completed` entry, or null).
- **Main chain:** the project's jobs form one main chain, and every job's `chain` is `main`. Its first job has no prior; a later job on a new evaluation of the same file and criteria names the latest `completed` `gap-analysis` `job` entry of the chain as its prior when the user wants trends against it. A job with no contextual evaluation of another model is Case A1 or A2; a job that compares with another model is Case A3, so it names the version that holds the approved threshold, which the chain's first job derived or the criteria held.
- A threshold revision the user approves also starts a new main chain: its first job is sent with no prior and the revised criteria version, so the service applies the revised threshold. It sends the previous chain's measured value (`run_to_run_variation()`) as `RunToRunVariation` rather than the repeats, so their rows are not read again. A chained job could not change it: Case C requires the prior job's criteria version.
- A re-evaluation of the analyzed model on another file or with other settings starts a new main chain: Case A1 or A2, no prior. Later jobs chain to it. It sends the repeats that ran with it, on the same file and settings, and its measured `run_to_run_variation` becomes the first job's value. Repeats from before the re-evaluation ran on another file or with other settings, so the service refuses them (`different_settings`, or `dev_rows_not_covered`).
- Repeats are not jobs of their own. They are contextual evaluations of the job that starts a main chain, and each such job has its own repeats. That job measures `run_to_run_variation`, its summary holds it, and every later job with dev rows sends it as `KeyMetrics[0].RunToRunVariation`, so the repeats' rows are read once (*Noise band and MDE (R-8)*).

## What is sent

- **Splits.** The service analyzes `seed`, `dev` and `train_probe` rows, each as its own split, reports `test` rows only in the `test` block and `excluded.test`, and seals `selection` rows: it scores and pairs them and returns their aggregates only (`splits.selection`, `comparisons[].splits.selection`, the selection health and budget-gate numbers), never their content or ids (*Sealed selection split* in `references/api-output-schema.md`).
- **train_probe.** It is analyzed like seed: pass/fail against the same threshold, its own judge-label cap (*Labeling Method* in `references/taxonomy.md`), and its lines in the failing-rows, pass-label and pass-sample files. It never enters the dev-only `overall_comparison`, the threshold derivation, the combined `gap_taxonomy` or `diff_counts` (*train_probe* in `references/api-output-schema.md`). Its prior is the prior job's train_probe split, used only when the prior summary has a `splits.train_probe` block. Without one, train_probe is treated as in a chain's first job: every failure is `persistent`, every pass `maintained`, every trend `new`, and no row is regressed against the prior.
- **Ids.** Each row's id is the run's row id in the evaluation file. Ids must be unique across splits, and two evaluations of one model in a request (the analyzed jobs, or one comparison model's) never share an id; the service fails a job whose analyzed jobs share one, and refuses the later contextual evaluation that does.
- **Clusters.** A selection row's `context_group` is read by the service, which then resamples whole groups in that split's intervals.
- **No local files.** The request names jobs and the criteria; no rows, labels or thresholds are uploaded.

## Outputs

The job writes its results under `OutputDataConfig.S3OutputPath`, with an index, `metadata.json`, in the job's result folder. DescribeJob names it as `MetadataS3Uri` in the job's document (`JobConfigDocument`). Its `Reports` is a list with one entry per key metric: `MetricName` and the URIs below; an empty or missing URI means that file was not written. `metadata.json` (`SchemaVersion` 1.x) also echoes the request's `EvaluationCriteriaArn`, `KeyMetrics` objects, `ContextualEvaluationJobArns` and `HealthCheckReferenceEvaluationJobArn`; when the criteria echo differs from the ARN sent, Cell 5 records a `failed` entry and raises. `code_templates/gap_analysis_api.py` reads the entry whose `MetricName` is the key metric and downloads its files (*Local file names*). `{metric-name}` is the key metric made filename-safe.

| Report key | File | What it holds | Read by |
|---|---|---|---|
| `GapAnalysisReportS3Uri` | `gap_analysis_{metric-name}.json` (category summary) | The seed + dev failures counted by category, with severity and trend; the per-split blocks (train_probe's too, when the job has train_probe rows) with every passing seed and train_probe id (`passing_ids`) and each split's score spread and the dev MDE; the pass-verdict counts and the labeling plan; the dev scores; the sealed `selection` aggregates; the report-only `test` block; the paired `comparisons` with the prior job's model and each comparison model, with the dev noise band; the `run_to_run_variation` and the `repeats` it was measured from; how each contextual evaluation was treated (`contextual_evaluations`); and the output `health` and budget gate | the analysis, `next-step-recommender`, and the helpers of *How the client uses the outputs* |
| `GapRowsS3Uri` | `gap_rows_{metric-name}.jsonl` (failing-rows file) | Every failing seed, dev or train_probe row the service's judge labeled, with its category, `diff_class`, the models it regressed against (`regressed_against`), `truncated_class`, prompt, prediction and gold | failing ids and categories (`scripts/read_gap_output.py ids`); exemplars, scorer inspection and health causes |
| `GapPassLabelsS3Uri` | `gap_pass_labels_{metric-name}.jsonl` (pass-label file) | One line per near-threshold seed, dev or train_probe pass with the judge's verdict. Optional for readers; empty when there is no near-threshold pass (always for a binary score) | pass verdicts and scorer false positives |
| `GapPassSamplesS3Uri` | `gap_pass_samples_{metric-name}.jsonl` (pass-sample file) | A bounded sample of passing rows per split (its size: *Pass-sample file* in `references/api-output-schema.md`), seed and train_probe only, with each row's prompt, prediction, answer and gold; `scorer_false_positive` rows left out. Optional for readers; empty when neither split has such a pass | R-11's gold-form check, exemplars, health causes |
| `GapAnalysisProfileS3Uri` | `gap_analysis_{metric-name}.md` | The gap analysis report the service returned (when present). A render, not a contract. | the user |
| `ThresholdDerivationReportS3Uri` | `threshold_derivation_{metric-name}.json` | Set only when the service derived the threshold (Case A2, *Criteria source*); empty or absent otherwise. Fields below | `references/threshold-approval-workflow.md` |

### Token usage report

`token_usage_report.json`: the Bedrock tokens the job used, in total (`aggregate`) and per model (`per_model[]`), with input, output and cache tokens. It is a separate file in the same folder as `metadata.json`, which `Reports` does not list, and a job may write none. Cell 5 downloads it when present and names it in the job's `completed` entry as `token_usage_report` (when present).

**Derivation report fields the client reads.** `load_derivation_report()` in `scripts/read_gap_output.py` validates them, and Cell 5 records a `failed` entry when it raises:

- `metric`, `split` (always `dev`), `n_rows`, `schema_version`;
- `suggested_expression`: the sample-level expression to register, in success form (`Value` `<Label> <operator> <threshold>`), with `Language`, `ReturnType`, `AggregationLevel` (`sample`) and `Label`, the metric identifier its `Value` uses; its `Value` is what goes into the criteria (*Register the version* in `references/threshold-approval-workflow.md`);
- `operator` (`>=` or `<=`) and `threshold`, which match the expression;
- `suggested_metric_aggregation`: the `MetricAggregations` element the service suggests when the criteria had none, else null. It is not registered (*Register the version* in `references/threshold-approval-workflow.md`);
- `method`: `binary` (every dev score is 0 or 1; no judge ran), `full_credit` (the Evaluator's full-credit value, judged), or `sweep` (judged sweep); a report without it is a sweep;
- `direction` and `direction_source` (`evaluator`, `default` or `sweep`), both present or both absent; the direction always agrees with the operator, and `default` means higher-is-better was assumed;
- `precision`, `recall`, `f1`, `judge_model`: null only for `binary`; `n_judged`, `boundary_examples` (customer data), `definition` (the rubric the judge used, or null).

### Local file names

Cell 5 saves every file into the job folder `<project-dir>/manifests/gap_analysis/{JOB_NAME}/` under the service's own name (the basename of its URI). Each job has its own folder, so a rerun or a new chain never overwrites another job's files. Readers take each path from the job's `completed` entry, never from a name pattern.

### Run-log entries

`code_templates/gap_analysis_api.py` writes the `gap-analysis` `job` entries: `launched` when it submits the job, then `completed`, `failed` or `stopped`. Their fields are below, and this table is their home; the launch entry's join keys are `[RUN_LOG_FIELDS]` (`references/api-flow.md`). The `completed` entry names the downloaded files and copies no value of the summary. Cell 5 also prints each contextual evaluation the service refused, with its reason. List the job's entries with `--kind job`; the step also holds the agent's `analysis` entries (*The analysis entry*, below), and the approvals are recorded under the `derive-thresholds` step (*Record the threshold* in `references/threshold-approval-workflow.md`).

| Status | Fields |
|---|---|
| `launched` | `arn`, and the join keys: `eval_entry` (the result entry of the first `ModelEvaluationJobArns` evaluation), `eval_entries` (the result entries of every `ModelEvaluationJobArns` evaluation, in request order), `contextual_entries` (the result entries of the `ContextualEvaluationJobArns` evaluations, in request order), `health_check_reference_entry` (the result entry of the `HealthCheckReferenceEvaluationJobArn` evaluation, or null), `criteria_entry` (the entry whose `arn` was sent as `EvaluationCriteriaArn`), each null for an evaluation or criteria with no entry in this run log; `chain`, `chain_root` and `prior_entry` (*Chains*) |
| `completed` | `metadata_s3_uri`, the downloaded paths `summary`, `gap_rows`, `pass_labels` and `pass_samples` (each when present), `report` (when present), `threshold_derivation_report` (when derived) and `token_usage_report` (when present); readers take `provenance` and `run_to_run_variation` from the file `summary` names |
| `failed` / `stopped` | `failure_reason`, and `metadata_s3_uri` when the job completed but its outputs could not be used |

A refused request (a bad input, the request check, the split gate, the criteria schema check) writes no entry, because nothing was launched.

## How the client uses the outputs

Every use below reads summary numbers, ids, or the bounded files the job returns. `scripts/read_gap_output.py` holds the loaders and the helpers; `--help` lists each subcommand's flags. Where the service reports a number (a comparison, a band, an MDE, a health rate), the client reads it and does not recompute it.

### Scores, categories and verdicts

- **Per-split scores.** An evaluation's dev score is `splits.dev.mean_score` of its main-chain job's summary; seed and train_probe are `splits.seed` and `splits.train_probe` (`mean_score`, `pass_rate`, `n`). A train_probe score is train-side fit, never progress. A job without dev rows has no `splits.dev` and a null `overall_comparison`.
- **Categories and trends.** `gap_taxonomy.categories[]` and `splits.<split>.categories` (share, severity, trend), read as *Trend sources* in `references/taxonomy.md` says. Only main-chain jobs have trends to read.
- **Failing ids.** A split's failing ids are the failing-rows file's ids of that split plus its `labeling.unlabeled_ids`; only the first carry a category.
- **Pass verdicts.** The pass-label file and `pass_verdicts`; a `scorer_false_positive` pass is a scorer lead, never a pass of the model.

### Previous-iteration comparison

On the main chain the job compares itself with its prior: the dev change `overall_comparison.delta`, `diff_counts`, each failing row's `diff_class` (`persistent` or `regressed`), the categories' `trend`, `delta_vs_prior` and `trend_streak` (per split: `prev_share`, `trend`), and the comparison with the prior job's model per split (the `comparisons` entry with `source` `prior`).

### Comparisons

`comparisons` is a list with one entry per other model (*Comparisons and the noise band* in `references/api-output-schema.md`): the prior job's model first (`key` `prior`, `source` `prior`), then each comparison model of the contextual evaluations (`source` `contextual`). Each entry names its `model` `{ModelId, InputModelPackageArn}`, and its `splits.<split>` gives the paired `delta`, its `ci95` and `half_width`, the four statuses and the resolved and regressed ids. The client finds each entry by model identity (*Contextual evaluations*, above), with `find_comparison()` and `prior_comparison()` in `scripts/read_gap_output.py`:

- **vs prev** is the entry with `source` `prior`, on a main-chain job.
- **vs init** is the contextual entry whose `model` is the `init_from` model's identity, the model the analyzed model was trained from.
- **vs base** is the contextual entry whose `model` is `health.reference.model` (`reference_model()`), usually the base's evaluation. When `init_from` is the base, vs init and vs base are the same entry.
- **Missing entry.** When the model's entry is absent, its evaluations were not sent or the service refused them: `contextual_evaluations[]` gives the reason. The analysis reports that comparison as unavailable.
- **Direction.** `delta` and `ci95` are raw (current − other); read them in the metric's direction (`provenance.metric_direction`): a model is worse than X when the whole `ci95` lies on the worse side of zero in that direction.
- **Regressed rows.** A failing row's `regressed_against` lists the entries it regressed against (`prior` and the comparison models' `key`s); the service labels every such row, outside the judge-label cap.

### Noise band and MDE (R-8)

The dev noise band of a comparison is `comparisons[].splits.dev.noise_band`, with `noise_band_source` and the verdict `within_noise` (*The noise band* and *Run-to-run variation* in `references/api-output-schema.md`). The chain's first job measures the run-to-run variation (`run_to_run_variation[].value`) from the repeats (`how` `measured`; `set_by` names the repeat's evaluation job). Every later job with dev rows sends that job's value, read from its summary, as `KeyMetrics[0].RunToRunVariation` (`how` `given`), so every dev band is widened by the same measured change. Without a repeat it is absent (`how` `none`), and the band is then the half-width alone (`noise_band_source` `paired_bootstrap`). The MDE is `splits.dev.mde` of the summary of the job that measured the variation, for every metric. A dev change is real when `within_noise` is `false`; null means unknown. How the recommender uses them is R-8 in `next-step-recommender/references/recommender-rules.md`.

### Health and the budget gate

`health` holds the output-health profiles of each split, the checks against the reference model (the base, `health.reference`), and the budget gate (*Output health and the budget gate* in `references/api-output-schema.md`). They are read as follows:

- **Budget gate.** `health.budget_gate.passed` is `false` when a split's budget-bound share is above the threshold, and `null` when no row reports a finish reason.
- **Checks.** Each `health.checks[]` entry names the model it compared with (`model`). `label_recall_drop_vs_init` has one entry per comparison model, and only the entry against the candidate's `init_from` model counts: `scripts/read_gap_output.py health-checks --summary <summary> --trained-from <model>` keeps it, drops the others, and lists the tripped checks (`validity_checks()`). When the `init_from` model is the base, its entry is `unknown` (`same_as_reference`). A kept entry's `outcome` outside `passed`, `tripped`, `warned` and `unknown` raises `ValueError`. A kept entry with `outcome` `tripped` makes the candidate invalid, unless its check is passed as `--reported` (a check reported but not gated, such as `length_ratio` on an output contract that thinks); `warned` and `unknown` do not.
- **Cause.** For an invalid candidate the agent classifies the cause from the tripped check and the job's failing rows and pass samples: `format_render`, `lr_collapse`, `label_prior_collapse`, `boundary_overshoot` or `budget_outgrowth`; next-step-recommender reads it (*Model health* in `next-step-recommender/overview.md`, R-5).
- **Lengths.** `health.current.<split>.completed_response_tokens` (`p50`, `p90`, `p99`, `max`) of the `init_from` model's main-chain job gives the training length budgets (R-10, the RLVR `max_response_length`).

### Test scores

The `test` block is report-only: no step decides from it.

### SDG input ids

`scripts/read_gap_output.py ids --role <role>` writes the `{row_id, split}` id file of one SDG input role (`role_ids()`), which synthetic-dataset-generation builds its input from:

| Role | Split | Ids |
|---|---|---|
| `seed_failure` | seed | the split's failing ids; with `--category`, only its labeled rows in those categories |
| `train_failure` | train_probe | the same, for train_probe |
| `seed_pass` | seed | `splits.seed.passing_ids` |
| `train_pass` | train_probe | `splits.train_probe.passing_ids` |

No role reads dev or selection, and `--exclude-ids` leaves out an id file's ids, such as a seed repair's or a checkpoint init's training ids (R-10). The job to read is the `init_from` model's main-chain job, which holds its seed and train_probe rows.

### Pass samples

The pass-sample file is the only content of passing rows the client reads; it is bounded (`GapPassSamplesS3Uri` under *Outputs*), so the agent may read it whole. R-11's gold-form check (`next-step-recommender/references/recommender-rules.md`) compares its `answer` and `prediction` with the `gold`. `load_pass_samples()` loads it.

## The analysis entry

The agent records each iteration's interpretation as the `analysis` field of a `gap-analysis` `analysis` / `completed` entry, with `summary` (the job's category summary path, from its `completed` entry) beside it. The analysis names its evidence and copies no score, count, share, band or delta the summary holds.

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | string | `"4.0"`. |
| `comparisons` | object | `{vs_prev, vs_init, vs_base}`, each `{iteration, key, source, reason}`: the compared model's client iteration; the summary's `comparisons[].key` of that model's entry (`prior`, or the job name of the comparison model's first evaluation), found by model identity (*Comparisons*); `source` `job` (that entry of this entry's `summary`) or `unavailable` (with `reason`, for example a model with no evaluation to pair, or one the service refused). |
| `gap_taxonomy.categories[]` | object[] | `{name, exemplars: [{row_id, split}], interpretations: {split: text}}`: exemplars from the failing-rows file and the pass-sample file, with the sampling rationale, and the agent's reading of the category on each split. The reading is the agent's words; the `trend` and `severity` it reads stay in the summary (`splits.<split>.categories.<name>`). |
| `labels` | object | `{gap_analysis_job_entry}`: the `id` of the job's `completed` entry. Trend citations read the prior job's iteration and model from the entry its launch entry's `prior_entry` names (*Trend sources* in `references/taxonomy.md`). The judge and each split's label coverage and sampling are read from the summary (`provenance.judge_model`, `splits.<split>.labeling`), not copied here. |
| `signals.not_data_addressable` | string[] | Categories meeting the taxonomy's not-data-addressable rule. |
| `signals.scorer_suspect` | object | `{confirmed, dismissed, inspected}`: scorer-defect hypotheses decided from the failing rows, the pass labels and the pass samples (*Scorer inspection*, below), with their ids. |
| `signals.reward_suspect` | object[] | One entry per candidate of the iteration trained with a reward (RLVR); `[]` otherwise (*Reward signals*, below). |
| `summary` | string | Short human-readable overview. |

### Scorer inspection

The failing rows, pass samples and boundary examples hold the user's prompts, predictions and gold: quote only the few rows a finding needs, and keep the files in the project. Inspect apparent disagreements between scorer verdicts and final answers in the rows the job returns: `scorer_false_negative` and `ground_truth_noise` failing rows, `scorer_false_positive` pass labels, and pass samples whose `answer` and `gold` disagree. Use the benchmark's own conventions to tell gold noise, model defects and evaluator defects apart. Record confirmed and dismissed hypotheses with row ids in `signals.scorer_suspect`; no finding changes a stored score. R-12 in `next-step-recommender/references/recommender-rules.md` acts on a confirmed defect.

### Reward signals

One `signals.reward_suspect` entry per candidate trained with a reward: `{candidate, training_job, training_entry, kinds, reason}`. The evidence is its training job's per-step reward curves (the training job's MLflow metric history, read as `finetuning/scripts/mlflow_reference.py` shows) and its job's comparison with its `init_from` model (vs init, *Comparisons*). `training_entry` is the `id` of the `fine-tune-model` `job` / `launched` entry. `kinds` lists `reward_up_eval_flat` (the reward rose while neither that comparison's `splits.train_probe` nor its `splits.seed` shows a gain, that is an interval wholly on the better side of zero, or while the reward's strict `Metric` entry, when the run logs it, did not rise), `flat_reward`, `no_variance` (most steps gave every rollout the same reward), and `flat_component` (a logged reward component never moved); `[]` when none applies, null with `reason` when the history cannot be read or is too short. R-13 acts on them.

The exact fields of each contract file are in `references/api-output-schema.md`.
