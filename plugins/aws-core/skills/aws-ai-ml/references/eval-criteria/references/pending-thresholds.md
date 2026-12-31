# Pending Thresholds

Set the thresholds `specs/metric_plan.md` marks `pending` from the results of the evaluations its
`## Pending thresholds` section compares against, and register the criteria version that gates on
them.

## Step 1: Read the results

For each model the section's **Compare against** names, find its evaluation: list the run log's
`job` entries (`python3 <skill-root>/references/directory-management/scripts/run_log.py list
--project-dir <project-dir> --kind job`) and read the manifest each `completed` entry names
(`manifests/eval-<job-name>.json`). Its `model_id`, `input_model_package_arn` or `endpoint_arn`
identifies the model, and its `criteria_arn` and `dataset_s3_uri` must be the current criteria
version and the evaluation dataset of the plan.

Read each metric's **Value read** from that evaluation's run summary, which Cell 6 of
`../../model-evaluation/code_templates/genai_evaluation_sdk.py` printed to the script's log
(`<project-dir>/scripts/<script-name>.log`). When the log is not at hand, run that template's Cells
1, 8, 5 and 6 with `[EVALUATION_ARN]` set to the entry's `arn`.

- A metric name: `metric.<name>.mean`.
- An aggregation or derived metric `Name`: `aggregation.<Name>`.

A value the run could not compute is missing, and `aggregation.<Name>.error` holds the reason:
report it, and propose no threshold from it.

A compared model with no completed evaluation, or one that ran on another dataset or criteria,
leaves its thresholds pending: name it, report the values read so far, and stop here.

## Step 2: Propose the thresholds

For each pending metric, apply its **Rule** to the values read. Then check the result against the
entry's **Task floor**, **Smallest step** and **Tolerance**, as the sanity checks of
`metric-derivation.md` Step 6 define them, and warn when one fails.

For each pending metric, prepare the compared models and their values, the proposed threshold and
the failures per 1,000 it allows, and every warning, including the entry's recorded **Warnings**.
Ask nothing yet: they go on the card of Step 3, and the user approves or changes them there.

## Step 3: Register the criteria version

Follow `criteria-change.md` from Step 3, with the proposed thresholds as the change. Each condition
is the entry's **Tentative condition** with the proposed number. Its overview Step 5 card shows
everything Step 2 prepared next to each threshold, so the one approval covers the thresholds and
the new version. A threshold the user changes on the card gets the checks of Step 2 again.

## Step 4: Update the plan

Once the card is approved, replace each approved metric's `pending` Threshold in
`specs/metric_plan.md` with its number and record its basis (`comparison: <model> <value>`).
Remove its entry from `## Pending thresholds`, and the section once it is empty.
