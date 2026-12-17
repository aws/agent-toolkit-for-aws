# GapAnalysis API Output Schema

**Schema version: 2.0.** This file mirrors the service's contract for the four files a GapAnalysis job writes and `gap-analysis` downloads: the category summary `gap_analysis_{metric-name}.json`, the failing-rows file `gap_rows_{metric-name}.jsonl`, the pass-label file `gap_pass_labels_{metric-name}.jsonl`, and the pass-sample file `gap_pass_samples_{metric-name}.jsonl`. The `.md` render and the threshold derivation report are not part of it; the report's fields are in `references/io-contract.md`. Where the files land, which run-log entry names them, and how the client uses them is in `references/io-contract.md` too.

An added optional field bumps the minor version; a renamed, removed or retyped field bumps the major. A reader raises on a missing required field and never fills in a default, and it ignores fields it does not know. `scripts/read_gap_output.py` is the client's reader.

The category vocabulary (structural flags, semantic categories, pass verdicts, trends) is mirrored in `references/taxonomy.md`.

## Category summary — `gap_analysis_{metric-name}.json`

The overall dev scores, the diff counts, one entry per category, the per-split blocks, the provenance, and the aggregates measured against other models: paired comparisons, output health and the budget gate. Small: one entry per category, split and comparison.

Key names and nesting only; `categories` shows representative elements. `comparisons` shows the prior's entry and one contextual entry (each comparison model has one), and `health` shows one split. `splits.selection`, `test`, `comparisons`, `contextual_evaluations`, `repeats` and `health.reference` are present only when the job has their inputs (the field reference says when).

```json
{
  "scoring_method": "squad_f1",
  "overall_comparison": { "primary_metric": "squad_f1", "current_score": 0.63,
                          "prior_score": 0.42, "delta": 0.21,
                          "relative_improvement": 0.5,
                          "total_examples": 100, "total_failures": 37,
                          "failure_rate": 0.37 },
  "diff_counts": { "resolved": 24, "persistent": 49,
                   "regressed": 3, "maintained": 64, "total": 140 },
  "gap_taxonomy": {
    "total_categorized_failures": 52,
    "categories": [
      { "category": "entity_misattribution", "type": "semantic",
        "count": 12, "frac": 0.23, "percentage": 23, "mean_score": 0.20,
        "severity": 0.184, "trend": "persistent_rate", "delta_vs_prior": 0.05,
        "trend_streak": 2, "data_addressable": true, "rationale": "..." },
      { "category": "placeholder_output", "type": "structural",
        "count": 4, "frac": 0.08, "percentage": 8, "mean_score": 0.00,
        "severity": 0.08, "trend": "improving", "delta_vs_prior": -0.04,
        "trend_streak": 0, "data_addressable": true, "rationale": "..." }
    ]
  },
  "splits": {
    "seed": { "n": 40, "n_pass": 25, "n_fail": 15, "pass_rate": 0.625, "mean_score": 0.48,
              "near_threshold_passes": 3,
              "categories": {
                "entity_misattribution": { "count": 4, "share": 0.27, "prev_share": 0.30,
                                           "trend": "improving", "trend_streak": 0, "severity": 0.21 } },
              "labeling": { "sampled": false, "cap": 300, "failures_total": 15, "failures_labeled": 15,
                            "regressed_labeled": 1, "strata": [], "seed": null },
              "passing_ids": ["eval_0003", "eval_0007"], "passing_excluded_false_positive": 0,
              "score_sd": 0.31, "score_range": [0.0, 1.0] },
    "dev": { "n": 100, "n_pass": 63, "n_fail": 37, "pass_rate": 0.63, "mean_score": 0.55,
             "near_threshold_passes": 6, "categories": { },
             "score_sd": 0.29, "score_range": [0.0, 1.0], "mde": 0.0812 },
    "selection": { "n": 60, "n_pass": 39, "n_fail": 21, "pass_rate": 0.65, "mean_score": 0.57,
                   "score_sd": 0.3, "score_range": [0.0, 1.0] }
  },
  "pass_verdicts": { "seed": { "pass_confirmed": 3, "scorer_false_positive": 0 },
                     "dev": { "pass_confirmed": 5, "scorer_false_positive": 1 } },
  "excluded": { "test": 50 },
  "test": { "n": 50, "n_pass": 31, "pass_rate": 0.62, "mean_score": 0.54 },
  "comparisons": [
    { "key": "prior", "source": "prior",
      "model": { "ModelId": "meta-llama-3-8b", "InputModelPackageArn": "arn:aws:sagemaker:us-west-2:111122223333:model-package/ft/1" },
      "evaluation_job_arns": ["arn:aws:sagemaker:us-west-2:111122223333:job/GenAIEvaluation/eval-1"],
      "splits": {
        "dev": { "n_paired": 100, "missing": 0, "mean_score": 0.55, "other_mean_score": 0.51,
                 "delta": 0.04, "ci95": [0.01, 0.07], "half_width": 0.03, "clustered": false,
                 "delta_sd": 0.16, "other_score_range": [0.0, 1.0],
                 "resolved": 9, "regressed": 5, "persistent": 32, "maintained": 54,
                 "resolved_ids": ["eval_0021"], "regressed_ids": ["eval_0078"],
                 "noise_band": 0.03, "noise_band_source": "paired_bootstrap", "within_noise": false } } },
    { "key": "eval-base", "source": "contextual",
      "model": { "ModelId": "meta-llama-3-8b", "InputModelPackageArn": null },
      "evaluation_job_arns": ["arn:aws:sagemaker:us-west-2:111122223333:job/GenAIEvaluation/eval-base"],
      "splits": {
        "selection": { "n_paired": 60, "missing": 0, "mean_score": 0.57, "other_mean_score": 0.55,
                       "delta": 0.02, "ci95": [-0.03, 0.06], "half_width": 0.045, "clustered": true,
                       "delta_sd": 0.21, "other_score_range": [0.0, 1.0],
                       "resolved": 6, "regressed": 5, "persistent": 16, "maintained": 33 } } }
  ],
  "contextual_evaluations": [
    { "evaluation_job_arn": "arn:aws:sagemaker:us-west-2:111122223333:job/GenAIEvaluation/eval-base",
      "treated_as": "comparison", "model": { "ModelId": "meta-llama-3-8b", "InputModelPackageArn": null },
      "reason": null, "detail": null },
    { "evaluation_job_arn": "arn:aws:sagemaker:us-west-2:111122223333:job/GenAIEvaluation/eval-live",
      "treated_as": "refused", "model": { "ModelId": "meta-llama-3-8b", "InputModelPackageArn": null },
      "reason": "live_traffic", "detail": "the dataset is a CloudWatchLogsSource (live traffic)" }
  ],
  "run_to_run_variation": [
    { "MetricName": "squad_f1", "value": 0.012, "how": "given", "set_by": "KeyMetrics[0].RunToRunVariation" }
  ],
  "health": {
    "current": {
      "dev": { "n": 100, "extraction_rate": 0.97, "wrapper_rate": 0.0, "loop_rate": 0.01,
               "nonterminating_rate": 0.01, "budget_bound_rate": 0.0, "finish_reason_reported": 1.0,
               "think_present_rate": 0.0, "median_response_chars": 412, "median_answer_chars": 24,
               "completed_response_tokens": { "n": 99, "p50": 103, "p90": 180, "p99": 240, "max": 251,
                                              "source": "reported" },
               "label_space": { "source": "gold_detected", "n_labels": 2 },
               "label_prior": { "js_vs_gold": 0.004, "lost_labels": [] },
               "label_recall": { "no": 0.61, "yes": 0.66 } } },
    "reference": { "model": { "ModelId": "meta-llama-3-8b", "InputModelPackageArn": null },
                   "evaluation_job_arns": ["arn:aws:sagemaker:us-west-2:111122223333:job/GenAIEvaluation/eval-base"],
                   "splits": { "dev": { "n": 100, "extraction_rate": 0.99, "wrapper_rate": 0.0, "loop_rate": 0.0 } } },
    "checks": [
      { "check": "extraction_rate", "split": "dev",
        "model": { "ModelId": "meta-llama-3-8b", "InputModelPackageArn": null },
        "value": 0.97, "other_value": 0.99, "delta": -0.02,
        "default_band": 0.1, "outcome": "passed", "reason": null },
      { "check": "label_recall_drop_vs_init", "split": "dev",
        "model": { "ModelId": "meta-llama-3-8b", "InputModelPackageArn": null },
        "value": null, "other_value": null, "delta": null,
        "default_band": 0.25, "outcome": "unknown", "reason": "same_as_reference" }
    ],
    "budget_gate": { "threshold": 0.005,
                     "splits": { "dev": { "n": 100, "budget_bound": 0, "rate": 0.0, "status": "passed" } },
                     "passed": true, "reason": null }
  },
  "provenance": { "judge_model": "...", "tokens_consumed": 0,
                  "threshold_source": "evaluation_criteria",
                  "sample_threshold": { "Language": "CEL", "ReturnType": "boolean", "AggregationLevel": "sample",
                                        "Label": "pass", "Value": "squad_f1 >= 0.05" },
                  "metric_direction": "higher_is_better", "direction_source": "evaluation_criteria" }
}
```

When the service derived the threshold, `provenance.threshold_source` is `derived` and `provenance.threshold_derivation_report` names the report file. The criteria the job read is `metadata.json`'s `EvaluationCriteriaArn`, not a `provenance` field; after a derivation that criteria has no threshold for the metric, and `threshold_source` is what tells.

### Two failure denominators

`overall_comparison` counts dev rows only; its `total_failures` is the dev failures, and its scores are the optimization metric. `gap_taxonomy` counts every categorized failing seed and dev row, test excluded; `total_categorized_failures` is that number of unique rows, and every category's `frac` divides by it. The two totals answer different questions, so one never stands in for the other (above, 37 dev failures and 52 seed + dev failures).

A failing row has one semantic or extended `category` and may also carry structural flags, and a structural category counts the rows flagged with it. So the categories overlap: their `frac` values can sum past 1 and their `count`s past `total_categorized_failures`.

`splits.seed` and `splits.dev` divide the same seed + dev rows by split: their `n_fail` values add up to `total_categorized_failures`, and `splits.dev` covers the rows of `overall_comparison`. `diff_counts` spans every scored seed and dev row, passing and failing. `splits.train_probe`, when present, is not part of that sum.

### train_probe

When the evaluation has `train_probe` rows (how they are analyzed and compared with the prior job: `references/io-contract.md`, *What is sent*), the job analyzes them as their own split. They appear only in these fields:

- `splits.train_probe`: present only when the job has train_probe rows. The same fields as `splits.seed`, with its own `labeling` block and its trends against the prior job's `splits.train_probe`.
- `pass_verdicts.train_probe`: present only when the job has train_probe rows.
- The failing-rows file: one line per labeled failing train_probe row, with `split` `train_probe` and its `diff_class` against the prior job's train_probe split.
- The pass-label file: one line per near-threshold train_probe pass, with `split` `train_probe`.
- `splits.train_probe.passing_ids` and the pass-sample file's train_probe lines (*Passing rows*).

They never enter `overall_comparison` (dev only), `gap_taxonomy` (seed + dev), `diff_counts` (seed + dev), `excluded` (test only), or the threshold derivation (dev only). `comparisons`, `health` and the budget gate report a `train_probe` split as their own per-split blocks. A train_probe score measures train-side fit after training, so it is never read as progress.

### Sampled labeling

The service's judge labels at most a capped number of each split's non-regressed failing rows (its regressed rows always). When `splits.<split>.labeling.sampled` is `true`, the judge saw a stratified sample: that split's semantic and extended `count`, `frac`, `percentage`, `share` and `severity` are estimates, `labeled_count` holds the rows actually labeled, and the failing-rows file holds only those. The ids of the failing rows it skipped are in `labeling.unlabeled_ids`. Row counts, pass rates, structural counts, `overall_comparison` and `diff_counts` stay exact.

### Passing rows (seed and train_probe)

Passing rows are reported for `seed` and `train_probe` only; dev, test and selection passes never are. A row the judge gave the pass verdict `scorer_false_positive` is not counted as a pass here: it is left out and counted in `passing_excluded_false_positive`. `splits.<split>.passing_ids` lists every such passing id of the split, sorted, with exact membership (no cap, no sampling); the pass-sample file holds a small deterministic sample of the same rows with their content.

### Severity and metric direction

`severity` is a category's share of the failures times how bad its mean score is, in the key metric's direction; `provenance.metric_direction` and `direction_source` record which direction was used. The direction rule, its fallbacks and the default are stated once, in *Failure Score Threshold* in `references/taxonomy.md`. There is no severity band: rank categories on the numeric `severity`.

### Jobs without dev rows

A job whose rows hold no `dev` row is valid. Its `overall_comparison` is `null`, it has no `splits.dev` and no `pass_verdicts.dev`, and its `comparisons[].splits` have no `dev` block, so no noise band, and `KeyMetrics[].RunToRunVariation` is not used. `splits.seed` is always present, with `n` 0 and null rates when the job has no seed row. Such a job names a criteria version that carries the threshold (`references/io-contract.md`, *Criteria source*: Case A1, or A3 with a comparison model); in Case A2 the service cannot derive one without dev rows, and the job fails.

### Sealed selection split

`selection` rows are accepted and **sealed**: the job reports aggregates of them and never their content or ids. They appear only in:

- `splits.selection`: exactly `n`, `n_pass`, `n_fail`, `pass_rate`, `mean_score`, `score_sd` and `score_range`; present only when the job has selection rows.
- `comparisons[].splits.selection`: the paired counts, deltas and intervals, without `resolved_ids` or `regressed_ids`. A comparison model that holds none of the selection rows has `n_paired` 0 and every selection row counted in `missing`; one that holds some but not all is refused.
- `contextual_evaluations[].detail` of a `selection_rows_not_covered` refusal: a count of missing rows, never an id.
- `health.current.selection`, `health.reference.splits.selection`, the checks on `selection`, and `health.budget_gate.splits.selection`: numbers only; `label_recall` and `label_prior.lost_labels` are `null` there and no check `reason` names a label.

They never get a category, a label, a pass verdict, a near-threshold pass, a `diff_class` or a passing id, and they are never in `gap_taxonomy`, `diff_counts`, `overall_comparison`, `pass_verdicts`, `excluded`, the threshold derivation, the same-examples check with the prior, the failing-rows file, the pass-label file or the pass-sample file.

### Comparisons and the noise band

`comparisons` measures this model against other models, on rows paired by id. It is a list with one entry per model:

- the prior's pick first (`source` `prior`, `key` `prior`): the prior GapAnalysis job's own evaluation jobs (its `metadata.json` `ModelEvaluationJobArns`); present with a `PriorGapAnalysisJobArns` job;
- then one entry per comparison model (`source` `contextual`), in the order of each model's first contextual evaluation. A comparison model is every contextual evaluation of one model other than the analyzed one, unioned by row id (`references/io-contract.md`, *Contextual evaluations*). Its `key` is the job name of its first evaluation, for example `eval-base`.

The prior's entry is never merged with a contextual entry of the same model: they hold different evaluations, so their numbers differ. The service does not know what each model means. The client finds the `init_from` model, the base, and the prior job's model by matching `model` (`ModelId`, `InputModelPackageArn`) against what it knows (`references/io-contract.md`, *Comparisons*).

Each entry is `{key, source, model, evaluation_job_arns, splits}` with a block per split this model has rows in, among `seed`, `dev`, `train_probe` and `selection`. **`test` rows are never paired**: there is no `comparisons[].splits.test`, and no test id is in any `*_ids` list. `delta` and `ci95` are raw, current − other, whatever the direction; `provenance.metric_direction` says which sign is better. The 95% interval is a paired bootstrap of the per-row deltas (2000 resamples, seed 0) that resamples whole `context_group` clusters when every paired row of that split carries one (the split's `clustered` `true`), else single rows. The interval is `null` with fewer than two clusters or rows. A split with no pair has `n_paired` 0, `clustered` `false` and nulls.

The four statuses judge both sides with **this job's applied threshold** (`provenance.sample_threshold`): `resolved` = the other model's row failed and this one passes; `regressed` = it passed and this one fails; `persistent` = both fail; `maintained` = both pass. So the prior entry's `splits.seed` + `splits.dev` statuses equal `diff_counts` when the prior's applied threshold equals this job's: always in Case C, and in Case B only when the approved threshold is the derived one unchanged (`references/io-contract.md`, *Criteria source*).

**Run-to-run variation** is how much the metric's mean dev score moves by chance between two evaluations of the same model with the same settings. `run_to_run_variation` has one entry per metric `{MetricName, value, how, set_by}`:

- `measured`: this job has repeats of the analyzed model (`repeats`), and the largest `|repeats[].dev.delta|` is used (the largest difference between a repeat and the analyzed job on the dev rows); `set_by` is that repeat's evaluation job ARN. Only the job that starts a main chain carries repeats (`references/io-contract.md`, *Chains*).
- `given`: the request's `KeyMetrics[0].RunToRunVariation`, used as given (the client copies the chain's first measured value); `set_by` is `KeyMetrics[0].RunToRunVariation`.
- When both exist, the larger is used (a tie keeps the measured one).
- `none`: neither exists; `value` and `set_by` are null, and the noise band is the paired half-width alone.

`repeats` lists each repeat: `{evaluation_job_arn, paired_with, dev: {n_paired, delta}}`, where `delta` is the mean of repeat − analyzed over the analyzed dev rows the repeat holds, and `paired_with` the analyzed jobs those rows came from.

**The noise band** is on each entry's `dev` block only. It is how large a dev change must be before it counts as more than chance: `noise_band` = max(`half_width`, `run_to_run_variation[].value`). `noise_band_source` says which of the two set it: `run_to_run_variation` when the variation is strictly larger than `half_width` (or there is no `half_width`), else `paired_bootstrap` (a tie is `paired_bootstrap`). Whether the variation was measured or given is `run_to_run_variation[].how`. `within_noise` = `|delta| <= noise_band`. The minimum detectable effect is `splits.dev.mde` = 2.8 × `splits.dev.score_sd` / √n, for every metric. Nothing about the noise band is carried from the prior job: a later job gets the variation through `KeyMetrics[].RunToRunVariation`.

**Which failing rows count as regressed for labeling.** A failing seed, dev or train_probe row that regressed against the prior's pick (its `diff_class` is `regressed`) **or** against any comparison model (that model's paired row passes under this job's threshold) is always labeled, outside the judge-label cap. Its failing-rows line names them in `regressed_against` (the prior as `prior`, each comparison model by its `key`).

### Output health and the budget gate

`health` profiles the responses of each split among `seed`, `dev`, `train_probe` and `selection` (`test` is never profiled or gated). The checks compare this model with the **reference model**, the model of the `HealthCheckReferenceEvaluationJobArn` evaluation job (usually the base), using every contextual evaluation of that model:

- `health.current.<split>`: this model's split.
- `health.reference`: present with a `HealthCheckReferenceEvaluationJobArn`: `{model, evaluation_job_arns, splits}`. `splits.<split>` profiles the reference rows **paired** with this model's split (same ids) only, so a reference evaluated on a merged file is profiled on the rows this job also holds.
- `health.checks[]`: each check compares this model's paired rows with the other model's under its default band, and names that model in `model`. A caller with an `intended_changes` band applies its own band to `value` and `other_value`.

| Check | Trips when | Default band (the service's default; the summary reports it as `health.checks[].default_band`) |
|---|---|---|
| `extraction_rate` | the rate falls more than the band below the reference's | 0.10 |
| `contract_form_rate` | always `unknown` (`no_output_contract`): the request carries no output contract | 0.05 |
| `abstention_rate` | always `unknown` (`no_output_contract`) | 0.10 |
| `wrapper_rate` | the rate rises more than the band above the reference's | 0.02 |
| `loop_rate` | the rate rises more than the band above the reference's | 0.05 |
| `length_ratio` | the median response length over the reference's falls outside the band | [0.5, 2.0] |
| `label_prior` | with a closed label space, `js_vs_gold` exceeds the reference's by more than the band, or a label is lost: it holds at least 5% of the gold rows and its predicted share is below 0.5 × both its gold share and the reference's predicted share | 0.05 |
| `label_recall_drop` | a supported unit loses more recall against the reference than the band; a unit is a gold label, or above 20 labels one of the reference's confusion groups or an ungrouped label; support is max(5% of the paired rows, 10 rows); a drop beyond 0.15 inside the band is `warned` | 0.25 |
| `label_recall_drop_vs_init` | the rule of `label_recall_drop`, run against **every** comparison model, one entry each, naming it in `model`; the client keeps the entry of the model this one was trained from. The entry against the reference model itself is `unknown` (`same_as_reference`): its drop is `label_recall_drop`. With no comparison model, one `unknown` entry (`no_comparison_model`, `model` null) | 0.25 |

Without a `HealthCheckReferenceEvaluationJobArn`, every check except `label_recall_drop_vs_init`, `contract_form_rate` and `abstention_rate` (always `no_output_contract`) is `unknown` (`no_reference`, `model` null). A label check without a closed label space (every gold present, at most 200 distinct labels, at most half the rows unique) is `unknown` (`no_label_space`).

**The budget gate** (`health.budget_gate`), with or without a reference: a row is budget-bound when it has no complete answer, does not loop, and its finish reason is a length stop; it is the failing-rows file's `truncated_class` `budget`. Each split passes when its budget-bound rows are at most `health.budget_gate.threshold` of its rows; read the threshold from the summary. `passed` is `false` when a split fails, and `null` with `reason` `no_finish_reason` when no row reports a finish reason: an unknown gate blocks neither a base nor a candidate.

### Test scores (report only)

`test` is the held-out test split's `{n, n_pass, pass_rate, mean_score}` under the applied threshold; absent when the job has no test row. It is a top-level key, so no per-split reader sees it, and the service writes no MLflow metric for it. No client step decides from it. `excluded.test` counts the same rows.

### Field reference — category summary

| Field | Type | Description |
|-------|------|-------------|
| `scoring_method` | string | The key metric the rows were scored on |
| `overall_comparison` | object \| null | Dev rows only; `null` when the job has no dev row (*Jobs without dev rows*) |
| `overall_comparison.primary_metric` | string | The key metric |
| `overall_comparison.current_score` | float | This job's dev score |
| `overall_comparison.prior_score` | float | The prior job's dev score; without a prior only `current_score` is meaningful |
| `overall_comparison.delta` | float | `current_score − prior_score` |
| `overall_comparison.relative_improvement` | float | `delta / prior_score` |
| `overall_comparison.total_examples` | int | Dev rows scored |
| `overall_comparison.total_failures` | int | Dev rows failing the applied pass condition; not the taxonomy's denominator |
| `overall_comparison.failure_rate` | float | `total_failures / total_examples` |
| `diff_counts` | object | The four before/after counts and their total, over every scored seed and dev row (test and train_probe excluded). Without a prior every failure is `persistent` and every pass `maintained` |
| `diff_counts.{resolved,persistent,regressed,maintained}` | int | Count per diff class |
| `diff_counts.total` | int | Seed and dev rows scored |
| `gap_taxonomy.total_categorized_failures` | int | Unique failing seed and dev rows (test and train_probe excluded); exact even when a split was sampled |
| `gap_taxonomy.categories` | object[] | One entry per category over those rows |
| `gap_taxonomy.categories[].category` | string | A canonical name or `extended.<slug>` (`references/taxonomy.md`) |
| `gap_taxonomy.categories[].type` | string | `semantic`, `extended`, or `structural` (a flag; its `count` is the rows flagged with it) |
| `gap_taxonomy.categories[].count` | int | The rows in the category; an estimate for a judge-assigned category when a split was sampled |
| `gap_taxonomy.categories[].labeled_count` | int | Optional, only when a split was sampled: the rows the judge labeled in the category |
| `gap_taxonomy.categories[].frac` | float | `count / total_categorized_failures`; the fracs can sum past 1 |
| `gap_taxonomy.categories[].percentage` | number | `frac × 100` |
| `gap_taxonomy.categories[].mean_score` | float | Mean key-metric score of the category's failing rows (its labeled rows, for a judge-assigned category) |
| `gap_taxonomy.categories[].severity` | float | Direction-aware severity (*Severity and metric direction*); rank on it |
| `gap_taxonomy.categories[].trend` | string | Trend against the prior job (Trend Definitions in `references/taxonomy.md`); with no prior every trend is `new` |
| `gap_taxonomy.categories[].trend_streak` | int | Consecutive chained jobs, this one included, with `persistent_rate` or `worsening` |
| `gap_taxonomy.categories[].delta_vs_prior` | float | The change in `frac` against the prior job |
| `gap_taxonomy.categories[].data_addressable` | bool | `false` once `trend_streak` reaches 3: the changes tried so far have not moved the category. A signal, not a stop |
| `gap_taxonomy.categories[].rationale` | string | One sentence on the category |
| `splits` | object | Optional. `seed` always, `dev` when the job has dev rows, `train_probe` when it has train_probe rows (*train_probe*), `selection` when it has selection rows (*Sealed selection split*) |
| `splits.<split>.n`, `.n_pass`, `.n_fail` | int | The split's scored, passing and failing rows |
| `splits.<split>.pass_rate` | float \| null | `n_pass / n`; null for an empty split |
| `splits.<split>.mean_score` | float \| null | Mean key-metric score of the split's rows: the run's per-split score; null for an empty split |
| `splits.<split>.near_threshold_passes` | int \| null | Near-threshold passes; null for a binary score |
| `splits.<split>.categories` | object | Keyed by category name, including a `newly_fixed` category at count 0 |
| `splits.<split>.categories.<name>.count` | int | The split's failing rows in the category (an estimate in a sampled split) |
| `splits.<split>.categories.<name>.labeled_count` | int | Optional, sampled split only: the rows the judge labeled in it |
| `splits.<split>.categories.<name>.share` | float | `count / n_fail` of the split |
| `splits.<split>.categories.<name>.prev_share` | float \| null | The share in the prior job's split; null with no prior |
| `splits.<split>.categories.<name>.trend` | string \| null | The split's trend; null for `extended.*` |
| `splits.<split>.categories.<name>.trend_streak` | int | As the combined `trend_streak`, per split |
| `splits.<split>.categories.<name>.severity` | float | `share` × badness of the split's category mean score |
| `splits.<split>.labeling` | object | Optional. How the split's failing rows were picked for the judge |
| `splits.<split>.labeling.sampled` | bool | `true` when the judge labeled a stratified sample (*Sampled labeling*) |
| `splits.<split>.labeling.cap` | int | The judge-label cap per split |
| `splits.<split>.labeling.failures_total` | int | The split's failing rows |
| `splits.<split>.labeling.failures_labeled` | int | The failing rows the judge labeled |
| `splits.<split>.labeling.regressed_labeled` | int | The regressed failing rows, always labeled |
| `splits.<split>.labeling.strata` | object[] | `[{low, high, size, sampled}]`; `[]` when not sampled |
| `splits.<split>.labeling.seed` | int \| null | The sample's seed; null when not sampled |
| `splits.<split>.labeling.unlabeled_ids` | string[] | Optional, only when sampled: the failing ids the judge did not label, sorted; part of a split's failing ids |
| `splits.<split>.passing_ids` | string[] | Optional; `seed` and `train_probe` only. The split's passing ids without the `scorer_false_positive` rows, sorted; `[]` when none. Never on `dev` |
| `splits.<split>.passing_excluded_false_positive` | int | Optional, written with `passing_ids`: the passes left out as `scorer_false_positive` |
| `splits.<split>.score_sd` | float \| null | Optional (`seed`, `dev`, `train_probe`). Sample SD of the split's scores; null with fewer than 2 rows. |
| `splits.<split>.score_range` | float[] \| null | Optional (`seed`, `dev`, `train_probe`). `[min, max]` of the split's scores |
| `splits.dev.mde` | float \| null | Optional. The minimum detectable dev effect, 2.8 × `score_sd` / √`n`, for every metric (R-8) |
| `splits.selection` | object | Optional, with selection rows only: their aggregates and nothing else (*Sealed selection split*) |
| `splits.selection.n`, `.n_pass`, `.n_fail` | int | The sealed split's scored, passing and failing rows |
| `splits.selection.pass_rate`, `.mean_score` | float \| null | The pass rate and mean score |
| `splits.selection.score_sd` | float \| null | As `splits.<split>.score_sd` |
| `splits.selection.score_range` | float[] \| null | As `splits.<split>.score_range`; feeds the selection `tie_margin` |
| `pass_verdicts` | object | Optional. Per split, the count of each pass verdict, zero-filled: `seed` and `dev`, and `train_probe` with train_probe rows |
| `excluded` | object | Optional. `{"test": n}`: the test rows left out of everything above |
| `test` | object | Optional, report only (*Test scores (report only)*) |
| `test.n`, `.n_pass` | int | The test rows scored, and those that pass |
| `test.pass_rate`, `.mean_score` | float | The test pass rate and mean score |
| `comparisons` | object[] | Optional. The paired comparisons with the other models, one entry per model: the prior's pick first, then each comparison model (*Comparisons and the noise band*). Absent when there is neither a prior nor a comparison model. The deltas are raw; `provenance.metric_direction` says which sign is better |
| `comparisons[].key` | string | `prior` for the prior's pick; for a comparison model, the job name of its first contextual evaluation. Unique in the list |
| `comparisons[].source` | string | `prior` (the prior job's own evaluations) or `contextual` (the request's contextual evaluations) |
| `comparisons[].model` | object \| null | `{ModelId, InputModelPackageArn}` of the other model; the client finds the `init_from` model, the base and the prior job's model by it. Null only on the prior entry when the prior's evaluations name no model by `ModelId` |
| `comparisons[].evaluation_job_arns` | string[] | The other model's evaluation jobs |
| `comparisons[].splits` | object | One block per split this model has rows in, among `seed`, `dev`, `train_probe` and `selection`; never `test` |
| `comparisons[].splits.<split>.n_paired`, `.missing` | int | Rows scored on both sides; this model's rows with no pair |
| `comparisons[].splits.<split>.mean_score`, `.other_mean_score` | float \| null | The paired rows' mean score, this model's and the other's |
| `comparisons[].splits.<split>.delta` | float \| null | Mean paired delta, current − other, raw units |
| `comparisons[].splits.<split>.ci95` | float[] \| null | The paired-bootstrap 95% interval of `delta`; read in the metric's direction (*Comparisons* in `references/io-contract.md`) |
| `comparisons[].splits.<split>.half_width` | float \| null | Half the width of `ci95` |
| `comparisons[].splits.<split>.clustered` | bool | `true` when this split's bootstrap resampled whole `context_group` clusters |
| `comparisons[].splits.<split>.delta_sd` | float \| null | Sample SD of the per-row deltas |
| `comparisons[].splits.<split>.other_score_range` | float[] \| null | `[min, max]` of the other model's paired scores |
| `comparisons[].splits.<split>.resolved`, `.regressed`, `.persistent`, `.maintained` | int | The paired rows' statuses under this job's threshold |
| `comparisons[].splits.<split>.resolved_ids`, `.regressed_ids` | string[] | The resolved and regressed ids, sorted. Never on `selection` |
| `comparisons[].splits.dev.noise_band` | float \| null | max(`half_width`, `run_to_run_variation[].value`): R-8's band; null when neither exists |
| `comparisons[].splits.dev.noise_band_source` | string \| null | `paired_bootstrap` or `run_to_run_variation`: which of the two set `noise_band` (a tie is `paired_bootstrap`) |
| `comparisons[].splits.dev.within_noise` | bool \| null | `\|delta\| <= noise_band`; null when either is null |
| `contextual_evaluations` | object[] | Optional. Present when the request has `ContextualEvaluationJobArns`: one entry per contextual evaluation, in request order, saying how it was treated |
| `contextual_evaluations[].evaluation_job_arn` | string | The contextual evaluation job |
| `contextual_evaluations[].treated_as` | string | `repeat`, `comparison` or `refused` |
| `contextual_evaluations[].model` | object \| null | `{ModelId, InputModelPackageArn}` of the model the job evaluated; null when it names no single model by `ModelId` |
| `contextual_evaluations[].reason` | string \| null | For a refused job: `bring_your_own_data`, `agent_evaluation`, `two_models`, `endpoint_only`, `live_traffic`, `different_criteria`, `different_judge_model`, `different_settings`, `no_dev_rows`, `dev_rows_not_covered`, `shares_rows` or `selection_rows_not_covered`; null otherwise |
| `contextual_evaluations[].detail` | string \| null | For a refused job, the reason in words (the differing settings, the criteria or judge found, the evaluation that shares rows, or a count of missing rows, never an id); null otherwise |
| `repeats` | object[] | Optional. Present when a contextual evaluation is a repeat of the analyzed model: one entry per repeat, in request order |
| `repeats[].evaluation_job_arn` | string | The repeat's evaluation job |
| `repeats[].paired_with` | string[] | The analyzed jobs whose dev rows it paired with |
| `repeats[].dev.n_paired` | int | Dev rows of the analyzed jobs paired with the repeat |
| `repeats[].dev.delta` | float \| null | Mean of repeat − analyzed over those rows, raw units |
| `run_to_run_variation` | object[] | Always written by the service; a reader treats a missing one as none (`run_to_run_variation()` in `scripts/read_gap_output.py`). One entry per key metric; a request has exactly one key metric. The run-to-run variation used in every dev noise band |
| `run_to_run_variation[].MetricName` | string | The key metric |
| `run_to_run_variation[].value` | float \| null | The variation used, raw units; null when `how` is `none`. The chain's first measured value is what later jobs send as `KeyMetrics[0].RunToRunVariation` |
| `run_to_run_variation[].how` | string | `measured` (from this job's `repeats`), `given` (the request's `KeyMetrics[0].RunToRunVariation`), or `none` (the band is the half-width alone). The larger of measured and given is used |
| `run_to_run_variation[].set_by` | string \| null | For `measured`, the repeat's `evaluation_job_arn` that set the value; for `given`, `KeyMetrics[0].RunToRunVariation`; null for `none` |
| `health` | object | Optional. Output health and the budget gate (*Output health and the budget gate*) |
| `health.current` | object | One profile per split this model has rows in, among `seed`, `dev`, `train_probe` and `selection` |
| `health.current.<split>.n` | int | The split's rows |
| `health.current.<split>.extraction_rate`, `.wrapper_rate`, `.loop_rate`, `.nonterminating_rate`, `.budget_bound_rate`, `.finish_reason_reported`, `.think_present_rate` | float \| null | Shares of the split's rows: a complete answer; a stringified chat message; a loop; `truncated_class` `nonterminating`; `truncated_class` `budget`; a reported finish reason; a reasoning trace |
| `health.current.<split>.median_response_chars`, `.median_answer_chars` | float \| null | Median length of the raw response and of the answer |
| `health.current.<split>.completed_response_tokens` | object | `n`, `p50`, `p90`, `p99`, `max` of the complete responses' tokens, and `source` (`reported` or `chars_estimate`); the training length budgets read it |
| `health.current.<split>.label_space` | object | `source` (`gold_detected` or `none`) and `n_labels` |
| `health.current.<split>.label_prior` | object | `js_vs_gold` and `lost_labels`; `lost_labels` null on `selection` |
| `health.current.<split>.label_recall` | object \| null | `{label: recall}` per gold label; null without a label space and on `selection` |
| `health.reference` | object | Optional, with a `HealthCheckReferenceEvaluationJobArn`: the reference model the checks compare with (usually the base) |
| `health.reference.model` | object | `{ModelId, InputModelPackageArn}` of the reference model; the client finds the base's comparison by it |
| `health.reference.evaluation_job_arns` | string[] | Every contextual evaluation of the reference model, unioned by row id |
| `health.reference.splits` | object | `health.reference.splits.<split>` has the fields of `health.current.<split>`, over the reference rows paired with this model's split |
| `health.checks` | object[] | One entry per split and check, in the check-table order |
| `health.checks[].check`, `.split` | string | The check's name and split |
| `health.checks[].model` | object \| null | `{ModelId, InputModelPackageArn}` of the model compared with: the reference model, or for `label_recall_drop_vs_init` the entry's comparison model; null without one |
| `health.checks[].value`, `.other_value` | float \| null | The measure on this model's paired rows and on the other model's; an `intended_changes` band is applied to these |
| `health.checks[].delta` | float \| null | `value − other_value`; for `length_ratio` the ratio |
| `health.checks[].default_band` | float \| float[] | The check's default band |
| `health.checks[].outcome` | string | `passed`, `tripped`, `warned` or `unknown` |
| `health.checks[].reason` | string \| null | Why it is `unknown` (`no_reference`, `no_comparison_model`, `same_as_reference`, `no_output_contract`, `no_label_space`, `no_paired_rows`, `no_supported_label`, `no_rows`, `no_reference_length`), or what tripped a label check |
| `health.budget_gate` | object | The budget gate over this model's rows (*Health and the budget gate* in `references/io-contract.md`) |
| `health.budget_gate.threshold` | float | The largest budget-bound share a split may have, as the service applied it |
| `health.budget_gate.splits` | object | One entry per split this model has rows in, among `seed`, `dev`, `train_probe` and `selection` |
| `health.budget_gate.splits.<split>.n`, `.budget_bound` | int | The split's rows and its budget-bound rows |
| `health.budget_gate.splits.<split>.rate` | float | `budget_bound / n` |
| `health.budget_gate.splits.<split>.status` | string | `passed`, `failed` or `unknown` |
| `health.budget_gate.passed` | bool \| null | `false` when a split failed; null when no row reports a finish reason (blocks neither) |
| `health.budget_gate.reason` | string \| null | `budget_bound_rate_above_threshold`, `no_finish_reason` or null |
| `provenance` | object | How the summary was produced; the only record of the threshold's source |
| `provenance.judge_model` | string | The judge the service used for labels and pass verdicts |
| `provenance.tokens_consumed` | int | The judge's tokens |
| `provenance.sample_threshold` | object | The applied pass condition in the service's internal form `{Language, ReturnType, AggregationLevel, Label, Value}`, success form (`Value` e.g. `squad_f1 >= 0.05`). For a criteria's condition, `Label` is the condition's `Name`; when the threshold was derived, the element is the derivation report's `suggested_expression`, whose `Label` is the metric identifier its `Value` uses |
| `provenance.threshold_source` | string | `evaluation_criteria` or `derived` |
| `provenance.threshold_derivation_report` | string | Only when `derived`: the report's file name |
| `provenance.eval_contract` | string | Optional. The evaluation contract the job read (`v3`, or `v2`); absent means `v3` |
| `provenance.metric_direction` | string | Optional, with `direction_source`. `higher_is_better` or `lower_is_better` |
| `provenance.direction_source` | string | Optional, with `metric_direction`. `evaluation_criteria`, `evaluator` or `default` |

## Failing-rows file — `gap_rows_{metric-name}.jsonl`

One record per line, one line per failing seed, dev or train_probe row the judge labeled; each such row appears once. Unlabeled failing rows (a sampled split), passing rows, selection rows and test rows are not in it. Every row's `category` is semantic or `extended.<slug>`, never a structural flag, and `judge_explanation` is always a string. The file holds at most the job's failing rows (the labeled ones up to the cap of *Labeling Method* in `references/taxonomy.md`, plus every regressed one); the client reads its ids and categories, and quotes only the few rows a finding needs (*Scorer inspection* in `references/io-contract.md`).

```json
{"id": "eval_0012", "split": "dev", "category": "entity_misattribution", "type": "semantic", "score": 0.02, "diff_class": "persistent", "regressed_against": [], "structural_flags": [], "margin": -0.03, "truncated_class": "none", "prompt": "...", "prediction": "...", "gold": "...", "prior_prediction": null, "likely_cause": null, "judge_explanation": "..."}
{"id": "eval_0078", "split": "dev", "category": "incomplete_multipart_extraction", "type": "semantic", "score": 0.0, "diff_class": "regressed", "regressed_against": ["prior", "eval-base"], "structural_flags": ["length_too_terse"], "margin": -0.05, "truncated_class": "none", "prompt": "...", "prediction": "...", "gold": "...", "prior_prediction": "...", "likely_cause": "catastrophic_forgetting", "judge_explanation": "..."}
{"id": "eval_0140", "split": "seed", "category": "output_contract_violation", "type": "semantic", "score": 0.0, "diff_class": "persistent", "regressed_against": ["eval-init"], "structural_flags": ["placeholder_output"], "margin": -0.05, "truncated_class": "nonterminating", "prompt": "...", "prediction": "...", "gold": "...", "prior_prediction": null, "likely_cause": null, "judge_explanation": "..."}
```

### Field reference — failing rows

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `id` | string | yes | The row's id from the evaluation results: the run's row id in the evaluation file |
| `split` | string | yes | `seed`, `dev` or `train_probe` |
| `category` | string | yes | A semantic category or `extended.<slug>` |
| `type` | string | yes | `semantic` or `extended` |
| `score` | number | yes | The row's key-metric score |
| `diff_class` | string | yes | `persistent` or `regressed` (against the prior's pick) |
| `regressed_against` | string[] | — | The models this failing row regressed against (their row passes, this one fails): `prior` for the prior's pick, and the `comparisons[].key` of each comparison model; `[]` when none. Every such row is labeled, outside the judge-label cap |
| `structural_flags` | string[] | — | The service's structural detector hits on the answer, `[]` when none |
| `margin` | number | — | Signed distance from the score to the threshold literal, positive in the passing direction of the applied operator; 0 or negative here |
| `truncated_class` | string | — | `none`, `nonterminating`, or `budget` (incomplete, no loop, a length stop: the budget gate's budget-bound row) |
| `prompt` | string | — | The rendered prompt |
| `prediction` | string | — | The raw output, reasoning trace included |
| `gold` | string | — | The gold as given |
| `prior_prediction` | string \| null | — | A regressed row's earlier output when a prior source carries it; else null |
| `likely_cause` | string \| null | — | A regressed row's diagnosed cause; else null |
| `judge_explanation` | string | — | The judge's one-sentence reason for the category |

The first six fields are required on every record. The client reads `id`, `split`, `category` and `diff_class` for failing ids and categories, and the text fields only as exemplars and for scorer inspection.

## Pass-label file — `gap_pass_labels_{metric-name}.jsonl`

One record per line, one line per near-threshold passing seed, dev or train_probe row, with the judge's pass verdict. The service writes it on every job; it is empty when there is no near-threshold pass, which is always so for a binary score. No failing row and no test row is in it.

```json
{"id": "eval_0031", "split": "dev", "verdict": "pass_confirmed", "score": 0.1, "margin": 0.05, "judge_explanation": "..."}
{"id": "eval_0102", "split": "seed", "verdict": "scorer_false_positive", "score": 0.07, "margin": 0.02, "judge_explanation": "..."}
```

### Field reference — pass labels

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `id` | string | yes | The row's id, as in the failing-rows file |
| `split` | string | yes | `seed`, `dev` or `train_probe` |
| `verdict` | string | yes | `pass_confirmed` or `scorer_false_positive` |
| `score` | number | yes | The row's key-metric score |
| `margin` | number | yes | Distance from the score to the threshold literal in the passing direction; always >= 0 |
| `judge_explanation` | string | yes | The judge's one-sentence reason for the verdict |

## Pass-sample file — `gap_pass_samples_{metric-name}.jsonl`

One record per line: a sample of the passing `seed` and `train_probe` rows, with their content (*Passing rows*). Its rows are among `splits.<split>.passing_ids`, so no `scorer_false_positive`, dev, test, selection or failing row is in it. The service writes it on every job; it is empty when neither split has such a pass. Per split it holds at most 20 rows: every pass of a split with at most 20, else a deterministic sample stratified by score. Nothing in it is judged, and the next GapAnalysis job does not read it.

```json
{"id": "eval_0007", "split": "seed", "score": 0.92, "margin": 0.42, "prompt": "...", "prediction": "<think>...</think>Paris", "answer": "Paris", "gold": "Paris"}
{"id": "train-00031", "split": "train_probe", "score": 1.0, "margin": 0.5, "prompt": "...", "prediction": "...", "answer": "...", "gold": "..."}
```

### Field reference — pass samples

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `id` | string | yes | The row's id, as in the failing-rows file; it is in `splits.<split>.passing_ids` |
| `split` | string | yes | `seed` or `train_probe` |
| `score` | number | yes | The row's key-metric score |
| `margin` | number | yes | Distance from the score to the threshold literal in the passing direction; always >= 0 |
| `prompt` | string | yes | The rendered prompt, as in the failing-rows file |
| `prediction` | string \| null | yes | The model's raw output, reasoning trace included |
| `answer` | string | yes | The answer with the reasoning trace stripped |
| `gold` | string \| string[] | yes | The gold answer, as the evaluation results carry it |
