# Custom Aggregation

A custom aggregation runs the project's own aggregator, one Python script, over every sample of a
run, so the bar can gate a metric computed jointly over the samples. It is one
`MetricAggregations` entry whose `AggregationType` is `custom`
(`evaluation-criteria-schema.md` § *Fields*).

Steps 1–3 run at `../overview.md` Step 3, and so does Step 5 apart from its `Reference`, so the
bar's conditions pass the Validation Contract there. At overview Step 5, once the criteria name
and version are fixed, Step 4's listing runs and the `Reference` is filled before the card is
shown; the upload runs only after the card is approved. In short:

1. **Fill** the aggregator and an independent single-pass check from a template pair.
2. **Write** the sample records for the smoke test.
3. **Validate** the pair on those records, locally, before anything is uploaded.
4. **Persist** the aggregator in the project, and upload it to S3 under a versioned key.
5. **Attach** it to the criteria as a `custom` entry, and gate the bar on its metrics.

## When to author one

Author one when the bar needs a number that is not the mean of a per-sample value: F1 (per class
or overall), a macro or weighted average, balanced accuracy, Cohen's kappa, or an accuracy averaged
over groups of rows. Each combines counts from across the whole run, so no `mean` of a per-sample
scorer metric gives it: the aggregator sees every sample, builds the counts once and returns the
metric. The agent decides this from the metric plan, and the aggregation is on overview Step 5's
card for the user to approve.

Stay with the built-in aggregation types (`evaluation-criteria-schema.md` § *Fields*) when the bar
is one of them over a per-sample value, or CEL over those — a weighted score, a pass rate, a
guarded ratio (`cel-expression-guide.md`). One class's recall or precision is also within them,
under the scorer contract of `metric-derivation.md` Step 4, which also says which side reports the
per-class rates when the classification pair is used.

Two template pairs are validated. The agent determines the pair from the gated metric when it
writes the metric plan (`metric-derivation.md`), grouped when the bar is an accuracy averaged over
groups and classification otherwise:

- The **classification pair** assumes every row is the same task, one question with one label
  set: every row asks "What kind of ticket is this?" and the answer is always `billing`,
  `technical` or `account`. It reports per-class and joint metrics over that one label set (macro
  F1, Cohen's kappa).
- The **grouped pair** fits rows that belong to groups, such as tasks that each have their own
  label set, where the bar is an accuracy averaged over the groups, optionally per subset of
  those groups (`in_domain_macro_accuracy`).

Some datasets mix tasks in one file (`system-prompt-decision.md` Step 4, a per-task prompt):

| Row | Question | Label set |
| --- | --- | --- |
| 1 | What kind of ticket is this? | `billing`, `technical`, `account` |
| 2 | Is this ticket urgent? | `yes`, `no` |

The classification pair would count both tasks against one label set, mixing `billing` answers
with `yes` and `no` answers: a meaningless number, which the smoke test does not catch. Such rows
take the grouped pair when the bar is an accuracy of that kind, since it keeps each group's counts
apart. Per-class and joint metrics (F1, Cohen's kappa) across tasks whose label sets differ
have no validated workflow in this reference (`../overview.md` § *Out of Scope*).

## What the aggregator is written against

`code_templates/aggregator_source_template.py` is a classification aggregator and
`code_templates/aggregator_grouped_source_template.py` a grouped one. Each docstring carries the
function contract, the definition of every metric that file reports, and the point above which it
drops its per-label or per-group metrics, so that the result stays inside the service's limit on
the metrics one aggregation returns.

- **A sample record** carries `id`, `epoch`, `input`, `target`, `output`, `input_messages`,
  `output_messages`, `metadata`, and the mappings `scores` (keyed by scorer name, each holding
  `value`, `answer`, `explanation` and `metadata`), `metrics` (the per-sample values the criteria
  binds), `pass_conditions`, and `unscored`, which names the metrics the sample has no value for —
  the aggregator decides whether to count such a sample. `target` is the row's reference answer,
  the default source of the true label, and `output` the model's answer, both as text.
  `input_messages` and `output_messages` hold the exchange as role-tagged messages, which is the
  form to read a prompt from; `input` is the same input as the evaluation framework holds it.
  `metadata.original_record` is the dataset row. Each epoch of a sample arrives as its own record,
  under its `epoch`. A custom aggregator decides correctness itself, from the model's answer and
  the true label under the dataset's own matching rule, and averages a scorer's per-sample metric
  only when that scorer applies the same rule. An abridged record:

  ```json
  {"id": "680", "epoch": 1, "target": "technical", "output": "technical",
   "input_messages": [{"role": "user", "parts": [{"type": "text", "content": "Classify the ticket: ..."}]}],
   "metadata": {"original_record": {"query": "Classify the ticket: ...", "response": "technical"}},
   "scores": {"lambda_scorer": {"value": 1.0, "answer": "technical", "metadata": {"exact_match": 1.0}}},
   "metrics": {"exact_match": 1.0}, "pass_conditions": {}, "unscored": {}}
  ```

- **The context** carries `contract_version`, `aggregation` (the entry's `Name`), `criteria` (the
  criteria's name) and `sample_count`.
- **The aggregator runs in an isolated sandbox**, which installs nothing at run time; the job
  reads it from S3 as its execution role (`criteria-permissions.md`). Its Python version and
  packages, and the limits on what `compute` returns, are the ones
  `scripts/validate_aggregator.py` enforces.
- **The run reports `samples` and `error` under the aggregation itself**, so the validator rejects
  a metric with either name. `error` carries the message of an exception the aggregator raises, so
  keep sample content out of those messages.

These facts and the error codes below are the evaluation service's own and can change: when a
run's message disagrees with this reference, the message is right.

## Step 1: Fill the aggregator and the single-pass check

Copy the pair chosen in § *When to author one* to the same two project paths. The aggregator —
`code_templates/aggregator_source_template.py`, or the grouped
`code_templates/aggregator_grouped_source_template.py` — goes to
`<project-dir>/scripts/aggregator.py`, and the single-pass check —
`code_templates/aggregator_single_pass_template.py`, or the grouped
`code_templates/aggregator_grouped_single_pass_template.py` — to
`<project-dir>/scripts/aggregator_single_pass.py`.
The single-pass check computes the same metrics in one pass over all of the samples and shares no
code with the aggregator, which is what makes Step 3's comparison evidence. Both files end with
the entry point Step 3 runs them through, which stays in the file as it is; the service imports
the aggregator and never executes it as a script. In script mode write both to disk; in notebook
mode write each with a `%%writefile <project-dir>/scripts/<name>.py` cell as well, so the user can
edit it in place (`../../code_output_guide.md`). These are working files for the smoke test, not
approved ones: overview Step 5's card is where the user sees the pair and its placeholder values
and approves them.

Fill the same placeholders in both files of the pair, with the same values. The classification
pair takes three:

| Placeholder | Value |
| --- | --- |
| `[LABEL_SET]` | Every true label the data uses, each listed once, spelled as the data spells it. Replace the quoted token, its quotes included, so the line reads `LABELS = ["routine", "soon", "urgent"]`. The list comes from the profile or the user, as below the table |
| `[TRUE_LABEL_PATH]` | Dotted path to the sample field holding the true label: `target`, unless the true label is another column of the dataset row, which the record keeps under `metadata.original_record`, e.g. `metadata.original_record.label` |
| `[PREDICTED_LABEL_PATH]` | Dotted path to the sample field holding the model's answer: `output`, which both files normalize and match against the label set. When the authored prompt does not have the model answer with the label alone (`system-prompt-decision.md`), keep `output` and extend each file's normalization helper — `_normalized` in the aggregator, `_text` in the single-pass check — to pull the label out of that output format |

Take `[LABEL_SET]` from `<project-dir>/manifests/data_profile.json`:

- `other_labels` is 0 → every key of `label_distribution.values`, decoded as
  `system-prompt-decision.md` Step 4 decodes it.
- `other_labels` above 0, no profile, or `label_distribution` is `unknown`, and the user gave the
  label list for the prompt → reuse that list.
- The same, and no list was given → neither the profile nor the data sample lists every label.
  Ask the user for the full list.

  ⏸ Wait for the user.

The grouped pair takes five. The group, the subset and a true label held in its own column are
columns of the dataset row, which the record keeps under `metadata.original_record`, so take their
names from `<project-dir>/specs/data_sample.jsonl` (`data-inspection.md`):

| Placeholder | Value |
| --- | --- |
| `[GROUP_PATH]` | Dotted path to the field naming the row's group, e.g. `metadata.original_record.task_name`. The grouping column is the one the bar's metric averages over, as the metric plan states it |
| `[SUBSET_PATH]` | Dotted path to the field naming the subset a group belongs to, e.g. `metadata.original_record.domain`. Replace the quoted token with `""` when every group forms one set, which leaves the metric names unprefixed |
| `[TRUE_LABEL_PATH]` | Dotted path to the true label: `target`, unless the true label is another column of the dataset row, e.g. `metadata.original_record.label`. A true label that is itself the JSON object `[ANSWER_KEY]` reads is read through that key, and a number or boolean reads as its text |
| `[PREDICTED_LABEL_PATH]` | Dotted path to the model's answer: `output` |
| `[ANSWER_KEY]` | The key the label sits under when the model answers with a JSON object, e.g. `label`, as the output format in `<project-dir>/specs/data_description.md` or the authored prompt (`system-prompt-decision.md`) states it; `""` when the answer is the bare label. Under a key the label is a string: an answer whose label is a number or a boolean is no label. An answer in another format, such as a tag or a delimiter, takes `""`, with the reader of the model's answer extended to pull the label out: `_label` in the aggregator, in its branch for a prediction (`gold=False`), and `_answer` in the single-pass check |

## Step 2: Write the smoke-test samples

Write at least 20 records to `<project-dir>/specs/aggregator_samples.jsonl`, one JSON object per
line, each carrying the fields the placeholders name. Take them from
`<project-dir>/specs/data_sample.jsonl` where it holds the true labels, write each prediction in
the output format the run will produce, and include some wrong predictions. For the
classification pair give every label in the label set and at least one prediction that is no label
at all — that one counts as a miss of its true class, so it changes every ratio it enters.

For the grouped pair the records cover at least two groups of different sizes and different
accuracies, and, when `SUBSET_PATH` is filled, every subset the bar reads and any other the data
sample shows, so the mean over groups differs from the mean over samples and each subset's metrics
are exercised. Each answer is in the format the run will produce: the JSON object `ANSWER_KEY`
reads when it is filled, with at least one answer that holds no such object, and the bare label
when it is not.

## Step 3: Validate before anything is uploaded

```bash
python3 <skill-root>/references/eval-criteria/scripts/validate_aggregator.py \
    --aggregator <project-dir>/scripts/aggregator.py \
    --samples <project-dir>/specs/aggregator_samples.jsonl \
    --single-pass <project-dir>/scripts/aggregator_single_pass.py
```

A sandbox package the aggregator imports (numpy, pandas, scipy, sklearn) has to be importable by
the interpreter that runs the validator, which runs both files with `python -I`: that ignores
`PYTHONPATH` and user-site installs. The validator never installs anything. When one is missing it
says so and stops; ask the user whether they will install it in their own environment or want an
aggregator that uses only the standard library.

The validator runs the aggregator and the single-pass check each as its own process,
isolated from the project directory and the user's environment, checks every import against what
the sandbox has, holds `compute`'s result to a contract at least as strict as the service's —
where the service drops one offending metric and keeps the rest, the validator fails — and fails
when another batch size, another sample order or the single-pass check gives a different result.
Fix what a failing check names and run it again.

Continue only when every check passes **and** the printed values match the records written in
Step 2. For the classification pair compare `samples_counted` and `samples_unparsed`: a wrong
field path, or outputs that are not bare labels, still exits 0, with every sample skipped or
unparsed. For the grouped pair compare those two counts, and also work out by hand, from the
records, the accuracy of one group that holds an answer naming a wrong label, and compare it with
the printed `accuracy_<group>`. A wrong `ANSWER_KEY` still exits 0, with every sample counted and
every accuracy 0, or, when the true label is that JSON object too, with every sample skipped. A
`TRUE_LABEL_PATH` that points at the model's answer exits 0 with every answer that names a label
counted right.

The printed names are the ones the entry's `OutputMetrics` chooses from (Step 5). For the grouped
pair, declare the subset metrics the bar reads, and an `accuracy_<group>` name only when the
Step 2 records hold every group of the dataset, and as that run prints it. After a later edit, pass every printed name
back, comma-separated, as `--expect-metrics "<all printed names>"`: it fails unless the aggregator
returns exactly that set.

Then record the three files: run the writer (`../../directory-management/overview.md` § *Run
Log*) with `--kind artifact --step derive-evaluation-criteria --iteration 0 --status validated`
and `--bind aggregator=<project-dir>/scripts/aggregator.py --bind
single_pass=<project-dir>/scripts/aggregator_single_pass.py --bind
samples=<project-dir>/specs/aggregator_samples.jsonl`, which records the path and sha256 of each
file as validated and prints the entry's `id`. The `validated` status keeps the entry apart from
the step's data-sample entry.

## Step 4: Persist the aggregator

The aggregator, the single-pass check and the samples file stay in the project directory as the
provenance of what was validated. The job reads the aggregator from S3, under a key carrying the
criteria name and version, so a registered criteria version never points at an object that later
changes. `<bucket>` and `<prefix>` come from the project's S3 prefix (`data-inspection.md`
Step 3).

Confirm the key is free before overview Step 5's card is shown, so the card carries a free key,
and never overwrite an object there:

```bash
aws s3api list-objects-v2 --bucket <bucket> \
    --prefix <prefix>/aggregators/<criteria-name>/v<version>/aggregator.py \
    --query "Contents[?Key=='<prefix>/aggregators/<criteria-name>/v<version>/aggregator.py'].Key"
```

The listing prints `null` or `[]` when the key is free (`None` or nothing in text output). An
`AccessDenied` is a missing grant (`criteria-permissions.md`), not a free key. The key in the
listing means an aggregator was already uploaded under that name and version: take the next
version (`evaluation-criteria-schema.md` § *Versioning*) and list its key, so the card shows a
free one. The exception is this version's own upload from an import Hub rejected
(`troubleshooting.md`), when this version's criteria file already names the key: that object
stays as it is, and the upload below is skipped.

After the card is approved, upload only what the Step 3 entry binds. Run the writer's `verify
--project-dir <project-dir> --entry <id>`: it exits 0 when the three files are unchanged, and 3
when one changed since validation, in which case run Step 3 again first. Then list the key once
more — a key taken since the card returns to the card with the next version — and upload:

```bash
aws s3 cp <project-dir>/scripts/aggregator.py s3://<bucket>/<prefix>/aggregators/<criteria-name>/v<version>/aggregator.py
```

The upload is part of overview Step 5's approved write. A changed aggregator is a new criteria
version under its own key; a version that changes only a threshold keeps the `Reference` it
already has and uploads nothing. A criteria that takes another name after the upload
(`registration.md`) uploads the aggregator again under that name's key. Grants:
`criteria-permissions.md`.

## Step 5: Attach it to the criteria

The entry's `Name`, `OutputMetrics` and condition are drafted at overview Step 3, and its
`Reference` is the S3 URI of the key Step 4 confirmed free. It declares, of the names Step 3
printed, the ratio metrics the bar reads, since a condition can read only a declared name. Its
`Name` is a short `snake_case` identifier for the whole entry, because every metric is read under
it; `evaluation-criteria-schema.md` § *Fields* lists the names it cannot take. `Direction` is set
once, on the entry, for every metric it declares, because an `OutputMetrics` record takes only a
`Name` and an optional `Description`: `higher_is_better` for the templates' ratio metrics, which
all improve as they rise. The counts (`samples_counted`, `samples_skipped`, `samples_unparsed`,
and the grouped pair's `<subset>_groups`) do not move that way, so leave them undeclared and read
them from the run summary. The entry below declares two names:

```json
{"Name": "triage", "AggregationType": "custom", "Direction": "higher_is_better",
 "Aggregator": {"Reference": "s3://<bucket>/<prefix>/aggregators/clinical-triage-bar/v1.0.0/aggregator.py"},
 "OutputMetrics": [{"Name": "macro_f1"}, {"Name": "recall_emergency"}]}
```

The bar reads them in a `BenchmarkPassConditions` condition (`cel-expression-guide.md`) with the
metric plan's thresholds, a macro bar and a floor per class together:
`triage.macro_f1 >= 0.80 && triage.recall_emergency >= 0.95`. The grouped pair names its subset
metrics after the subset values it read, so a bar on one subset reads
`legal.in_domain_macro_accuracy > 0.90`. A label with no true sample reports
recall `0.0`, so a bar on its recall fails until the evaluation data carries one. A metric the
aggregator returns that `OutputMetrics` omits is still written to the run summary, in the job's S3
output (§ *Reading the results*), but no condition can read it.

## Reading the results

The run summary reports each metric as `aggregation.<Name>.<metric>`
(`../../model-evaluation/references/eval-criteria-input.md` Step E). Read `samples_skipped` and
`samples_unparsed` before reporting a verdict: they say how much of the run the metrics cover.

When the aggregation fails, the run summary carries `aggregation.<Name>.error` as
`<Code>: <message>` instead, and the job still succeeds. Every benchmark condition that reads the
aggregation is then not evaluable rather than failed, so the verdict is `NOT_EVALUABLE` unless
another condition fails, which fails the criteria. A metric the aggregator did not return leaves
the conditions that read it not evaluable in the same way. Where the service checks the aggregator
before inference, the job fails instead, with no run summary, when no run could get past the
aggregator (`ScriptNotReadable`, `ScriptImportFailed`, `ContractViolation`): the job's
`FailureReason` carries the `<Code>: <message>`. A fix to the aggregator is a new criteria version
(Step 4) and another run; the registered version keeps the object it names.

| `<Code>` | Fix |
| --- | --- |
| `ScriptNotReadable` | The object is not there, or the job's execution role lacks the read (Step 4) |
| `ScriptImportFailed` | The aggregator raised while being imported; Step 3 reports the same failure, since the interpreter it hands the file to imports it first |
| `ContractViolation` | `init`, `update` or `compute` is missing or takes other parameters, or `compute` did not return a list, or returned no valid metric; the validator's `functions` and `metrics` checks cover each case |
| `ScriptFailed` | `init`, `update` or `compute` raised; the message names the function, and for `update` how many samples it had processed |
| `Timeout` | The aggregator did not finish within the service's limit; do less per sample |
| `NoResult` | The process ended without a result, which is what exhausting the sandbox's memory looks like; hold less state |
| `NoSamples` | No sample was scored, so there was nothing to aggregate; read the run's scoring errors |
| `NoOutputLocation`, `InputNotWritable`, `InputNotReadable` | The samples could not reach the sandbox; check the job's output path and the role's access to it |
| `SandboxUnavailable`, `InternalError` | The service could not run the aggregator. This is the service or the confirmed account and region rather than the aggregator, so confirm they run custom aggregations (`troubleshooting.md`); a retry does not always clear it |
| Any other code | Report the code and message as the run gave them, and treat the metrics as missing |
