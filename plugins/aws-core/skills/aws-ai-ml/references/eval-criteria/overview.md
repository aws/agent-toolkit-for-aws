# Evaluation Criteria

Read, author, version and remove `EvaluationCriteria` (Hub schema v0.1.0) for a model customization project. Each entity holds one benchmark: a **custom benchmark** with one or more scorers (custom scorer ARNs or LLM-as-Judge identifiers) or a **public benchmark** identifier, and its bar as **CEL pass conditions** over that benchmark's metrics — per sample, aggregated, and over the whole benchmark.

The criteria set the bar that SageMaker AI Model Evaluation scores a candidate against, on a public benchmark or on the user's own benchmark, to select the best model for a use case.

The workflow first derives a **metric plan** then **consumes** that plan to author the criteria.

## Prerequisites

- Authoring the criteria file needs no verified environment, but **registering it in
  Hub (Step 6) does** — a region + credentials + endpoint — and every criteria type is
  registered; the Hub reads of Step 0's registered-criteria route need the same environment.
  The custom-scorer path additionally needs a verified environment at Step 4,
  where `Evaluator.create` registers each custom scorer to obtain a real ARN.
  Activate `sdk-getting-started` first if the environment isn't verified before you
  create a custom scorer, run Step 0's registered-criteria route, or reach the Step 6 import.
- Hub permissions are in `references/criteria-permissions.md`. AWS MCP is recommended but not required; the AWS CLI commands work without it.

## Scope and Limits

- **One benchmark per criteria file,** scored by up to 5 `RewardFunction` and `RewardPrompt`
  scorers combined, plus built-in judges (`references/evaluation-criteria-schema.md` § *Constraints*). A condition can gate on the
  metrics of several scorers at once (e.g. `accuracy_mean >= 0.85 && faithful_rate >= 0.95`).
- **One schema version.** Evaluations and training read v0.1.0, which this workflow writes.
- **Monitoring reads the per-sample part.** A criteria authored or changed for a monitoring
  configuration has scorers and `PerSamplePassConditions` only: it follows
  `references/monitoring-criteria-schema.md` (Step 0).
- **Criteria file always; Hub registration for every criteria type** (details in Steps 5–6).
  Once registered, Hub becomes the **authoritative** copy and the criteria file
  drops to advisory — see `references/evaluation-criteria-schema.md` § *Source of Truth*.
  This applies to custom-scorer, benchmark, and built-in LLM-as-Judge criteria alike.
- **Criteria lifecycle.** This skill authors, reads and versions criteria, and removes an unused version on an explicit request. It does not launch evaluation jobs.
- **Quality bar** is the criteria's pass/fail conditions. The **project evaluation bar** is the criteria selected for the project's evaluations; a monitoring configuration may select a different Hub criteria version.
- A **criteria file** is the local JSON entity, retained as provenance after registration. A **Hub criteria version** is one immutable registered version.
- A **registration entry** is the run-log artifact recording a Hub import or verified reuse; **Hub registration** is the import and verification of a Hub criteria version. The iterative training plan records one such entry per run and its evaluations read that version.

## Workflow

### Step 0: Check for existing artifacts

Look in the project directory for:

- `specs/evaluation_criteria_v*.json`, directly under `specs/`.
- `specs/metric_plan.md`.
- The run log's `derive-evaluation-criteria` entries (`run_log.py list --project-dir <project-dir> --step derive-evaluation-criteria`,
  `../directory-management/overview.md` § *Run Log*).

Route on what you find:

- **The user explicitly asks to remove a criteria version:** follow `references/criteria-removal.md`.
- **A registered criteria is named** by the configuration or evaluation the user's ask concerns: follow `references/registered-criteria-route.md` before the criteria-file routes below.
- **A monitoring workflow asks for a new criteria:** author a monitoring criteria (`references/monitoring-criteria-schema.md` § Definition): one scorer whose metrics need no reference answer, and `PerSamplePassConditions` alone over the scorer's own metric names. Step 5 writes the entity to its monitoring path, registered under `register-monitoring-criteria`. The project evaluation bar is unchanged. The scorer and the conditions come from one of two places:
  - **A monitoring request for a new criteria:** Steps 1 to 4 as below supply them from the request, with one scorer (at `references/metric-derivation.md` Step 3c put only one-scorer options to the user: the code-check Lambda, or one judge metric), `PerSamplePassConditions` as Step 3's only level and no threshold left `pending` or `none`, because no evaluation runs before monitoring to set one from and a monitoring criteria needs a condition; the benchmark route does not apply. With no evaluation dataset, or when the project already has `specs/metric_plan.md`, which those steps would write over, in place of those steps recommend a built-in evaluator for the quality the request names, confirm it and ask for its bar on the Step 5 card.
  - **A monitoring workflow starts the authoring from a criteria it read** (Step 1 of `../model-deployment/references/model-monitoring/create-workflow.md`, or a finding of the checks before a summary): `references/monitoring-criteria-schema.md` § From an Evaluation Criteria supplies them instead of Steps 1 to 4, from the read already made, and no other route of this list applies.
- **`specs/metric_plan.md` has a `## Pending thresholds` section and an evaluation it compares
  against has completed:** follow `references/pending-thresholds.md`.
- **The user asks to change the project's criteria:** follow `references/criteria-change.md`.
- **A criteria file exists:** the highest version is current. Present it and ask whether
  the user wants to view it, change it (new version, `references/criteria-change.md`), or start
  fresh. Present it as "the criteria you authored"
- **A metric plan exists but no criteria file:** the plan was derived but never
  formalized — **read `specs/metric_plan.md`** so its evaluator, metric names, and thresholds
  are in context, and take the prompt condition from the `derive-evaluation-criteria` decision
  entry, or before it exists from the prompt files Step 1b wrote (`specs/system_prompt.txt` →
  `canonical`, `specs/base_model_prompt.txt` → `split`, neither → `none`), then skip Steps 1–1c and continue to Step 2, authoring the criteria from the
  plan.
- **Neither exists:** continue to Step 1.

Steps 1, 1b and 1c run in this order because each one's output is the next one's input: the data
description names the output format, the prompt fixes it, and the metric plan checks it.

### Step 1: Inspect the evaluation data

Read `references/data-inspection.md` and follow it. It records an `artifact` entry naming the
saved sample and the description of it. When there is no evaluation dataset it
routes to `references/benchmark-route.md`, which produces the metric plan on its own — then
continue at Step 2.

### Step 1b: Decide the system prompt

Read `references/system-prompt-decision.md` and follow it. It decides the condition (`none` /
`canonical` / `split`) and writes the prompt files, which Step 4 records. If the
`derive-evaluation-criteria` decision entry already exists, read its `system_prompt` and the files
it names instead.

### Step 1c: Derive the metric plan

Read `references/metric-derivation.md` and follow it end to end.

It produces `specs/metric_plan.md` holding the scorers, their gated metric names, the
aggregations, and the thresholds.

### Step 2: Bind the metric names

The criteria's conditions and aggregations reference the metric names the metric plan recorded,
as the exact `snake_case` strings they are. For a metric a scorer emits, the plan's name is the
single source of the metric contract: each scorer's `metrics_list`, each evaluator's declared
`OutputMetrics` and every expression use it character for character. A metric the plan marks as
computed by a custom aggregation is outside that contract (`references/metric-derivation.md`
Step 4).

**These names are now fixed.** On the custom-scorer path they are the contract each scorer must
satisfy in Step 4, not something the scorer gets to choose: a Lambda that emits
`pii_misses` against a plan that says `pii_miss` produces a bar that can never be evaluated,
and an evaluator whose `OutputMetrics` omit a scorer metric the criteria references cannot be its
scorer. `references/evaluator-resolution.md` lists the emitted names for public benchmark and
LLM-as-Judge evaluators if you need to cross-check.

### Step 3: Author the pass conditions

Express the bar as CEL pass conditions over those metric names, using the threshold values the
plan already set. Read `references/cel-expression-guide.md` for the three levels and run its
Validation Contract self-check before continuing:

- **`PerSamplePassConditions`** — what makes one sample pass, for a per-sample threshold.
- **`MetricAggregations`** — the aggregation the plan's Aggregation column names for each metric
  or per-sample condition the bar is set on, under the `Name` it gives. For a `custom`
  aggregation, `references/custom-aggregation.md` Steps 1–3 run here, and its Step 5 apart from
  the `Reference`; this workflow's Step 5 card then carries the declared metrics and the S3 key.
- **`BenchmarkPassConditions`** — the plan's thresholds on those aggregations, for example
  `accuracy_mean >= 0.85`. Only these decide the verdict; a criteria without them reports
  scores and the sample pass rate with no verdict.

A plan threshold on a rate or a mean ("at most 2% missed PII") is a benchmark condition over a
`mean` aggregation. A public benchmark means its primary per-sample metric (`accuracy` for
`mmlu_pro` and `gpqa_diamond`) into `benchmark_accuracy` and gates that one benchmark condition
(`references/benchmark-route.md`).

Thresholds come from the metric plan (with their recorded basis) — do not re-infer them. Leave
out every condition whose threshold the plan marks `pending` or `none`, and keep the aggregations
it reads, so the evaluation reports their values. When no condition is left at a level, omit that
field from the document: Hub import rejects an empty `PerSamplePassConditions`,
`MetricAggregations` or `BenchmarkPassConditions` list.

### Step 4: Resolve the evaluator to a concrete reference

The metric plan already chose the scorers — do not re-decide them here. Read
`references/evaluator-resolution.md` for how to resolve each one to a concrete value
(custom-scorer ARN vs. identifier string), including creating a scorer the user doesn't have.

**Do not start building a custom scorer before Steps 2–3 are done.** The criteria is what the
scorers are built to satisfy; reversing the order is how a session ends with a registered Lambda
and no quality bar. Build each to emit exactly the Step 2 names the plan asks that scorer for, and
register it with those names as its `OutputMetrics`.

The criteria is written with a real, concrete `Evaluator` for each custom scorer, resolved at this
step — never a placeholder, never deferred to a later run. Creating a custom scorer needs a verified
environment (see Prerequisites).

Once the evaluator is resolved, and unless the entry already exists, run the writer
(`../directory-management/overview.md` § *Run Log*) with `--kind decision --step
derive-evaluation-criteria --iteration 0 --status derived` and the fields `scorer` (`{id, arn,
code_path}` of the scorer that emits `primary_metric`, `null` for what it lacks), `primary_metric`
(the plan's gated metric that a scorer emits; when the criteria has no bar, or every gated metric
is an aggregation's own output, the plan's primary metric, `references/metric-derivation.md` Step 4)
and `system_prompt` (Step 1b's fields; `null` on the benchmark route, which skips Step 1b). The
iterative-SDG plan reads this entry.

### Step 5: Name, confirm, and write the criteria file

**This step is not optional and cannot be deferred.** The criteria file is this skill's
deliverable; resolving an evaluator in Step 4 produced an evaluator, not a bar. Never end the
workflow, and never hand off to `model-evaluation`, with a registered scorer and no criteria file.

If the user hasn't named the entity, derive a short lowercase-with-hyphens one from the use
case (e.g. `clinical-triage-bar`) — see `references/evaluation-criteria-schema.md` for the
`HubContentName` pattern, and put the active project id in the name as that reference
says. The entity carries the name as its `DisplayName`.

Show the criteria name/version, scorers or public benchmark, its pass conditions and aggregations by level (or, without a bar, that the run reports scores with the verdict `NONE`), the pending thresholds the criteria leaves out, prompt condition and output path in one compact summary. A custom aggregation adds the pair used (classification or grouped), the metric names its entry declares, the placeholder values the pair was filled with, any helper extended beyond the template, and the free S3 key its aggregator is uploaded to, where the object stays because every job of that criteria version reads it; say that whether the confirmed account and region run custom aggregations is confirmed when an evaluation job is created, not at import. For a change, show changed values and name what is retained; provide the full entity on request. Ask for approval to save there, upload any aggregator, and register the criteria with `ImportHubContent` (Step 6).

State that import submits no evaluation and creates an immutable Hub criteria version. Removing it is a separate permanent action through `references/criteria-removal.md`; changing or undoing a consumer's selection leaves that version and its criteria file in place.

The prompt condition comes from Step 4's `system_prompt`, or from the registered-criteria route's fetched description and resolved prompt records. State it in the criteria's
`Description` too, so it travels into Hub with the quality bar. When Step 0's
registered-criteria route sent you here, the card also says what that route's § *The Step 5
card* lists. For a monitoring criteria, `references/monitoring-criteria-schema.md` says what else
the card shows, and when it asks for a bar and is shown again.

⏸ Finish the turn with this card and wait for explicit user approval before writing the criteria file, its import code, or the Hub criteria version, or uploading an aggregator. This checkpoint applies when a route returns here and within an autonomous iterative-SDG run: choosing autonomous mode does not approve an immutable criteria registration. Once selected, that run keeps the version through its iterations and does not repeat this checkpoint unless it authors different criteria.

On approval, write the entity — conforming to `references/evaluation-criteria-schema.md`
(shape + versioning) — to `specs/evaluation_criteria_v<version>.json` (`1.0.0` on first create), or to the output path approved through the registered-criteria route. A custom aggregation's aggregator is uploaded in this step as well, to the key the entity's `Aggregator.Reference` names, unless this version keeps the `Reference` it already had (`references/custom-aggregation.md` Step 4). A monitoring criteria conforms to `references/monitoring-criteria-schema.md` and goes to its monitoring path. For an **update**, bump the version and write a new file, leaving the prior one in
place. Report the path.

### Step 6: Register in Hub

Read and follow `references/registration.md` for the approved import, exact-version reuse and read-back. Step 6a compares an existing version, Step 6b executes the import, and Step 6c verifies the returned ARN and status. Writing import code alone does not complete registration.

## References

- `references/registration.md` — Step 6's import/reuse procedure and exact-version read-back.

- `references/metric-derivation.md` — derives the metric plan (Success Tenets → aspects → scorers → metrics and aggregations → thresholds) that this workflow consumes.
- `references/data-inspection.md` — samples the evaluation dataset and describes it, marking each property invariant or variable (Step 1). Routes to the benchmark route when there is no dataset.
- `references/benchmark-route.md` — the metric plan for a benchmark evaluator: pick the benchmark, get its dataset into S3, gate its one metric.
- `references/registered-criteria-route.md` — the registered-criteria route of Step 0 (a criteria version a monitoring configuration or an evaluation names): whose it is, the Hub read-back, the hand-off to Step 5, and the version and name a new version takes.
- `references/criteria-change.md` — changes the project's criteria into a new version: a threshold, a metric or aggregation, or a scorer.
- `references/pending-thresholds.md` — sets the plan's pending thresholds from the evaluations they compare against and registers the version that gates on them.
- `references/criteria-removal.md` — ownership and reference checks, explicit approval, and completion reporting for removing an unused version.
- `references/criteria-permissions.md` — caller grants for Hub discovery, reads, imports and explicitly requested removal.
- `references/system-prompt-decision.md` — decides whether the evaluation needs a system prompt, authors it, and writes the prompt files (Step 1b).
- `references/evaluation-criteria-schema.md` — entity JSON shape (Hub `AWS/EvaluationCriteria` v0.1.0), required fields, naming rules, constraints. Conform to this when writing the file; the Hub enforces it on import.
- `references/monitoring-criteria-schema.md` — the monitoring criteria online monitoring reads (scorers and per-sample conditions only), the checks before a summary approves one, and authoring one from an evaluation criteria.
- `references/cel-expression-guide.md` — the three condition levels, names, the supported CEL subset, the division guard, and examples.
- `references/custom-aggregation.md` — the `custom` aggregation: when it is the right tool, filling the aggregator and its single-pass check, the smoke test that must pass before an upload, where the files live, the criteria entry, and reading its metrics and errors.
- `references/evaluator-resolution.md` — how to resolve each evaluator type to a reference; delegates custom scorer creation to `../model-evaluation/references/create-reward-function.md`.
- `references/troubleshooting.md` — the verified account and region, and the common `ImportHubContent` / `DescribeHubContent` failures with their fixes. Read it when Step 6 fails.

## Scripts

- `scripts/dq_to_data_profile.py` — converts a Data Quality report into the data sample and the label-distribution profile (`references/data-inspection.md` Step 3).
- `scripts/validate_aggregator.py` — the read-only validator that compares a custom aggregation's aggregator with the single-pass check over `aggregator_samples.jsonl`, in several batch sizes and orders, before the aggregator is uploaded (`references/custom-aggregation.md` Step 3).

## Code templates

- `code_templates/import_evaluation_criteria.py` — the `ImportHubContent` template that submits the criteria to Hub (Step 6), for every evaluator type. Emit it in either mode and **execute** it (Step 6b); it records the accepted import as `submitted`, and Step 6c verifies the exact version is `Available` and records the registration. Uses the boto3 `sagemaker` client because there is no PySDK wrapper for `AWS/EvaluationCriteria`.
- `code_templates/aggregator_source_template.py`, `code_templates/aggregator_single_pass_template.py` — the custom aggregation's aggregator and the single-pass check, copied into the project and filled (`references/custom-aggregation.md` Step 1).
- `code_templates/aggregator_grouped_source_template.py`, `code_templates/aggregator_grouped_single_pass_template.py` — the same pair for a run whose rows belong to groups, such as tasks that each have their own label set, gated on an accuracy averaged over those groups (`references/custom-aggregation.md` Step 1).
- `code_templates/criteria-bar-policy.json`, `code_templates/criteria-discovery-policy.json` — the IAM policy files `references/criteria-permissions.md` fills on request.

## Reading the criteria back

Readers that hold a registered ARN use its coordinates directly (`references/registered-criteria-route.md`). Readers starting from a criteria file follow `model-evaluation` Step A. Candidate discovery for monitoring is owned by Step 1 of `../model-deployment/references/model-monitoring/create-workflow.md`. Only readers without a known hub run Step 6c's AI Registry lookup.

The **write** side is different: `code_templates/import_evaluation_criteria.py` stays Python
because `ImportHubContent` has to build the double-encoded `HubContentDocument` envelope.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Changing the scorer while editing a registered criteria. The registered-criteria route keeps the scorer.
- Editing criteria that another project registered, when it has no pass conditions, or adding a condition level it lacks.
- A custom aggregation whose metric neither `code_templates/aggregator_source_template.py` nor `code_templates/aggregator_grouped_source_template.py` computes, such as a cost-weighted error.
- Cohen's kappa over rows that hold several tasks, each with its own label set.
- Removing a criteria version while a known consumer references it, or when the reference scan is incomplete.

Removal eligibility is owned by `references/criteria-removal.md`; load that procedure only for an explicit removal request.
