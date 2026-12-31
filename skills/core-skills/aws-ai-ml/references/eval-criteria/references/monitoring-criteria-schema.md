# Monitoring Criteria Schema

Online monitoring (`../../model-deployment/references/model-monitoring/`) scores each sampled trace
against a monitoring criteria: an `AWS/EvaluationCriteria` document in schema v0.1.0
(`evaluation-criteria-schema.md`) with scorers and per-sample conditions only, the part of that
schema online evaluation runs on live traffic.

This skill writes a monitoring criteria only for a monitoring configuration: when a monitoring
workflow asks for one to be authored (the overview's Step 0), and when the registered-criteria route
changes one a configuration reads. Its file is
`specs/monitoring-criteria/<hub>/<content-name>/monitoring_criteria_v<version>.json` and its
registration step is `register-monitoring-criteria`, so registering it does not make it the project
evaluation bar (`registered-criteria-route.md` § Eligibility for selection). The import is the same
`../code_templates/import_evaluation_criteria.py`.

## Definition

A monitoring criteria is a v0.1.0 `CustomBenchmark` with one or more scorers, each naming one
`Evaluator` or `BuiltInEvaluator` (the skill authors one scorer), and one or more
`PerSamplePassConditions` entries, each boolean, under `evaluation-criteria-schema.md`'s field
rules. It has no `MetricAggregations`, `DerivedMetrics`, `BenchmarkPassConditions` or
`PublicBenchmark`, which are computed or decided over a whole evaluation run, and no
`OutputDataConfig`, which can send results where this skill's monitoring reads do not look. A
`Dataset` is allowed; the dataset it names was used to calibrate the criteria for the user's use
case.

```json
{"SchemaVersion": "0.1.0", "DisplayName": "support-bot-p-1a2b3c4d5e6f-live-quality",
 "Description": "Answers have no logical gaps or contradictions. Prompt condition: none.",
 "CustomBenchmark": {"Scorers": [{"BuiltInEvaluator": "Builtin.Coherence"}]},
 "PerSamplePassConditions": [{"Name": "coherent_answer", "Language": "CEL", "ReturnType": "boolean", "Value": "coherence >= 3.0"}]}
```

Its conditions read each scorer's outputs for one trace by their own names: an `Evaluator`'s declared
`OutputMetrics` or a built-in's metric (`cel-expression-guide.md` § The three condition levels; for
a built-in the skill writes the metric's name, as `coherence >= 3.0` above). A built-in scorer
names no judge (`evaluation-criteria-schema.md` § Fields); `evaluator-resolution.md`
§ LLM-as-Judge says which judge grades it online.

The service creates or updates a configuration without checking its criteria for aggregations or
benchmark conditions, and every run of a criteria that has them can then fail. So
`../../model-deployment/scripts/criteria_validation.py` applies this definition before a
configuration is created or switched to a criteria.

## Checks Before the Summary

Live traffic has no reference answers. A built-in's metric needs none; an `Evaluator`'s metric needs
one unless `RequiresGroundTruth` is false on its `OutputMetrics` entry or, with no value there, on
the evaluator document. Online evaluation does not run a scorer whose metrics all need one, and
never decides a condition that reads such a metric.

Before the summary that approves monitoring with a criteria (Step 2 of `create-workflow.md`, Step 2
of `change-workflow.md` for a criteria switch or a bar change, both in
`../../model-deployment/references/model-monitoring/`, or Step 7 of
`../../model-deployment/references/shadow-test/start-workflow.md`), the agent reads each `Evaluator`
scorer's own Hub document, as `evaluator-resolution.md` reads an evaluator the user already has, and
checks the criteria:

- **No scorer runs, or every condition reads a metric that needs a reference answer:** the criteria
  is not eligible, since no run of it can decide a trace. Set it aside as Step 1 of
  `../../model-deployment/references/model-monitoring/create-workflow.md` does.
- **Some condition reads a metric that needs a reference answer:** a finding. That condition is
  never decided.
- **A `RewardFunction` scorer's Lambda source is not in the project directory, or does not read the
  endpoint's span:** a finding. Online evaluation sends the Lambda that span for each live trace,
  not an evaluation job's dataset row
  (`../../model-evaluation/references/custom-lambda-scorer.md` § Online evaluation input), so such
  a Lambda may score every trace 0 or fail on every trace.

The summary names each finding and what keeping the criteria costs, and recommends authoring a
monitoring criteria from this one as § From an Evaluation Criteria does, which leaves the finding
out. The user confirms or declines in the yes the summary already asks for. On a confirm, authoring
runs from the overview's Step 0, and the summary is shown again with the criteria its Step 5 card
approves; on a decline, the yes goes on with this one, and the reference-answer row of
`../../model-deployment/references/model-monitoring/create-workflow.md` Step 4 does not ask again.

## From an Evaluation Criteria

An evaluation criteria (`evaluation-criteria-schema.md`) states a benchmark's bar, usually with
aggregations and benchmark conditions, which online evaluation cannot decide on a live trace. A
monitoring criteria is authored from it in place of overview Steps 1–4, under a content name of its
own, so the project evaluation bar's name gets no monitoring version:

- **Scorer:** a scorer of the evaluation criteria with a metric that needs no reference answer
  (§ Checks Before the Summary), kept as it is. A `RewardFunction` qualifies only when its Lambda
  source is in the project directory and reads the endpoint's span. With several qualifying
  scorers, recommend the one the pass conditions read and confirm it on the Step 5 card.
- **Conditions:** the per-sample conditions that read that scorer's metrics alone, and only metrics
  that need no reference answer, as written. With none, the Step 5 card asks the user for the bar.
- **Aggregations, derived metrics and benchmark conditions** do not carry. A benchmark condition on
  the `mean` of a per-sample condition that carries is a bar on the pass rate: say so, and that a
  quality alarm can watch the pass rate (`../../model-deployment/overview.md` Step 7G).

The Step 5 card shows the scorer and the conditions as the recommendation to confirm, and names
every condition left out and why. It says that monitoring scores live traffic without reference
answers, so its pass rate is not the evaluation's. When no scorer qualifies (a `PublicBenchmark`, or
metrics that all need reference answers), recommend a built-in evaluator
(`../../model-evaluation/references/llmaaj-builtin-evaluation.md`) for the quality the criteria
measures, confirm it on the card, and ask there for its bar; the benchmark route does not apply.
A bar the card asks for is not approved by the answer: show the card again with the resulting
condition.
