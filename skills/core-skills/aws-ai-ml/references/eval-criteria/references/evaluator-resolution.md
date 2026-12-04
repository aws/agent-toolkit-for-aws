# Evaluator Resolution

Each criteria names one benchmark: a public benchmark, or the scorers of a custom benchmark.
Resolve each scorer by its type. This is the
orchestration logic that is unique to eval-criteria — it does **not** create evaluators itself
(except by delegating to create-reward-function for custom scorers).

> **Every criteria type registers in Hub.** The `AWS/EvaluationCriteria` v0.1.0 schema names
> the benchmark one of two ways — a `CustomBenchmark` whose scorers are each an `Evaluator` (a
> hub-content ARN) for a custom scorer or a `BuiltInEvaluator` (a `Builtin.*` identifier) for
> a built-in LLM-as-Judge, or a `PublicBenchmark` (a platform benchmark id) — and the criteria
> entity itself is imported into Hub via `ImportHubContent` in every case. Resolve each scorer
> or the benchmark to a concrete value below before writing the criteria.

## Custom Scorer → Evaluator ARN

A custom scorer is an evaluator registered in SageMaker Hub as an `AWS/Evaluator`: a
`RewardFunction` (a code-check Lambda) or a `RewardPrompt` (a custom judge metric). The scorer's
`Evaluator` field is its versioned hub-content ARN, within the limit of
`evaluation-criteria-schema.md` § *Constraints*.

Hub accepts it as a v0.1.0 scorer only when the evaluator is an `AWS/Evaluator` v2.1.0
document that declares `OutputMetrics`, and only when it is in the hub the criteria is
imported into. The criteria's expressions and aggregations reference exactly those
`OutputMetrics` names, so they are the metric plan's names for the metrics the scorer
emits (overview Step 2; `metric-derivation.md` Step 4). Each custom scorer in the plan is its own
evaluator with its own metrics.

- **User already has one:** discover the candidates before asking. List the evaluator hub's
  `JsonDoc` contents (`aws sagemaker list-hub-contents --hub-name <ai-registry-hub>
  --hub-content-type JsonDoc --region <region>`, following
  `NextToken`), offer the `AWS/Evaluator` entries by name and version, and describe the one the
  user picks, or the ARN the user gives instead:

  `aws sagemaker describe-hub-content --hub-name <hub> --hub-content-type JsonDoc --hub-content-name <scorer> --hub-content-version <v> --region <region>`

  Decode its `HubContentDocument` and its `JsonContent`, and require `SchemaVersion` `2.1.0`
  and an `OutputMetrics` list whose `Name`s include every metric the plan asks the scorer for. An
  evaluator without `OutputMetrics`, or one whose names differ from the plan, cannot be one of
  this criteria's scorers: register a new version of it with the plan's metrics
  (`../../model-evaluation/references/create-reward-function.md` Step 2) and use that ARN.
  Require the ARN's hub to be the hub the criteria will be imported into.

  The ARN shape is
  `arn:aws:sagemaker:<region>:<account>:hub-content/<hub-name>/JsonDoc/<name>/<version>`.
  (The ARN path segment is the HubContentType `JsonDoc`; the `AWS/Evaluator` SubType
  lives inside the content document, not in the ARN.)

  `<hub-name>` is an opaque 52-character token, e.g.
  `BFL367P87LV0ICKOM9N32ML52H3975U4B5A32J8KFF8BFB26O7N0` — **not** the string
  `AIRegistry`. The AI Registry's `HubName` differs per account and region.
  Take it from the user's ARN as given; never synthesize it.

- **User has the scorer as a Lambda function, not as an evaluator:** the Lambda ARN is not an
  evaluator ARN. Step 5 of `../../model-evaluation/references/create-reward-function.md` owns
  that case: the evaluation job invokes the function with the execution role, so the function
  name contains `scorer`, `SageMaker`, `sagemaker` or `Sagemaker` (the name scopes of the policies
  that Step 5 links; they can change, so confirm them in the policy before you reject a name), and
  a function outside that name scope is deployed again under a permitted name, never registered as
  it is and never granted an invoke permission by this workflow.

- **User needs to create one:** create it now, at authoring time — delegate to
  `../../model-evaluation/references/create-reward-function.md` for a code-check Lambda or
  `../../model-evaluation/references/create-reward-prompt.md` for a custom judge metric, then **execute** the generated
  `Evaluator.create` cell/script and **capture the concrete ARN it prints** (its `evaluator.arn`).
  The criteria is a static JSON file, so its `Evaluator` field must be that literal ARN string —
  the un-executed `Evaluator.create` code only yields an `evaluator.arn` *variable*, which cannot
  go into JSON. So you must actually register the evaluator (which needs a verified environment:
  region + credentials) and paste the returned string. Do not write the criteria with a
  placeholder ARN and defer creation. Do not duplicate reward function creation logic here.

  `Evaluator.create` passes `output_metrics`, one entry per metric the plan asks the scorer for
  (scorer metrics only, `metric-derivation.md` Step 4), with the plan's exact `snake_case` names, and writes the evaluator into the account's AI Registry hub;
  the criteria is imported into that same hub. A metric computed from the prompt and response
  alone sets `RequiresGroundTruth: false`.

- **The judge is a `RewardPrompt` evaluator** (a judge prompt template in S3):
  `Evaluator.create` passes `judge_models` (one judge model,
  `{"InferenceProvider": "Bedrock", "ModelId": ...}`) as well as `output_metrics`; a v2.1.0
  `RewardPrompt` needs both. The evaluation job takes its judge from its own `judge_model`
  parameter, so the job sets it to the same model. A `RewardPrompt` evaluator declares one
  metric, `number` or `categorical`, so each custom judge metric is its own evaluator.

## Public Benchmark → `PublicBenchmark` identifier

A public benchmark is named by its identifier in `PublicBenchmark.BenchmarkId`, with no
`CustomBenchmark`. The evaluation job supports these benchmarks:

- `mmlu_pro`
- `gpqa_diamond`

The criteria entity is still imported into Hub like any other type.

Each emits a primary per-sample metric (`accuracy` for `mmlu_pro` and `gpqa_diamond`, 1 correct,
0 otherwise); the bar means that metric into `benchmark_accuracy` with a `MetricAggregations`
entry and gates it with a `BenchmarkPassConditions` entry such as `benchmark_accuracy >= 0.70` —
see `benchmark-route.md`
Steps 3-4b.

## LLM-as-Judge → `BuiltInEvaluator` identifier

A built-in LLM-as-Judge is named by its identifier string in a scorer's
`BuiltInEvaluator` field (not `Evaluator`), one scorer per built-in metric, e.g. a built-in preset like
`"Builtin.Faithfulness"`, and the metric that preset emits (e.g. `faithfulness`), which
expressions reference by that name or by the identifier. The criteria entity is imported into
Hub like any other type, with no judge model (`evaluation-criteria-schema.md` § Fields). For
online evaluation, a built-in always grades with a service-defined judge model. For offline
evaluation, the `CreateJob` request's `EvaluationMethod.JudgeModelConfig` can name a different
judge, which grades every built-in scorer of the criteria.

A built-in evaluator has no `AWS/Evaluator` document to read, so the author's name check
(`cel-expression-guide.md` § Validation Contract) takes the metric name from
`../../model-evaluation/references/llmaaj-builtin-evaluation.md`'s preset table.
