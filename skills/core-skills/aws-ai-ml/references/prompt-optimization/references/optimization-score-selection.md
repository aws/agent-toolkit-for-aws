# Choose the APO optimization objective

APO accepts one evaluation method per prompt template and optimizes one scalar
objective for that template. Build an option set from the project's evaluation
criteria before recommending one objective. Every identified quantitative metric
is a selectable single-metric option, whether its implementation is programmatic or
LLM-as-a-judge. Add deterministic composite options when two or more programmatic
metrics form a useful objective for the approved use case.

Recommend exactly one option from the full set. The user may choose that option,
choose any other option, or approve several options as separate objectives. Several
objectives produce several optimized prompts per model.

This choice sets APO's training objective. It does not replace the project's full
evaluation criteria.

## Gather the metric choices

1. Read the approved `<project-dir>/*_use_case_spec.md`. Use its business problem
   and Success Tenets as the source for the primary outcome and each metric's
   relative importance.
2. Read the active EvaluationCriteria document or registered Hub content. List every
   quantitative metric its pass conditions and aggregations use, with its threshold and
   score direction (an aggregation's `Direction`, or the comparison's). When the criteria
   has no pass conditions, list every quantitative metric its scorer declares in
   `OutputMetrics`, or a public benchmark's `accuracy`.
3. Read the evaluator source for each metric. Map its exact meaning, aggregation, and
   implementation:
   - **programmatic** when code computes the metric value;
   - **LLM-as-a-judge** when a judge rubric and model compute the value.
4. Classify each metric separately. One project evaluator can return both types.
5. Create one single-metric option for every identified quantitative metric. Ranking
   changes only the recommendation; it never hides an individual option.

Stop before preparing the APO input if a metric's meaning, source, rubric, score
direction, per-sample value, or aggregation cannot be identified. Do not infer those
facts from its name.

## Find the primary outcome

Rank metrics and later composite options by meaning, in this order:

1. Prefer an outcome the approved use-case spec marks primary or required.
2. Prefer direct task success over broad style, unless style is the primary outcome.
3. Prefer a metric the prompt can change and the evaluation samples can expose.
4. Prefer a metric that separates useful outputs from plausible failures.

Do not rank metrics by file order, threshold size, current score, or packaging ease.
This ranking selects the recommendation only. Every individual metric remains an
available option.

## Choose the objective strategy

### One programmatic metric

Create one selectable objective for every programmatic metric. Recommend a
single-metric option when that metric most directly measures the primary outcome.
The APO grader's `score` is that metric's set-level aggregate. Its `scores` are
per-sample values for the same metric. The agent determines the objective label by
lowercasing the exact metric name and replacing each run outside `[a-z0-9]` with one
hyphen.

For a lower-is-better metric, prefer its approved higher-is-better transform. If none
exists, use `M - x` with a known upper bound `M`; otherwise use `-x`. Append
`-higher-is-better` to the objective label. State the source metric, original
direction, and transform.

### Deterministic composite

When at least two programmatic metrics are available, build deterministic composite
options from the subsets that make sense for the approved use case. A subset makes
sense when its metrics measure distinct parts of one named outcome or trade-off in
the use-case spec. Do not enumerate the full power set. Exclude combinations that
double-count the same behavior or mix metrics without a use-case reason, and state
why each otherwise plausible combination was omitted.

For example, three programmatic metrics `A`, `B`, and `C` may yield `A+B`, `A+C`,
`B+C`, and `A+B+C`, but show only the combinations supported by the use-case spec.
Each shown combination is its own selectable objective option.

Include only metrics whose pure scoring logic, direction, per-sample values,
set-level aggregation, and normalization can be preserved inside one APO grader
Lambda. The programmatic grader rules live in `references/programmatic-grader.md`.

Normalize every component to `[0.0, 1.0]` before weighting:

- Reuse an approved project transform only when it produces that range.
- Otherwise, with known finite bounds `minimum` and `maximum`, use
  `(x - minimum) / (maximum - minimum)` for higher-is-better metrics and
  `(maximum - x) / (maximum - minimum)` for lower-is-better metrics.
- Do not combine raw values with different scales.
- If neither path exists, exclude the metric from composite options and report why.
  Keep its single-metric option available under the single-metric rules.

Apply the same component normalization after calculating each component's set-level
aggregate. Then combine those normalized aggregates for the batch `score`.

Recommend non-negative weights that sum to `1.0` for every composite option. Derive
the recommendation in this order:

1. Use exact numeric weights from the approved use-case spec when it gives them for
   that combination. Record the source as `spec`.
2. Otherwise, use the spec's stated relative importance, required outcomes, and
   Success Tenets to recommend weights. Explain each difference and record the source
   as `use_case_importance`.
3. If the spec gives no basis for different weights, recommend equal weights and
   record the source as `equal`.

Never take weights from a project scorer's source code, rescale a scorer's internal
weights, or infer weights from thresholds or current scores. Show the recommended
weights before the objective checkpoint. The user chooses the weights for every
selected composite and may accept or change each recommendation. Record every changed
weight's source as `user`. The composite objective is
`sum(weight_i * normalized_metric_i)` for both per-sample and batch values.

The agent determines a stable composite label after the user chooses its weights.
Sort components by exact metric name. Represent each as `metric`, `normalization`,
and `weight`, with `weight` using the exact decimal text shown to the user, as a JSON
string in this hash input only (run-log entries record it as a number). Serialize
that list with JSON keys sorted, ASCII output, and no optional whitespace. Run code
to compute the SHA-256 of the serialized UTF-8 JSON; do not infer or manually write
the digest. Use `weighted_composite_<8hex>`, where `<8hex>` is the first eight
characters of that digest. Reuse the label for grader paths, the Lambda,
`[GRADER_METRIC]`, and run-log entries.

### One LLM-as-a-judge metric

Create one selectable objective for every LLM-as-a-judge metric. Each option uses
that metric's own rubric and an APO-supported judge model. The agent derives its
objective label from the metric name with the same path-safe rule used for one
programmatic metric.

APO requires higher scores to mean better outputs. For a lower-is-better metric
with finite ordered levels from `minimum` to `maximum`, create an APO-facing rubric
that preserves every scoring criterion and returns
`minimum + maximum - original_score`. Keep the project's original rubric unchanged.
Show the original direction and exact level mapping, and append
`-higher-is-better` to the objective label. If the rubric has no finite numeric
ordered levels to reverse, stop because the metric is not mapped well enough to
become an APO objective. Do not merge several rubrics or translate programmatic
metrics into judge instructions.

### Separate optimization objectives

When the user wants several objectives without combining them, keep each objective
separate. An objective can be one metric or one validated deterministic composite.
Use the cross-product of every selected model and approved objective. Each pair
produces its own optimized prompt.

Separate objectives require the project's Leaderboard ARN, because the validated
cross-objective comparison reads every original metric from those candidate rows. If
the project has no leaderboard, recommend one objective and report that this
reference has no validated multi-prompt comparison path.

Before the objective decision, report the pair count as selected models multiplied
by selected objectives. State that cost, runtime, prompt count, and held-out
evaluation count grow with that number.

## Composite limits

All individual programmatic and LLM-as-a-judge metrics remain visible as objective
options. Composite options may contain only programmatic metrics. This workflow has
no validated way to combine either of these into one APO score:

- two or more LLM-as-a-judge metrics;
- an LLM-as-a-judge metric and a programmatic metric.

Show these limits with the option set. Do not hide the affected individual metrics;
the user may select any of them alone or run them as separate objectives. For a mixed
evaluator, also show every use-case-relevant composite made only from its
programmatic metrics.

## Recommend one option

Compare every selectable single-metric and composite option using *Find the primary
outcome*. Recommend exactly one option, whether it is an original metric or a
composite. Prefer the option that best covers the use case's primary outcome without
diluting it with unrelated metrics. If the use-case evidence leaves options tied,
prefer fewer component metrics and fewer score transformations, and state that the
spec did not distinguish them. The recommendation is a default, not the decision.

## Objective checkpoint

This is Checkpoint 3 in `../overview.md` § *Checkpoints*: its own message, with the
quoted question there. Before creating grader files, show:

- every quantitative metric as an individual option, including every programmatic
  and LLM-as-a-judge metric;
- every use-case-relevant deterministic composite option, with its component subset;
- exactly one recommended option and why it best measures the use-case outcome;
- each option's objective label, metrics, and grader kind;
- each metric's meaning, threshold, direction, and implementation type;
- every normalization formula and composite's recommended weights, with each
  weight's source and importance reason;
- plausible composite combinations omitted from the option set and why;
- the limits on LLM-as-a-judge composites and mixed composites;
- the selected model count and that each selected objective adds one run per model.

Ask the user to choose one option or several separate objectives. For every selected
composite, ask the user to accept or change each recommended component weight. ⏸

After the user decides, record one `decision` entry through the shared run-log writer
with step `select-prompt-optimization-objectives`, the current plan iteration,
status `selected`, and these fields:

- `model_decision`: the `select-prompt-optimization-models` decision entry `id`;
- `strategy`: `single` for one original metric, `deterministic_composite` for one
  composite, or `separate` when several options were selected;
- `reason`: why the chosen option or options fit the use case;
- `objectives`: a list whose items contain `label`, `grader_kind`, and `metrics`;
- `grader_kind`: `lambda` for programmatic objectives or `judge` for judge objectives;
- each `metrics` item: `name`, `description` (what it checks, in plain words the
  user reads on the launch card, for example "final number matches the gold
  answer"), `direction`, `normalization`, `weight`, and
  `weight_source` (`spec`, `use_case_importance`, `equal`, or `user`).

`weight` is a JSON number (`0.75`), never a string (`"0.75"`), in every run-log
entry; `render_launch_checkpoint.py` and `apo_job.py` refuse a non-numeric weight.
The composite label hash (Deterministic composite, above) is the one place a weight
is text: it uses the exact decimal text shown to the user, so record the number
that text denotes.

For a single objective, its only weight is `1.0` with `weight_source` `equal`. Use
`identity` as the normalization for an unchanged higher-is-better programmatic
metric, the exact transform expression for a changed programmatic metric,
`apo_directional` for an unchanged higher-is-better judge metric, and the exact
ordered-level mapping for a reversed lower-is-better judge metric. Derive the
cross-product run set from this entry and the model decision; do not copy the selected
models into this entry. Later entries name this decision by its `id`.

## Prepare each objective

Follow `../overview.md` section *Grader - how APO scores candidates* for each approved
objective. Use exactly one grader path for each model-objective pair. If no path
preserves an objective's meaning and quality ordering, report that no validated
mapping exists. Do not substitute APO's default judge or another metric.

## Keep final evaluation separate

After the runs finish, follow `../overview.md` section *End result - train score and
eval score* to collect every prompt's full held-out result. Show both prompts of
every run in full with their scores, as Checkpoint 5 in `../overview.md` describes,
even with one objective. When several objectives produce prompts for one model, add
a recommendation and ask Checkpoint 5's question. With an active
plan, include this choice in the plan's next Decision Gate instead of pausing here.
Without an active plan, ask the user to choose one final prompt for each model. ⏸

After the user chooses, record one `decision` entry per model through the shared
run-log writer. Use step `select-optimized-prompt`, the current plan iteration,
status `selected`, and fields
`objective_decision`, `model_index`, and `artifact_entry`. The first field names the
objective-decision entry `id`; the last names the chosen prompt artifact entry `id`.
Do not copy scores into this entry.
