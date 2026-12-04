# EvaluationCriteria Schema

The `EvaluationCriteria` entity captures a project's quality bar. It matches the
SageMaker Hub `AWS/EvaluationCriteria` JsonDoc SubType, schema v0.1.0, selected by the
entity's `SchemaVersion: "0.1.0"`. The skill writes it as a version-suffixed
`specs/evaluation_criteria_v<version>.json` and registers it in Hub via `ImportHubContent`
(generated from `code_templates/import_evaluation_criteria.py`) for every benchmark type. The
file's shape **is** the Hub `JsonContent` shape, so the import is a lift-and-shift.

One criteria is one benchmark, scored by one or more scorers, with its bar at three levels:

1. **`PerSamplePassConditions`** decide whether each sample passes, from the scorers' metrics.
2. **`MetricAggregations`** aggregate per-sample values (scorer metrics or per-sample
   conditions) over the samples into a named value with a built-in type, or run the project's own
   aggregator over every sample (`custom-aggregation.md`).
3. **`BenchmarkPassConditions`** decide whether the criteria passes, once over all the samples,
   from the aggregations and the means of the per-sample values.

`DerivedMetrics` compute numbers from the aggregations, such as a ratio of two sums; the run
reports them like aggregations, and benchmark conditions can read them.

## Source of Truth

Which copy is authoritative depends on registration: once a criteria is imported
into Hub, Hub is the authoritative copy for every evaluator type.

| Evaluator type | Authoritative copy | Role of the criteria file |
|---|---|---|
| **Custom scorer** (a `CustomBenchmark` the customer authors; its scorer is an `Evaluator` — an `AWS/Evaluator` hub-content ARN — or a `BuiltInEvaluator` — a `Builtin.*` identifier) | **Hub.** Read it with `aws sagemaker describe-hub-content`. | Input to the import, then advisory. Never read it as the bar. |
| **Public benchmark** (`PublicBenchmark` — a platform benchmark id) | **Hub.** Imported and read back the same way (see `evaluator-resolution.md`). | Input to the import, then advisory. |

So there is exactly one authoritative copy per criteria, and no reconciliation
between the two. A registered criteria is read back from Hub by its read
coordinates (region + account + name + version + endpoint), resolved at read time rather than
cached anywhere. Nothing holds a second copy of the criterion, so the entity cannot be
duplicated and cannot drift.

**Why coordinates rather than the `HubContentArn`.** No Hub read (`DescribeHubContent`, `ListHubContentVersions`) takes a hub-content ARN; the
tagging operations take one as a resource ARN, and lineage listings as a `SourceUri`. `DescribeHubContent` is keyed by `HubName` + `HubContentType` +
`HubContentName` (+ optional `HubContentVersion`), and its `HubName` accepts a hub name
or a *hub* ARN — not a hub-content ARN. For an ARN, the registered-criteria route's § Read the registered version owns the coordinate extraction.
For a criteria file, `../../model-evaluation/references/eval-criteria-input.md` Step A selects its
recorded registration or resolves the AI Registry hub. The account and region come from the
verified environment (`troubleshooting.md` § Account and region).

Field names are **PascalCase**, matching the Hub schema exactly.

## Entity Shape

A custom benchmark with one scorer (more scorers are more entries in `Scorers`):

```json
{
  "SchemaVersion": "0.1.0",
  "DisplayName": "clinical-triage-p-1a2b3c4d5e6f-bar",
  "Description": "Quality bar for the clinical triage model. Prompt condition: canonical.",
  "CustomBenchmark": {
    "Scorers": [
      {"Evaluator": "arn:aws:sagemaker:us-west-2:123456789012:hub-content/BFL367P87LV0ICKOM9N32ML52H3975U4B5A32J8KFF8BFB26O7N0/JsonDoc/clinical-triage-p-1a2b3c4d5e6f-scorer/1.0.0"}
    ]
  },
  "PerSamplePassConditions": [
    {"Name": "correct", "Language": "CEL", "ReturnType": "boolean", "Value": "accuracy >= 1.0"},
    {"Name": "no_critical_miss", "Language": "CEL", "ReturnType": "boolean", "Value": "critical_miss <= 0.0"}
  ],
  "MetricAggregations": [
    {"MetricName": "accuracy", "Name": "accuracy_mean", "AggregationType": "mean", "Direction": "higher_is_better"},
    {"MetricName": "critical_miss", "Name": "critical_miss_rate", "AggregationType": "mean", "Direction": "lower_is_better"}
  ],
  "BenchmarkPassConditions": [
    {"Name": "quality_bar", "Language": "CEL", "ReturnType": "boolean", "Value": "accuracy_mean >= 0.85 && critical_miss_rate <= 0.015"}
  ]
}
```

A built-in scorer is a `{"BuiltInEvaluator": "Builtin.Correctness"}` entry in `Scorers`. A public benchmark names the benchmark instead of a `CustomBenchmark`; it
emits a primary per-sample metric (`accuracy` for `mmlu_pro` and `gpqa_diamond`), read as its
mean at the benchmark level, so a bar on it is one benchmark condition:

```json
{
  "SchemaVersion": "0.1.0",
  "DisplayName": "mmlu-pro-p-1a2b3c4d5e6f-bar",
  "PublicBenchmark": {"BenchmarkId": "mmlu_pro"},
  "BenchmarkPassConditions": [
    {"Name": "accuracy_bar", "Language": "CEL", "ReturnType": "boolean", "Value": "accuracy >= 0.70"}
  ]
}
```

To name the overall accuracy explicitly — for a leaderboard, or to match the custom-benchmark
form — add a `MetricAggregations` entry that means `accuracy` into `benchmark_accuracy` and gate
`benchmark_accuracy` instead; `benchmark-route.md` authors this form.

## Fields

| Field | Required | Notes |
|---|---|---|
| `SchemaVersion` | Yes | The literal `"0.1.0"`. It selects this schema; Hub validates a document without it against another version. |
| `DisplayName` | No | 1–255 chars, for people browsing the Hub. The skill sets it to the criteria name, the `HubContentName` below, so the file names its bar. |
| `Description` | No | Free text, up to 1024 chars. Carries the prompt condition (overview Step 5). |
| `CustomBenchmark` | one of | `{"Scorers": [...]}`, optionally with a `Dataset` (`DatasetArn` or `S3Uri`). 1–20 scorers, each listed once, of which at most 5 are `RewardFunction` and `RewardPrompt` evaluators combined (§ *Constraints*); every scorer grades the same model responses. The skill writes no `Dataset`: the evaluation job takes its dataset from its own parameters. |
| `CustomBenchmark.Scorers[].Evaluator` | one of | Versioned HubContentArn of an `AWS/Evaluator` v2.1.0 entity (RewardFunction / RewardPrompt) that declares `OutputMetrics`, pattern `^arn:aws...:sagemaker:<region>:<account>:hub-content/<hub>/JsonDoc/<name>/<x.y.z>$`, in the hub the criteria is imported into. Resolving it is covered in `evaluator-resolution.md`. |
| `CustomBenchmark.Scorers[].BuiltInEvaluator` | one of | Identifier of a SageMaker built-in evaluator, pattern `^Builtin\.[A-Za-z][A-Za-z0-9_]*$` (e.g. `Builtin.Correctness`). Expressions reference its metric by the metric's name (`correctness`) or by the identifier (`Builtin.Correctness`). A scorer names no judge model: Hub rejects a scorer that sets `JudgeModels`. Which judge grades a built-in is in `evaluator-resolution.md` § LLM-as-Judge. |
| `PublicBenchmark` | one of | `{"BenchmarkId": "<id>"}`, one of the benchmarks the evaluation job supports (`evaluator-resolution.md` § Public Benchmark). Each emits a primary per-sample metric (`accuracy` for `mmlu_pro` and `gpqa_diamond`, 1 correct, 0 otherwise). It needs reference answers, so it runs only offline. |
| `PerSamplePassConditions` | No | 1–20 pass conditions. A sample passes when all of them pass. Each sees only the scorers' metrics. |
| `MetricAggregations` | No | 1–50 entries, each with `Name` (a new identifier), `AggregationType` (`mean`, `median`, `min`, `max`, `sum`, `count`, `stddev`, `precision`, `recall`, `f1`, `balanced_accuracy`, `auroc` or `custom`), `Direction` (`higher_is_better` / `lower_is_better`) and an optional `Description`. A `Name` cannot reuse a per-sample condition's or a scorer metric's name, or a name the run records itself: `criteria_passed`, `model_requests`, `request_latency_<stat>_s`, or a token-usage name such as `total_cost_usd`. The other fields depend on the type (below). |
| `MetricAggregations[].Aggregator` | with `custom` | `{"Reference": "s3://<bucket>/<key>.py"}`, the aggregator script in the job's account, up to 1024 chars. Hub checks the URI's shape only; the aggregator is read as the job's execution role. `custom-aggregation.md` owns authoring, validating, uploading and reading it. |
| `MetricAggregations[].OutputMetrics` | with `custom` | 1–200 `{"Name", "Description"?}` entries naming the metrics the aggregator returns, each `Name` an identifier of at most 64 characters and unique in the entry. |
| `DerivedMetrics` | No | 1–50 entries `{"Name", "Language": "CEL", "ReturnType": "double", "Value"}`, with optional `Description` and `Direction`: a number computed once from the aggregations, the per-sample values (each read as its mean) and the derived metrics listed before it, and reported like an aggregation. An expression that cannot be computed (a value it reads has none, a division by zero, a result that is not finite) leaves the metric without a value, so a condition on it is not evaluable. |
| `BenchmarkPassConditions` | No | 1–20 pass conditions. The criteria passes when all pass, fails when any fails, and is not evaluable when one cannot be computed. Without them the run reports scores and the sample pass rate with the verdict `NONE`. Each sees the aggregations, the derived metrics and every per-sample value as its mean. |

`MetricAggregations` types:

| `AggregationType` | Fields | Computes |
|---|---|---|
| `mean`, `median`, `min`, `max`, `sum`, `count`, `stddev` | `MetricName`: a scorer metric or a per-sample condition | the reduction of that value over the samples that have it |
| `precision`, `recall`, `f1` | the prediction, `PredictionMetricName` or `Prediction` (exactly one); the reference, `ReferenceMetricName` or `Reference` (optional); `Average` `macro` (default), `weighted`, `micro`, `binary` or, with `LabelType` `multi`, `samples`; `PositiveLabel` (required for `binary`); `Labels`, 2–100 classes (optional); `LabelType` `single` (default) or `multi` | the metric over every sample's predicted and reference class, or set of classes |
| `balanced_accuracy` | the prediction and the reference as above, `Labels` | the mean recall over the classes |
| `auroc` | `Average` `binary` with `PositiveLabel` and `ScoreMetricName`; or `macro` / `weighted` with `ClassScoreMetrics`, one `{"Label", "MetricName"}` per class (at least 2) | the area under the ROC curve from the per-sample scores |
| `custom` | `Aggregator`, `OutputMetrics` | the metrics the aggregator returns, read as `<Name>.<metric>` |

Every type but `custom` also takes:

- `Where`: a boolean CEL expression over the sample's metrics and its top-level dataset fields as
  `row.<field>` (`row.prompt_type == 'safe'`). Only the samples it is true for are aggregated.
- `GroupBy`: a selector (below) naming each sample's group. The aggregation is computed per group,
  each group reported as `<Name>.<group>`, and its own value combines the groups as `GroupAverage`
  says: `macro` (default, every group counts the same) or `weighted` (by samples). A sample
  without a group is left out; more than 100 groups leave the aggregation without a value. A
  condition reads the combined value, not a group's.

A selector (`Prediction`, `Reference`, `GroupBy`) is exactly one of:

- `{"Metric": "<name>"}`: a per-sample metric, as `PredictionMetricName` names one.
- `{"Field": "row.<path>"}` or `{"Field": "reference.<path>"}`: a field of the dataset row, or of
  the sample's reference answer read as JSON.
- `{"Response": "$.<path>"}`: a field of the model's response read as JSON, the whole response or
  the one Markdown code block it holds.

A path is dot-separated keys, each optionally followed by `[<index>]` (`ticket.priority`,
`labels[0]`). A string, a whole number or a boolean is a label; a missing field, another type, or
a response that is not JSON is no label, which for a prediction is a miss.

The prediction is the per-sample predicted class (a Lambda scorer's `label`, a categorical
`RewardPrompt` metric, an evaluator's numeric class code, or a selector). The reference class is
the sample's reference answer unless `ReferenceMetricName` or `Reference` names another. Classes
are compared with surrounding whitespace removed and case ignored, and a whole number is its
integer. A sample whose prediction is `""`, or a number that is not whole, counts as a miss of its
reference class; a sample without the prediction metric, or with no reference class, is not
counted. With `Labels`, a prediction outside them is a miss and a sample whose reference is outside
them is not counted; without `Labels`, the classes are every class seen as a prediction or a
reference. With `LabelType` `multi`, the prediction and the reference are lists of strings: a
prediction that is not a list is an empty set, a reference that is not a list leaves the sample
out, and a list item that is not a string counts for no class. A built-in scorer's score is not a
prediction. A classification aggregation needs a `CustomBenchmark`.

A `MetricName`, `PredictionMetricName` or `{"Metric": ...}` names one scorer's metric as
`<scorer>.<metric>` when more than one scorer emits it, the scorer being a built-in evaluator's
task name (`refusal.judge_label`). Conditions, `Where` and derived metrics read bare names only.

A pass condition is `{"Name", "Language", "ReturnType", "Value"}`: `Name` is an identifier
(letters, digits and underscores, not starting with a digit, not a CEL reserved word),
`Language` is `CEL`, `ReturnType` is `boolean`, and `Value` is the CEL source, 1–4096 chars
(`cel-expression-guide.md`).

The criteria's identity is its Hub content name, set at the first import and fixed after it:
every version keeps the same `HubContentName`, and `DisplayName` is only a label.

| Name | Rule |
|---|---|
| `HubContentName` | The criteria name. Max 63 characters, pattern `[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}`, set through `registration.md` Step 6b's placeholder row. Results qualify the criteria's condition and aggregation names by it. When a SageMaker Project is active, put its project id in the name (`clinical-triage-p-1a2b3c4d5e6f-bar`). A project id is `p-` plus 12 characters. When the name is longer than 63 characters, the `HubContentName` cap, shorten the use-case part and keep the id. The AI Registry hub is shared by every project in the account, so a name without the id collides with another project's bar under the same name, and an import on that name adds a version to the other project's bar (`registration.md` Step 6a). The evaluator name follows the same convention and ends with `-scorer`, and the scorer Lambda name is that evaluator name behind the `SageMaker-evaluator-` prefix (`model-evaluation/references/create-reward-function.md` Step 5). |

The schema sets `additionalProperties: false` at every level — no top-level `version`
field (versioning is the Hub `HubContentVersion`), no `Criteria` list and no `Expression` object.

## Constraints

- **One benchmark.** Exactly one of `CustomBenchmark` or `PublicBenchmark` (schema `oneOf`).
- **Metric names are unique across scorers.** A name that two scorers emit cannot be read by its
  bare name: conditions, `Where` filters and derived metrics cannot read it at all, and an
  aggregation's fields read it only as `<scorer>.<metric>`. Every built-in evaluator emits
  `judge_label`, so with two or more built-in scorers it is read only as `<task>.judge_label`, in
  an aggregation.
- **At most 5 `RewardFunction` and `RewardPrompt` scorers combined.** Built-in evaluators do not
  count. A `RewardPrompt` evaluator declares one metric, `number` or
  `categorical`.
- **Expression size.** Every condition and derived metric is at most 4,096 characters, and a
  criteria holds at most 50 aggregations and 50 derived metrics.
- **Names resolve.** Every name an expression or an aggregation references is a scorer's
  `OutputMetrics` name, a built-in evaluator's metric, a public benchmark's `accuracy`, a
  per-sample condition (for aggregations and benchmark conditions), or an aggregation or derived
  metric (for benchmark conditions and later derived metrics). A custom aggregation's metrics resolve only as `<Name>.<metric>` and only
  in a benchmark condition, and only when its `OutputMetrics` declares the metric — Hub rejects a
  condition that reads one it does not. A condition referencing another condition at the same
  level, or itself, is an error.
- **CEL only.** Every condition and `Where` is boolean CEL (`ReturnType` `boolean`), and every derived metric is CEL returning a number (`ReturnType` `double`).
- **Schema enforcement.** The SageMaker Hub validates this
  entire schema on `ImportHubContent` (required fields, `additionalProperties: false`, the
  `oneOf` choices, the name and ARN patterns, the enums) and reads every scorer `Evaluator`:
  it rejects one that declares no `OutputMetrics`, or one in a different hub — returning a
  `ValidationException` the agent can fix. Conform the file to this document as you write it.
  Every benchmark type is imported into Hub, so this validation applies to all of them.
- **Scorer evaluators live in the criteria's hub.** `Evaluator.create` registers the skill's
  evaluators in the AI Registry hub, so the criteria is imported into that same hub
  (`registration.md` Step 6b). The ARN must come from an **executed** `Evaluator.create`
  (`evaluator-resolution.md`); never compose it.
- **Offline and online.** An evaluation job runs every level. Online evaluation of live traffic
  runs only scorers and `PerSamplePassConditions` that need no reference answer, and no criteria
  with another level or a `PublicBenchmark` (`monitoring-criteria-schema.md`).
- **Versions are immutable.** Re-importing a `HubContentName` at an existing
  `HubContentVersion` fails with `ResourceInUse`, so `ImportHubContent` is not idempotent and
  a retry must bump the version (`troubleshooting.md`). Passing `--hub-content-version` at read
  time is what pins a run to the exact bar that was authored — Hub's `latest` moves when a newer
  version is imported.

## Versioning

Versioning lives on the Hub, not in the entity (`SchemaVersion` is the schema's version, not the
bar's):

- Criteria file: written as `specs/evaluation_criteria_v<version>.json` (one file per
  version, e.g. `evaluation_criteria_v1.0.0.json`). Updates write a new version-suffixed
  file rather than overwriting, so each bar stays inspectable and maps 1:1 to its
  `HubContentVersion`.
- Hub: pass `HubContentVersion` (e.g. `1.0.0`, then `2.0.0`) on each `ImportHubContent`
  call. For a registered-criteria change, its route chooses the output directory and next version.
- Read: `../../model-evaluation/references/eval-criteria-input.md` Step A owns selection of the exact registered version; `registered-criteria-route.md` owns the Hub read. An update approves new coordinates and imports a new version.
