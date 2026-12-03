# Threshold Approval Workflow

Approve the per-sample pass condition of the key metric, register it in the EvaluationCriteria, and record it in the project's run log (`directory-management/overview.md` § Run Log). The client derives no threshold. A GapAnalysis job ([overview](../overview.md)) applies the threshold its criteria holds; when the service derives one instead, it returns a derivation report (which jobs may derive: *Criteria source* in `references/io-contract.md`). Every metric goes through this workflow, binary included, because a later job reads the threshold from a registered criteria version.

It runs after a GapAnalysis job whose `completed` entry names a `threshold_derivation_report`. When the criteria already held the threshold, nothing is asked: record it as *Record the threshold* says, with `source` `evaluation-criteria`.

## Present the suggestion

Read the derivation report at the job's `completed` entry's `threshold_derivation_report` path. Its fields are listed under *Derivation report fields the client reads* in `references/io-contract.md`. Show the user:

- the suggested expression's `Value` as the service gives it, a success condition that a passing row satisfies (never invert it);
- the method: for `binary`, that no judge ran, so there is no precision or recall; for `full_credit` or `sweep`, the precision, recall and F1 against the service judge's labels, the rows judged, and the boundary examples, so the user can check the judge's calls rather than trust a number;
- the direction the operator implies. When the report's direction disagrees with an Evaluator `Direction` the job knew (the job summary's `provenance.metric_direction` with `provenance.direction_source` `evaluator`; the summary is the file the job's `completed` entry names as `summary`), show both values; the user says which one holds in the *Approve or tune* answer.

Tell the user that the approved threshold decides pass and fail for every iteration's rows for the rest of the project. Revising it later is an explicit decision, and a revision breaks trend comparisons with the iterations scored before it.

## Approve or tune

Ask in the card of eval-criteria's Step 5 for this update (`eval-criteria/overview.md`), so that the choice and the new criteria version are one approval: run Step 5 with the suggested condition as the changed pass condition, and in the same message ask the user to approve it, tune it (another value or another operator), or give their own pass condition. In that message also:

- when the criteria already holds a pass condition for the key metric, say that the approved one replaces it;
- for a tuned or user-given condition, say that the GapAnalysis job runs again on the same evaluation with the new version, a billed job like the first;
- when the user asked for comparisons (*Use on an evaluated model* in `overview.md`, step 3), show the comparison job with what *Confirm with the user* in `overview.md` lists for any other job, and say that it is a billed job that can be stopped but not undone.

A pass condition the user gives, in this answer or stated earlier in the conversation as a per-row pass condition for this metric, is the user's own (shown as such in this message, and recorded with `source` `user-specified`). A project evaluation bar (such as "reach 80% dev accuracy"), a threshold the agent chose, or a default is not a user-specified pass condition: a bar is a target for the whole split, not a per-row condition, so its pass condition is recorded as `service-derived` or `user-tuned`, never `user-specified`.

⏸ An approval approves the condition, its criteria version and the jobs this message shows (the list under *Confirm with the user* in `overview.md`). A tuned or user-given condition changes the card, so Step 5 shows it again with that condition, and that answer approves it. If the user pushes back on specific boundary examples, find out why the judge called those rows as it did before proposing another value.

## Register the version

Register the approved condition as a `PerSamplePassConditions` entry of a new criteria version through eval-criteria's update route: `eval-criteria/overview.md` Step 5 bumps the version and writes the criteria file, and Step 6 registers it and writes the `register-evaluation-criteria` entry. The approval at *Approve or tune* is Step 5's checkpoint, so Step 5 writes the file once the user approves. The criteria must be at schema version 0.1.0 (*Criteria schema check* in `references/io-contract.md`). A `PublicBenchmark` criteria takes the entry too: it needs no `PerSamplePassConditions` (`eval-criteria/references/benchmark-route.md`), but the schema allows them, and the condition keys on the benchmark's per-sample metric (`accuracy` for `mmlu_pro` and `gpqa_diamond`; the `PublicBenchmark` row of `eval-criteria/references/evaluation-criteria-schema.md`). The approved condition is the entry's success-form `Value`; it replaces the metric's existing condition when the user agreed to that at *Approve or tune*. The report's `suggested_metric_aggregation` is not registered. In a 0.1.0 criteria, `MetricAggregations` is separate from `PerSamplePassConditions`: it aggregates a value over all samples (`AggregationType`, with that aggregate's own `Direction`), and the service reads the per-sample condition and its direction from `PerSamplePassConditions` alone, so the suggested element has no place in the criteria (`eval-criteria/references/evaluation-criteria-schema.md`). Do not edit the criteria document by hand. After a tune, run the GapAnalysis job again with the new version's ARN, which the tune approved. No later GapAnalysis job can apply the threshold until a registered version holds it (*Criteria source* in `references/io-contract.md`).

## Record the threshold

Run the writer once per key metric: `--kind approval --step derive-thresholds --status approved`, `--iteration` the iteration the approval happened at, and these fields, whose home is this list. The entry records the decision; the derivation report and the job summary it rests on are read through its `gap_analysis_job_entry`, not copied into it.

- `metric` (the key metric's name in the data), `threshold` (the approved expression's number), `operator` (`>`, `>=`, `<` or `<=`), and `expression` (the success-form `Value`);
- `direction`: the operator's (`higher_is_better` for `>` and `>=`, `lower_is_better` for `<` and `<=`; *Failure Score Threshold* in `references/taxonomy.md`), and `direction_source`: `evaluation_criteria` once the threshold is registered, else `threshold_operator`;
- `source`: `service-derived`, `user-tuned`, `evaluation-criteria` (the criteria already held it), or `user-specified`;
- `gap_analysis_job_entry` (the GapAnalysis job's `completed` entry), `eval_entry` (the result entry of the evaluation the job analyzed), `criteria_entry` (the `register-evaluation-criteria` entry of the version holding the threshold; absent when not registered), and `path` for a nested score (the observed path, such as `["custom_lambda_metric", "squad_f1"]`).

Every later GapAnalysis job applies the approved threshold through the criteria version `criteria_entry` names (*Criteria source* in `references/io-contract.md`). List approvals with `directory-management/scripts/run_log.py list --project-dir <project-dir> --kind approval --step derive-thresholds`.
