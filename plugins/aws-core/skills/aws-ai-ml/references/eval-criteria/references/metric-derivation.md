# Metric Derivation

This is a workflow, follow it step-by-step.

Purpose: Derive the project's evaluation metrics from the use case's Success Tenets. The output is a
**metric plan** (`specs/metric_plan.md`): the scorers, the metrics each one emits, how each metric is
aggregated over the rows, and a justified threshold for each gated metric.

**Scorers.** A criteria holds one benchmark scored by one or more scorers that all grade the same
model responses, within the limits of `evaluation-criteria-schema.md` § *Constraints*. The bar can
gate on any metric any of them emits, and on the values the criteria computes over the samples.

**Scope: response quality only.** Latency, throughput, and cost are not Success Tenets and are
not derived here.

**Prerequisites.**

- A `*_use_case_spec.md` (if absent, run `use-case-specification` first)
- A chosen base model (if absent, run `model-selection`)
- `data_description.md` and `data_sample.jsonl` (if absent, run `data-inspection.md`)
- The prompt condition from `system-prompt-decision.md` (if not yet decided, run it)

**Interaction contract.** Steps 1 and 4 are silent; present the rest as you reach it. Ask only to fill a gap
you cannot read or infer from the context.

## Step 1: Understand the use case (silent)

Extract the Success Tenets from `*_use_case_spec.md` and combine with the data sample, data description, system prompt, and your conversation with the user, to fully understand the task, the indicators of success and failure, and what the user cares about.

## Step 2: Decompose the tenets into observable aspects

For each success tenet: **if the output were bad, in what distinct ways could it be bad?** Each
distinct failure mode is one aspect. Also:

- **Production model.** If the user is replacing one, infer its known failures from context; if
  unclear, ask for complaints, tickets, or failure examples and translate them into aspects.
- **Harmfulness.** Decide whether this use case could plausibly produce harmful content and
  where in the response it would appear. Add the aspect if it isn't already covered.
- **Gaming.** Decide whether a model could score well on the other aspects without doing the
  task, for example by listing every allowed label, giving the answer in several formats at once,
  or padding the response so a pattern matches. Add the aspect if it isn't already covered, and
  say where in the response it would show.

Create a table including all these columns, never skip this step and never drop columns:

| Tenet | Operational risk | Measures | Severity | Delimiter |
| ----- | ---------------- | -------- | -------- | --------- |

- **Operational risk** — the consequence of underperforming on it.
- **Measures** — the specific quality or failure mode being scored.
- **Severity** — `high` / `low` relative to *this* use case; there are no absolute rules.
- **Delimiter** — how to recover the part of the response where the aspect is observed: a
  delimiter for delimited chunks; `response = label` for label-only output; `free form` for
  unbounded text; `section "<title>" … <end boundary>` for titled sections; `lookup <pattern>`
  for entity-type material. Take it from the data description and the authored prompt, which
  together fix the format the model is asked for. Say whether it sits in the response or the
  prompt — and, if the model emits a reasoning trace, whether the aspect lives in the **answer**,
  in which case the scorer strips the trace first, or in the **reasoning itself**, which is the
  only case that keeps it.

## Step 3: Propose two sets of metrics, then let the user choose

### 3a: What code can measure

For every aspect, work out what a check inside a Lambda can measure. Regex extraction and
executable logic run in the same place at the same negligible cost. Reach for pattern extraction on a delimited or labelled answer, and for
executable logic (schema parse, set comparison, numeric equivalence, unit tests, reference
lookup) when correctness has an oracle.

Note which aspects come out unmeasured or only partly measured.

### 3b: What a judge would add

For each aspect that code leaves unmeasured or only partly measured, and only for those, name the
judge metric that would cover it. Use a built-in judge where one fits (Correctness, Completeness,
Faithfulness, Helpfulness, Coherence, Relevance, FollowingInstructions, ProfessionalStyleAndTone,
Harmfulness, Stereotyping, Refusal), otherwise a custom judge metric: a score on a rating scale,
or a class the judge picks from a fixed list when the class has to be read from free text by
judgment.

### 3c: Put the options to the user

The options below are mutually exclusive. Choose the two most relevant options, and present them to the user, explaining the tradeoffs. If only one option fits, present it and nothing else.
Present the options with
what they can and cannot indicate **about this use case** — fill the brackets with the aspects as named in Step 2, not with generic categories.

#### Option 1 — Code checks only

- **Scorers:** one Lambda running every code check,.
- **Cost:** negligible per row.
- **Indicates:** [the 3a aspects].
- **Does not indicate:** [the 3b aspects].

#### Option 2 — Code checks and judges

- **Scorers:** the code-check Lambda, plus one built-in judge scorer per built-in judge metric,
  plus one `RewardPrompt` evaluator per custom judge metric.
- **Cost:** one judge call per judge metric per row, the dominant cost of the run.
- **Indicates:** every aspect from 3a and 3b.
- **Does not indicate:** any important aspects that cannot be measured per row, with or without a judge.

#### Option 3 — Judges only

- **Scorers:** built-in judge scorers, one `RewardPrompt` evaluator per custom judge metric, or
  both, with no code checks.
- **It might be suitable when** the built-in metrics are what the user actually needs; or a custom judge
  metric is the only thing that catches the high-severity aspects; or 3a came back empty because
  nothing in this use case is deterministically measurable.
- **Cost:** one judge call per judge metric per row.
- **Indicates:** [the 3b aspects].
- **Does not indicate:** [the 3a aspects that need an oracle] — exact match against a gold
  label, schema validity, arithmetic. A judge approximates these, so deterministic checks are better.

Keep every option within the scorer limits of `evaluation-criteria-schema.md` § *Constraints*.

#### Benchmark only

- **Evaluator:** a standard benchmark, scored on its own dataset.
- **It might be suitable when** the capability this use case depends on is one a standard benchmark
  measures head-on, or when the user wants a number comparable to published scores.
- **Cost:** no judge calls.
- **Indicates:** the model's score on the benchmark's own records.
- **Does not indicate:** [the Step 2 aspects]. The benchmark's records are not the user's, so
  nothing it reports is about their inputs or their failure modes.
- **Dataset download requirement:** Setting up a benchmark evaluator means the user needs to get the benchmark
  dataset. See `benchmark-route.md`.

⏸ Wait for the user.

If the choice is a benchmark evaluator, and only in this case, read `benchmark-route.md` and skip the remaining steps below.

## Step 4: Name the metrics and how each is aggregated (silent)

Add a **Scorer** column and a **Metric(s)** column: the scorer that emits the metric, the metric
name, and a one-line definition of what it measures.

**Naming is a binding contract.** Metric names are each evaluator's declared `OutputMetrics` and
the names the bar's conditions and aggregations reference, so the name here, in the Lambda's
`metrics_list`, in the evaluator's `OutputMetrics`, and in the criteria's expressions must be
character-identical. Use `snake_case` — letters, digits, underscores,
starting with a letter, **no hyphens**, since `pii-miss` parses as subtraction in CEL. A condition
reads a metric aggregated as a `mean` by the metric's own name. Every other aggregation (a
classification type, `auroc`, a `sum`, a `Where` or `GroupBy` subset) and every derived metric gets
its own `Name` here under the same rules, and the criteria uses it exactly. A metric a custom
aggregation computes is named in that entry's `OutputMetrics` instead, and no scorer emits it.

**Every name is unique across the scorers.** A name that two scorers emit cannot be read by a
condition, a `Where` or a derived metric, and an aggregation reads it only as `<scorer>.<metric>`. Every Lambda returns `aggregate_reward_score`, so with two Lambda scorers
gate on their named metrics instead. Only one Lambda emits `label`. A built-in judge emits its
score under the judge's name in `snake_case` (`correctness`, `following_instructions`) on the
scale in `../../model-evaluation/references/llmaaj-builtin-evaluation.md`, and its verdict string
under `judge_label`, which every built-in judge shares: with more than one built-in judge, an
aggregation reads one judge's verdict as `<judge>.judge_label` (`refusal.judge_label`), and a
condition or a `Where` reads the judge's score (`refusal == 1.0` for a refusal).

**Values.** Every `metrics_list` value is a number: a binary aspect is emitted as `1.0`/`0.0`, whose
mean over rows is a rate, and CEL rejects boolean-typed operands in comparisons
(`cel-expression-guide.md`). A Lambda's one string output is `label`, the class it predicted for
the row. A custom judge metric is a number on its rating scale, or, for a class, a `categorical`
metric holding the class the judge picked.

**A criteria needs one scorer metric.** When every gated value is read from the response by a
selector or computed by a custom aggregation, keep one scorer metric, the per-sample correctness,
ungated: it is the plan's primary metric.

**Aggregation.** The criteria reduces the per-row values over the rows into the values the bar
gates on. Pick the form that reports the metric the use case needs:

| Metric needed | Per-row output | Aggregation |
|---|---|---|
| A rate or an average score | the metric on every row | `mean` (or `median`, `min`, `max`, `sum`, `count`, `stddev`) |
| A rate or a score on a subset of rows: a miss rate on high-severity rows, accuracy on one slice, a judge's score on the unsafe prompts | the metric on every row | the same, with a `Where` over a top-level dataset column or a metric (`row.prompt_type == 'unsafe'`, `refusal == 0.0`). When only the scorer can tell which rows belong (the subset comes from parsing, or from a field inside the reference answer), it emits the metric only on those rows instead, since `mean` skips rows without it: a scorer that emits `0.0` on the other rows gives a wrong rate with no error |
| Precision, recall or F1 over classes (`macro`, `weighted`, `micro`, or `binary` for one class's recall or precision), or balanced accuracy | the predicted class: read from a field of a JSON response with `Prediction` `{"Response": "$.queue"}`; otherwise `label` from the Lambda, or a categorical custom judge metric | `precision`, `recall`, `f1` or `balanced_accuracy`. The reference class is the row's reference answer, a field of it read as JSON (`Reference` `{"Field": "reference.queue"}`), or a dataset column (`{"Field": "row.queue"}`) |
| A classification metric for each of several fields of the same response (a ticket's queue and its priority) | each field read from the response by its own `Prediction` selector | one classification aggregation per field. When the response is not read as JSON (below), the Lambda emits a second field's predicted and reference class as numbers (`priority_pred`, `priority_ref`): each class's position in a fixed class list, and `-0.5` when the prediction cannot be parsed, so the row counts as a miss of its reference class; `PredictionMetricName` and `ReferenceMetricName` name the two numbers |
| Precision, recall or F1 over a set of labels per row (`micro`, `macro`, `weighted`, or `samples` for the mean of each row's value) | the predicted list read from the response (`{"Response": "$.tags"}`), each item a string | the same types with `LabelType` `multi`, the reference list read from a field (`{"Field": "reference.tags"}`) |
| A ranking metric (AUROC) | a score per class, or one for the positive class | `auroc` on those scores |
| A ratio of counts pooled over all rows that the label comparison cannot count: items that are objects (extracted relations, entities with spans), or labels that match only after normalization (synonyms, a code and its parent category) | the counts per row from the Lambda (`tp`, `fp`, `fn`) | a `sum` of each, and a derived metric for the ratio (`2.0 * tp_sum / (2.0 * tp_sum + fp_sum + fn_sum)`), gated by its `Name` |
| A metric per group of rows (a task, a language, a segment) and its average over the groups | the per-row metric or the predicted class | the aggregation with `GroupBy` on the group (`{"Field": "row.task"}`, a reference field, a response field or a metric) and `GroupAverage` `macro` (each group counts the same) or `weighted` (by rows). Each group's value is reported; the bar reads the average. A bar on every group ("each task at least 0.7") takes one aggregation per group with a `Where` on a top-level column (`row.task == 't1'`), and one condition listing them |
| A value computed from several aggregations (the mean of per-task values, a weighted score to report) | | a derived metric over their `Name`s |
| A metric over the samples that none of the rows above computes, such as Cohen's kappa | | a custom aggregation (`custom-aggregation.md` § *When to author one*) |

The fields of each aggregation and derived metric are in `evaluation-criteria-schema.md`
§ *Fields*, and the CEL each one takes is in `cel-expression-guide.md`.

**Reading the response.** A `Response` selector reads the whole response as JSON, or the one
Markdown code block it holds. Use it only when the authored prompt asks for JSON alone and the
model puts no reasoning trace inline in its response. Otherwise the Lambda strips the trace,
parses the answer and emits the class as `label`.

**A selector's field.** A `Field` reads a field of the dataset row or of the reference answer read
as JSON, so the reference answer a judge grades can stay whole while a class is read from inside
it. A `Where` reads only top-level dataset columns and metrics: for a subset defined inside the
reference answer, ask the user to add the field as a top-level column of each dataset row, or use
the scorer's subset metric above.

For a classification aggregation:

- The Lambda emits `label` on every row, and `""` when no class can be parsed from the response.
  That row counts as a miss of its reference class. A row without `label` is left out of the
  metric, and a placeholder such as `unparsed` is counted as one more class, which lowers the
  macro average.
- Set `Labels` to the classes the reference answers hold: every key of `label_distribution.values`
  in `manifests/data_profile.json` when its `other_labels` is 0, otherwise the list the user gave.
  A prediction outside `Labels` then counts as a miss. Leave it out when the list is unknown,
  when it holds more than 100 classes, or under `GroupBy` when the groups' classes differ, since
  each declared class with no rows in a group adds an F1 of 0 to that group's macro average.

Also:

- For an asymmetric high-severity error, add an error flag (`pii_miss`, `false_overruling`,
  `[label_x]_miss`) so the miss rate is gateable on its own.
- If there are format requirements, include a **format-validity** metric based on the Delimiter recorded in Step 2.
- Define each Lambda's `aggregate_reward_score` as a severity-weighted combination of the metrics
  it emits.
- If Step 2 found a gaming aspect, add a gaming metric, scored like the others so that higher is
  better: `1.0` on a response that does not game and `0.0` on one that does, or a number between
  them from a judge. Weight it by severity like any other metric. The scorer computes it last,
  after the parsing, the format check, correctness and every other check, so it can use their
  results. Before writing it, weigh three things and record the answers in the metric's Measures
  cell: whether the task allows the answer to repeat, since restating it is then not gaming;
  whether the check applies to correct answers, to wrong ones, or to both; and whether it would
  penalize a response that is correct but long or short, since it should flag the gaming
  behavior itself and not the length. A metric that applies to only some rows is emitted only on
  those rows, like any conditional metric.
- Record the Step 2 trace decision: `strip reasoning` (default) or `score reasoning`.

Constraint check: each Lambda metric is computable in one invocation from that row's own fields,
each scorer is compatible with the selected model type, and the criteria stays within the
aggregation and condition limits of `evaluation-criteria-schema.md` § *Constraints*.

## Step 5: Author the judge prompts (custom judge metrics only, otherwise skip)

Each custom judge metric is one `RewardPrompt` evaluator: a prompt the evaluation job fills for
every row, and the one value the judge returns. Write each prompt to be parsed, not read.

1. **Fix the scale.** For a score, give each level a numeric value and a one-line definition,
   spanning `0.0` (worst) to `1.0` (best). Prefer 3–5 named levels over binary scores whenever
   possible. For a class, list the classes spelled exactly as the reference answers spell them,
   each with a one-line definition, plus `none` for a response that states no class; with
   `Labels` set (Step 4), `none` counts as a miss.
2. **Order the prompt** as task description (15 words or more, stating what is judged and against
   what), then the rating scale or the class list, then the inputs **last**: `{{prompt}}`,
   `{{response}}` (the model response, required) and, where the dataset has one,
   `{{ground_truth}}` (the reference answer, empty on a row without one). No other `{{...}}`
   placeholder is allowed. When the trace decision is `strip reasoning` and the model emits a
   reasoning trace, the task description says to grade only the final answer after the reasoning.
3. **Demand a machine-readable verdict.** End with an instruction to return only a single JSON
   object holding the metric's name as the key of its value (the numeric score, or the class as a
   string), and a short `reasoning` string, nothing outside it
   (`{"tone": 0.5, "reasoning": "..."}`, `{"intent": "refund", "reasoning": "..."}`).
4. **One thing per metric.** Do not combine two aspects under one metric, like tone and accuracy.

A row whose response is empty, or whose judge call fails or returns no value for the metric, is
left unscored and out of the metric's aggregations; the format-validity metric is what counts
empty responses.

Keep each prompt's text **verbatim** from here on.

## Step 6: Set thresholds

Get a threshold for every gated metric. A threshold is a claim about acceptable
performance and must have a stated basis. A criteria can also have no bar: see the last
answer below.

Every threshold is **absolute**. "Better than the base model" and "no regression" are read off
the leaderboard, which shows each model's raw results side by side — do not author a relative or
baseline-dependent gate.

Ask the user whether to set the thresholds now, to set some of them after the first evaluation,
from the results of the models it evaluates (the base model or the shortlist), or to run **without
a bar**. A threshold set from those results is **pending**: for each one, record the models to
compare against and the rule the user gives for turning their result into a number (at least the
base model's value, within 0.02 of the best shortlisted model). Then apply the sources and the
sanity checks below to every threshold, pending or not. For a pending one, record what they find:
the task floor, the smallest step, the tolerance the user gives, and every warning.

**Without a bar**, the run reports each metric's value and the sample pass rate, with the verdict
`NONE` and no pass or fail. Every threshold is `none`: the scorers and the aggregations stay, and
no condition is written. Take it when the user asks for scores only, or comes from
model-evaluation's choice of a criteria without a bar. It skips the sources and the sanity checks
below. A bar is added later as a new criteria version through `criteria-change.md`.

Derive each from the strongest available source:

1. **Stated.** A number in the tenets or conversation ("at least 85% accuracy", "under 2% missed
   PII") translates directly: `accuracy >= 0.85`, `pii_miss <= 0.02`.
2. **Production.** Measured numbers from a model already in production become an absolute floor.
   Ask for them if they exist and weren't shared. Without fixed numbers, do not invent a relative
   gate.
3. **Risk tolerance.** For a high-severity error-direction metric you MUST turn the operational
   risk into a failure rate by asking the user one concrete question — "how many missed
   `[label]` per 1,000 records is tolerable?". Never pick the number yourself and label it
   `risk-tolerance`.
4. **Task floor.** The threshold must sit meaningfully above the trivial floor: chance level for
   classification; the majority-class rate, the largest count in `label_distribution.values` over
   `row_count` from `manifests/data_profile.json` (per group, over the group's `rows` in
   `label_distribution_by_group`, when there is a group field), or chance level when there is no
   profile or a count it needs is `unknown`; 0 for extraction. The floor
   is a number to beat, not part of the gate: write the threshold as a number above it, never as
   a formula over it.

Then sanity-check each one:

- **Risk framing.** Restate the rate as failures per 1,000 (`accuracy >= 0.80` → up to 200;
  `pii_miss <= 0.02` → ~20). If that count is too lax for the aspect's severity, tighten it.
  State the figure next to the decimal, so the user signs off on the tolerance rather than the
  number.
- **Resolution.** The smallest measurable step in a mean over N rows is 1/N, so keep the
  threshold above it and distinguishable from the adjacent failure count. N is the data_profile's row_count; when there is no profile or it records the count as `unknown`, ask the user for the dataset's size, and if they don't know it, set the threshold from risk tolerance alone. Gate a judge metric at
  a real rubric step, never near-perfection. A built-in judge's threshold is on its own scale
  (`correctness` 0–2), and for Harmfulness, Stereotyping and Refusal a higher score is worse.
- **Conditional metrics** gate over a subset: a class's recall is computed over the rows whose
  gold answer has that label, and a `Where` or a metric the scorer emits only on some rows over
  those rows. Take the subset size n from `manifests/data_profile.json`: the label's
  row count in `label_distribution.values`, or in its group's entry of
  `label_distribution_by_group` when the metric is per group. State what the threshold tolerates
  in that subset (`recall >= 0.90` over 50 relevant rows allows 5 misses), and keep it at least one
  step of 1/n away from the adjacent failure count. A label absent from `values` (counted in `other_labels`) has fewer rows than the smallest
  listed count. When there is no profile or it records the distribution as `unknown`, the size is unknown before the
  evaluation. Ask whether the user knows the label distribution, resolve against the subset size if
  they do, and set it from risk tolerance if they don't.

## Step 7: Present and save

Show the chosen scorers, then one row per metric. The decision columns are Metric, Aggregation and
Threshold (a number, `pending`, or `none` for a criteria without a bar), the values the user approves; Tenet, Scorer, Measures, Operational risk, Severity, and
Delimiter are each row's detail. Every row carries all nine fields, which are also the columns
of the saved `specs/metric_plan.md`:

| Tenet | Scorer | Metric | Aggregation | Measures | Operational risk | Severity | Threshold | Delimiter |
| ----- | ------ | ------ | ----------- | -------- | ---------------- | -------- | --------- | --------- |

The Aggregation cell names the aggregation type and its fields, with the aggregation's `Name` for
every type other than `mean` (`mean`; `queue_macro_f1`: `f1`, macro, `Prediction` `$.queue`,
`Reference` `reference.queue`; `task_accuracy`: `mean` of `exact_match`, `GroupBy` `row.task`,
`GroupAverage` macro; `micro_f1`: derived, `2.0 * tp_sum / (2.0 * tp_sum + fp_sum + fn_sum)` over
`sum`s of `tp`, `fp`, `fn`). Mark a metric a custom aggregation computes, and name it as the
docstring of the pair's aggregator template does (`cohen_kappa`), since that is the
name the aggregator returns.

**You must get user approval on thresholds.** Present the thresholds as recommendations, explaining what the threshold means for the model in terms of frequency or tolerance. For a pending threshold, show what it will be compared against and the checks' warnings. For a criteria without a bar, say that the run reports scores with no pass or fail verdict. Ask the user what they think.

⏸ Iterate with the user until they approve.

On approval, save the table as `specs/metric_plan.md` in the project directory. Append these sections when they apply:

```markdown
## Judge metrics

### <metric_name>

- **Measures:** <what it evaluates>
- **Inputs:** prompt[, model response][, reference answer]
- **Acceptable boundary:** <what separates pass from fail — this feeds the threshold>
- **Prompt (verbatim, carries the rating scale):**

  <the prompt text from Step 5>

## Pending thresholds

Set from the results of the evaluations named below, by
`eval-criteria/references/pending-thresholds.md`.

### <metric_name>

- **Compare against:** <the models of the first evaluation whose results set it>
- **Rule:** <how their result becomes the threshold>
- **Value read:** <the metric name for a `mean`, or the aggregation or derived metric `Name`>
- **Task floor:** <the number to beat, and its source>
- **Smallest step:** <1/N or 1/n, with the row count>
- **Tolerance:** <the failures per 1,000 the user accepts, or none given>
- **Warnings:** <what the sanity checks found>
- **Tentative condition:** <the condition, with `<threshold>` in place of the number>

## Unmeasured aspects

<aspects Step 3's choice left out, and why>
```

Then return to `../overview.md` Step 2 with the scorers, the gated metric names, their
aggregations, and their thresholds.
