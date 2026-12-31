# Evaluating Against a Criteria File and Hub Criteria Version

When the project contains a `specs/evaluation_criteria_v*.json` file (highest version;
authored by the `eval-criteria` skill), it defines the quality bar the model must meet. Use
it to pre-fill the evaluation setup and compare results against the bar — turning the run
into a **baselining** run: measure the model, then report whether it clears the authored bar.

## Step A: Load the bar from its authoritative source

For an evaluation inside the iterative training plan, the bar is the run's `register-evaluation-criteria` entry (the plan's **Prepare evaluator** stage records it once, before any evaluation, and the State View exposes its ARN as `derived_config.evaluation_criteria_arn`). Read that exact ARN through `../../eval-criteria/references/registered-criteria-route.md` § Read the registered version and continue to Step B. Apply those references' resume and failed-read rules instead of taking a local-file fallback. A later import or project evaluation bar change does not replace the run's entry. Other evaluations use the branches below.

**The criteria file is not automatically the bar.** Read the highest-version
`specs/evaluation_criteria_v*.json` directly under `specs/` to find its benchmark, then
resolve the registered entity from Hub — every criteria type (a `CustomBenchmark` whose scorer is an
`Evaluator` ARN or a `BuiltInEvaluator`, or a `PublicBenchmark`) is imported into Hub, so the
bar lives in Hub for all of them.

Select its hub and content name:

- First list the `register-evaluation-criteria` artifacts using the shared writer
  (`../../directory-management/overview.md` § Run Log). Use the latest entry whose `document`
  path matches this criteria file once both are resolved to absolute paths; `registered` and `reused` qualify. Its ARN supplies the hub and
  content name through `../../eval-criteria/references/registered-criteria-route.md` § Read the registered version. Require its criteria version to match the criteria filename's version; a discrepancy stops and asks rather than substituting another version.
  A matching `submitted` entry is an accepted import awaiting verification: resume `../../eval-criteria/references/registration.md` Step 6c with its ARN and the verified environment. Do not import again or use it as the bar before that verification.
- For older entries without `document`, use the latest whose content-name segment matches the
  entity `DisplayName`. If the names differ and no path identifies the registration, discover candidates through `../../model-deployment/references/model-monitoring/create-workflow.md` Step 1, including known hubs, and ask the user to choose a matching entity. Do not infer the Hub content name from the entity.
- With no recorded registration, use the entity `DisplayName` as the Hub content name for first import. Run `../../eval-criteria/overview.md` Step 6 to pre-check, import or verify reuse of this criteria file. If its file/import has no Step 5 approval, return to that step first. That workflow owns approval, collision handling and registration. Use a hub the user already named; otherwise Step 6c resolves the AI Registry hub. Only that last branch runs the lookup.

For a recorded registration, apply `../../eval-criteria/references/registered-criteria-route.md` § Eligibility for selection and use its exact-version read. Use the fetched entity. The same read verifies the returned ARN after a first import or reuse.

Report a failed read using that route's error guidance and `../../eval-criteria/references/troubleshooting.md`. If access remains blocked, ⏸ ask whether to fix it and retry or evaluate against the criteria file as-is; only the user's explicit choice permits that fallback, and the results must say Hub could not be confirmed. A resumed training run's registered bar never takes this criteria-file fallback.

If a `ProjectId` is active, the criteria is also discoverable through the
project — see `../../projects/references/resource-discovery.md` — since the import tags it with
`sagemaker:project-id`.

Use the **fetched** entity as the bar for the rest of this reference unless the user explicitly approved the criteria-file fallback above. Do not silently substitute a criteria file — that is the drift this split exists to prevent.

Then sanity-check whichever entity you loaded: confirm it parses as JSON and conforms to
`../../eval-criteria/references/evaluation-criteria-schema.md` (`SchemaVersion` `0.1.0`, one benchmark). If it's
malformed or missing fields, tell the user and ask whether to fix it via the `eval-criteria`
skill or proceed with a manual setup — don't silently ignore a broken bar.

## Step B: Derive the evaluation type from the criteria

Read the benchmark of the entity you loaded in Step A — `PublicBenchmark`, or the scorers in
`CustomBenchmark.Scorers` (PascalCase, matching the Hub schema) — and map it to an evaluation type:

| Benchmark | Evaluation type | Notes |
|---|---|---|
| `CustomBenchmark` with at least one scorer `Evaluator` — a SageMaker Hub content ARN (`arn:...:hub-content/...`) | **Custom Scorer** | The criteria names the registered evaluators. Skip scorer-type selection and skip `create-reward-function` — the evaluators already exist. When a scorer is a `BuiltInEvaluator` or a `RewardPrompt`, set `[JUDGE_MODEL_ID]`: the model the `RewardPrompt` evaluators' `JudgeModels` name, or the one `llmaaj-evaluation.md` Step 10 selects. The criteria names no judge, so the job grades every built-in and `RewardPrompt` scorer with this one. |
| `PublicBenchmark.BenchmarkId` — `mmlu_pro` or `gpqa_diamond` | **Benchmark** | The job still needs the benchmark's records in S3, in the format `benchmark-evaluation.md` gives. |
| `CustomBenchmark` whose scorers are all `BuiltInEvaluator` — `Builtin.*` identifiers (e.g. `Builtin.Faithfulness`) | **LLM-as-Judge** | Use the matching judge presets. |

For a criteria with a `custom` aggregation, confirm the job's execution role can read its
`Aggregator.Reference` object before the run, since the job reads it as that role
(`../../eval-criteria/references/criteria-permissions.md`):

```bash
aws iam simulate-principal-policy --policy-source-arn <execution-role-arn> \
  --action-names s3:GetObject --resource-arns arn:aws:s3:::<bucket>/<key>
```

`EvaluationResults[0].EvalDecision` is `allowed` when the role's identity policies grant the read.
The check does not see the bucket policy or a KMS key policy, so on any other decision say
in the configuration summary that the job will likely fail with `ScriptNotReadable`
(`../../eval-criteria/references/custom-aggregation.md` § *Reading the results*) unless the role
gets the `s3:GetObject` grant (`../../eval-criteria/references/criteria-permissions.md`); the
user chooses there. When the call itself is denied (it needs
`iam:SimulatePrincipalPolicy`), say that the check could not run and continue.

Set the evaluation type accordingly and **skip Step 1** (Determine evaluation type) of the
main workflow — the bar already answers it. One criteria is one run: every scorer grades the same
responses in it, so do not split a criteria with code-check and judge scorers into a second
LLM-as-Judge evaluation.

## Step C: Carry the conditions forward

From the criteria, record:

- `PerSamplePassConditions` — the `Name` and CEL `Value` of each check that decides a sample.
- `MetricAggregations` — each aggregation's `Name`, `AggregationType` and `MetricName`, or its `OutputMetrics` names when the type is `custom`.
- `BenchmarkPassConditions` — the `Name` and CEL `Value` of each check that decides the criteria.
  Without them the run reports scores and the sample pass rate with no verdict.
- The metric names the conditions and aggregations reference — the scorers' `OutputMetrics`, a
  built-in judge's metric, a public benchmark's `accuracy`, or a custom aggregation's declared
  `<Name>.<metric>` names.

Keep these in context — you will report the evaluation's results against them in Step E.
Do not re-ask the user for the metric or threshold; they are in the bar you loaded in Step A.

## Step D: Set the evaluation scope

For **baselining** an open-weight base model, set the evaluation scope to the **base
model** (the base-model-only choice in the scope step) unless the user has clearly asked to evaluate a
fine-tuned model. Resolve the base model ID as usual. Everything else in the chosen
evaluation type's workflow (dataset, region, IAM role, S3 output, MLflow app)
proceeds normally — the bar does not provide those.

## Step E: Report results against the bar

The evaluation job applies the criteria itself: Cell 6 of `code_templates/genai_evaluation_sdk.py`
reads the run summary (`EXECUTION.run_summary()`) and prints the verdict, the sample counts and the
computed values. Do not re-evaluate the CEL expressions client-side; report what the run summary
carries:

- **`verdict`** — `PASS` or `FAIL` from the `BenchmarkPassConditions`; `NOT_EVALUABLE` when one of
  them could not be computed; `NONE` for a criteria without `BenchmarkPassConditions`, which has
  scores and a sample pass rate but no bar to clear.
- **`benchmark_pass_condition.<name>`** — each benchmark condition's outcome. On a `FAIL`, name the
  conditions that failed and, from the values below, each one's shortfall.
- **`aggregation.<name>`** and **`metric.<name>.mean`** — each aggregation, each derived metric and each scorer metric's mean. A `GroupBy` aggregation also reports `aggregation.<name>.<group>` per group, the group's label lowercased with every character other than a letter, digit or underscore replaced by `_`. An aggregation or derived metric without a value carries `aggregation.<name>.error` with the reason instead. A `custom` aggregation reports `aggregation.<name>.<metric>` per metric, or `aggregation.<name>.error` when it failed; a job that failed before inference carries the same `<Code>: <message>` in its `FailureReason` (`../../eval-criteria/references/custom-aggregation.md` § *Reading the results*).
- **`samples.total`, `samples.passed`, `samples.failed`, `samples.not_evaluable`** — how many samples
  passed or failed their `PerSamplePassConditions`. The record carries counts, not a pass rate: a
  sample pass rate is passed / (passed + failed), and not-evaluable samples are reported separately.

Report, for the model evaluated, each benchmark condition with the values it references, then the
verdict. For example, for the base model: `accuracy_mean` 0.81 and `not_wrong_rate` 0.97 measured,
bar `accuracy_mean >= 0.85 && not_wrong_rate >= 0.95`, verdict `FAIL` (`accuracy_mean` short by
0.04).

Report any metric a scorer emitted that no condition references — a diagnostic like
`judge_error`, or a format-validity rate — as context below the verdict. A non-zero `judge_error`
mean, or a judge scorer that left samples unscored, means some samples were never judged, so the
judge metric's own mean is over fewer samples than the run; say so rather than presenting it as a
full-dataset number.

When `specs/metric_plan.md` has a `## Pending thresholds` section, follow
`../../eval-criteria/references/pending-thresholds.md` next.

When `criteria_status` is `unevaluable` or `partially_unevaluable`, some samples could not be
decided: a condition names a metric no scorer emits, or two scorers emit, or a scorer failed on
them. Say
so rather than presenting the verdict as covering every sample; the user may need to align the
criteria's names with the scorers' `OutputMetrics`.
