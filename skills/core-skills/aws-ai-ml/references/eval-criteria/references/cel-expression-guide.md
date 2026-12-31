# CEL Expression Guide

Pass conditions, `Where` filters and derived metrics use [Common Expression Language
(CEL)](https://github.com/google/cel-spec). Every condition and `Where` is a boolean CEL
expression (`ReturnType` `boolean`); every derived metric is a numeric one (`ReturnType` `double`).
The skill writes a deliberately small subset so expressions stay easy to author, read, and
self-check before persisting.

## The three condition levels

A criteria (`evaluation-criteria-schema.md`) decides at three levels, and each level sees
different names:

| Level | Decides | Names it can reference |
|---|---|---|
| `PerSamplePassConditions` | Whether one sample passes: all of them must pass | Every scorer's metrics for that sample (their `OutputMetrics` names, or a built-in evaluator's metric by its name or its `Builtin.*` identifier) |
| `MetricAggregations` (not an expression) | A named value over all samples: a reduction of a scorer metric or a per-sample condition, a classification metric over the samples' predicted classes (`evaluation-criteria-schema.md` § *Fields*), or the metrics a `custom` aggregation's aggregator computes jointly over the samples (`custom-aggregation.md`) | The scorer metrics and per-sample conditions its fields name; a `custom` entry names none and declares its `OutputMetrics` |
| `MetricAggregations[].Where` | Which samples an aggregation reads | The sample's metrics and its top-level dataset fields as `row.<field>` |
| `DerivedMetrics` (numeric) | A named number over all samples, reported like an aggregation | The aggregations by `Name`, any scorer metric or per-sample condition as its mean, and the derived metrics listed before it |
| `BenchmarkPassConditions` | Whether the criteria passes, once over all samples: all of them must pass | The aggregations and derived metrics by `Name`, a custom aggregation's metrics as `<Name>.<metric>`, and any scorer metric or per-sample condition, which means its mean over the samples |

A condition cannot reference another condition at its own level, or itself. A metric name that two
scorers emit is read only by an aggregation's fields, as `<scorer>.<metric>`. An aggregation's or
derived metric's `Name` cannot reuse a per-sample condition's or a scorer metric's name.

A boolean aggregates as 1 for true and 0 for false, so the `mean` of a per-sample condition is
the share of samples that passed it and its `sum` is how many passed. The `mean` of a scorer
metric is that metric's average (for example `correctness_mean`, the mean judge score), not a
pass rate. A sample a scorer failed on has none of that scorer's metrics, so it is left out of
their aggregations (a custom aggregation's aggregator decides for itself, `custom-aggregation.md`); `count` is the number
of samples with a value.

Where the bar sits: a per-sample threshold ("this answer is correct") goes in
`PerSamplePassConditions`; a threshold on a rate or a mean ("85% of answers are correct",
"mean accuracy is at least 0.85") goes in `BenchmarkPassConditions`. Only
`BenchmarkPassConditions` decide the verdict; without them the run reports scores and the
sample pass rate with no verdict.

Name the criteria's overall-accuracy aggregation `benchmark_accuracy` by convention. When the
scorer emits `accuracy`, mean it; when it emits a different metric (an LLM-as-judge scorer's
`correctness`, a pass rate), mean that into `benchmark_accuracy` instead. A consistent name across
criteria lets a leaderboard reference one metric to compare candidates, regardless of which metric
each scorer emits.

## Names

Every condition and aggregation has a `Name`: letters, digits and underscores, not starting
with a digit, and not a CEL reserved word (`true`, `false`, `null`, `in`, `as`, `if`, `else`,
`for`, `function`, `return`, `var`, `while`, and the rest the schema lists). Use `snake_case`
names that say what they measure: `correct`, `accuracy_mean`, `correct_rate`, `quality_bar`.
Metric names come from the metric plan, character for character (`metric-derivation.md`
Step 4).

Dotted names: a custom aggregation's metric is read in a benchmark condition under the
aggregation's `Name`, as `triage.macro_f1`, its metric half one the entry's `OutputMetrics`
declares; a `Where` reads a dataset field as `row.<field>`; and an aggregation's fields read one
built-in scorer's metric as `<task>.<metric>` (`refusal.judge_label`). A built-in evaluator's
metric can also be named by its `Builtin.*` identifier.

## Supported Operators

| Category | Operators |
|---|---|
| Comparison | `>=`  `<=`  `>`  `<`  `==` |
| Arithmetic | `+`  `*`  `/` |
| Logical | `&&`  `\|\|` |
| Grouping | `(`  `)` |

**Operands** are the names the level can reference and numeric literals (e.g. `0.85`, `2.0`).
Write literals with a decimal point when they meet a division, so the arithmetic stays in
`double`.

**The division guard.** Division by zero gives `+inf` (`x / 0.0`), not an error, so guard a
ratio whose denominator can be zero:

- ✅ `tp + fn > 0.0 && tp / (tp + fn) >= 0.9`
- ❌ `tp / (tp + fn) >= 0.9` (passes when `tp + fn` is 0)

**Strings.** A `Where` or a per-sample condition compares a class with a quoted string literal
using `==`: a `row.<field>` (`row.prompt_type == 'unsafe'`) or a categorical metric
(`intent == 'refund'`). Classes compare exactly here, so write the literal as the data spells it.

**Ternary in a derived metric.** A derived metric whose denominator can be zero is left without a
value, so a condition on it is not evaluable. When the use case defines the value for that case,
write it with a ternary: `tp_sum + fn_sum > 0.0 ? tp_sum / (tp_sum + fn_sum) : 0.0`.

Anything else is outside the subset this skill authors: `!=`, `-`, `%`, ternary outside a derived
metric, string literals outside an `==`, function calls, and field access other than the dotted
names of § *Names*.
Tell the user, and offer an equivalent within the subset (for example `x <= 0.0` in place of
`x != 1.0` for a 0/1 metric).

## Examples

| Level | Expression | Meaning |
|---|---|---|
| per sample | `accuracy >= 1.0` | The sample's answer is fully correct. |
| per sample | `pii_miss <= 0.0 && format_valid >= 1.0` | No missed PII and a well-formed answer. |
| benchmark | `accuracy_mean >= 0.85` | Mean accuracy (a `mean` aggregation named `accuracy_mean`) is at least 0.85. |
| benchmark | `correctness_mean >= 0.90` | Mean judge score (a `mean` aggregation of an LLM-as-judge scorer's `correctness`) is at least 0.90. |
| benchmark | `correct_rate >= 0.90` | At least 90% of samples pass the per-sample condition `correct` (a `mean` aggregation of it). |
| benchmark | `accuracy_mean >= 0.85 && critical_miss_rate <= 0.015` | Both bars must hold. |
| benchmark | `queue_macro_f1 >= 0.85` | Macro F1 over the classes (an `f1` aggregation on `label`) is at least 0.85. |
| benchmark | `0.7 * accuracy_mean + 0.3 * f1_mean >= 0.8` | A weighted score is still a boolean comparison. |
| benchmark | `triage.macro_f1 >= 0.8 && exact_rate >= 0.7` | A metric of the custom aggregation named `triage`, alongside a `mean` aggregation. |
| `Where` | `row.prompt_type == 'unsafe'` | The aggregation reads only the rows whose dataset field `prompt_type` is `unsafe`. |
| `Where` | `refusal == 0.0` | The aggregation reads only the rows the Refusal judge scored as not refused. |
| derived | `2.0 * tp_sum / (2.0 * tp_sum + fp_sum + fn_sum)` | Micro F1 from three `sum` aggregations. |
| derived | `(t1_accuracy + t2_accuracy + t3_accuracy) / 3.0` | The mean of three per-task aggregations. |
| benchmark | `micro_f1 >= 0.6` | A derived metric, gated by its `Name`. |
| benchmark (public) | `benchmark_accuracy >= 0.70` | A public benchmark's accuracy: a `mean` aggregation of its per-sample `accuracy`. Gating `accuracy` directly works too, since a per-sample metric reads as its mean here. |

## Type Rules

- Every condition and `Where` returns a **boolean**: `ReturnType` is `boolean`, and Hub and the
  evaluation job reject any other. A derived metric returns a **number** (`ReturnType` `double`). A numeric expression is not a condition: `0.7 * accuracy_mean + 0.3 *
  f1_mean` alone is a number; compare it, as in `0.7 * accuracy_mean + 0.3 * f1_mean >= 0.8`.
- Comparison and arithmetic operands must be **numeric** (numeric literals, number metrics,
  aggregations, derived metrics, or a per-sample condition read as its mean at the benchmark
  level), except an `==` between a class and a string literal.
- Logical operators (`&&`, `\|\|`) require **boolean** operands (comparisons or other logical
  expressions).

## Validation Contract

Self-check every condition, `Where` and derived metric before persisting:

1. **Syntax** — the expression is well-formed CEL over names and numeric literals.
2. **Operator subset** — no operators outside the table above and the cases below it, and every
   ratio in a condition whose denominator can be zero carries the division guard.
3. **Type** — a condition or `Where` is a comparison or a logical combination of comparisons,
   with `ReturnType` `boolean`; a derived metric is arithmetic over numbers, with `ReturnType`
   `double`.
4. **Names** — every name the expression references is one the level can reference (§ *The
   three condition levels*): a scorer's declared `OutputMetrics` name, a built-in evaluator's
   metric, a public benchmark's `accuracy`, and at the benchmark level the aggregations, a custom
   aggregation's metrics among them as `<Name>.<metric>`. Every
   Every name an aggregation's fields reference (`MetricName`, `PredictionMetricName`,
   `ReferenceMetricName`, `ScoreMetricName`, each `ClassScoreMetrics` entry's `MetricName`, and a
   selector's `Metric`) is likewise a scorer metric, or, for `MetricName`, a per-sample condition.
   No bare name that a condition or an aggregation reads, a built-in metric such as `judge_label`
   included, is emitted by more than one scorer.
   Every condition and aggregation `Name` follows § *Names* and is unique.

The SageMaker Hub validates the schema on import, reads every scorer `Evaluator` and rejects
one that declares no `OutputMetrics`, returning a `ValidationException`. The author's
self-check above still runs first, so a wrong name is caught before an immutable version is
spent on it.
