# Failure Taxonomy Reference

Canonical category names, which rows the GapAnalysis service labels, trend definitions and sources, and the per-sample pass condition rule. The names and rubric are the ones the service labels with ([the GapAnalysis job](../overview.md)); this file is their one copy on the client. Keep names, rubric, detector thresholds, and trend bands fixed for the life of a run: changing any of them breaks trend comparability.

## Structural Categories (deterministic detectors — free, no LLM)

The service runs these on each failing row's answer, after the reasoning trace is stripped, and writes the hits to the row's `structural_flags`; the summary counts them as `structural` categories. They describe the answer's form; they never exempt a failure from a semantic label.

| Category | Detector logic |
|---|---|
| `placeholder_output` | Prediction (stripped, lowercased) is in: `""`, `"n/a"`, `"none"`, `"null"`, `"todo"`, `"..."`, `"[answer]"` |
| `type_mismatch` | Gold is numeric (parses as float after stripping `$`, `%`, `,`) but prediction is not, or vice versa |
| `length_too_verbose` | `len(prediction) > 3 × max(len(gold), 1)` |
| `length_too_terse` | `len(prediction) × 3 < len(gold)` AND both are non-empty |
| `class_distribution_skew` | Distribution-level (not per-sample). A label class whose per-label fail-rate is ≥ overall_fail_rate + 0.15 AND ≥ best_class_fail_rate + 0.30. Only fires when gold labels form a discrete set (cardinality ≤ 20, ≤ 50% unique). |

A failing row also carries the service's `truncated_class`; its values are in *Field reference — failing rows* in `references/api-output-schema.md`.

## Semantic Categories (service-assigned, one per labeled failure)

The service's judge assigns each labeled failure the single best-fit category, using the **Signals** column as the rubric.

| Category | What it means | Signals (how the judge decides) |
|---|---|---|
| `parametric_knowledge_leakage` | Model outputs facts from training weights rather than from the provided context | Prediction states a fact not present in (or contradicting) the provided context, but plausibly from world knowledge |
| `entity_misattribution` | Model confuses which entity (person, company, clause, product) a fact belongs to | The right fact is attached to the wrong subject; swapping the entity would make the answer correct |
| `temporal_fiscal_confusion` | Model confuses time periods, fiscal years, or date-sensitive quantities | Error is a date/period/fiscal-year mismatch; value is right for a different time frame |
| `math_error_correct_extraction` | Model extracts the right numbers but computes incorrectly | Correct inputs are quoted, but the arithmetic/derivation is wrong |
| `miscalibrated_refusal` | Model refuses when it should answer, or answers when it should abstain | Prediction is a refusal/hedge where gold is a concrete answer (or vice versa) |
| `incomplete_multipart_extraction` | Model answers part of a multi-part question but misses one or more parts | Gold has multiple required parts; prediction covers a strict subset |
| `incomplete_required_work` | The final answer is correct, but a part the output contract requires is missing | A scorer gate for required work (derivation values, steps, a citation) fails while the answer gate passes |
| `span_boundary_mismatch` | The answer selects the right span with the wrong boundaries | The prediction contains the gold span plus extra words, or is contained in it |
| `surface_cue_overreliance` | Model relies on surface features (keywords, format) rather than content | Prediction matches a surface cue (keyword, template, position) but the content is wrong |
| `low_freq_label_undercoverage` | A label class that appears rarely in training is consistently missed at eval | Failures cluster on a rare gold label the model rarely or never predicts |
| `ambiguous_edgecase_routing` | Failure on genuinely ambiguous examples where the boundary between classes is unclear | Gold itself is defensibly debatable; reasonable annotators could disagree |
| `ground_truth_noise` | The gold label itself appears wrong or inconsistent with the input | The prediction looks correct and the gold appears mislabeled; a gold that follows the benchmark's own convention is not noise (Mapping rules) |
| `output_contract_violation` | The response never delivers a gradable answer in the required form | Missing, empty, unparseable, or duplicated final answer; extra text where a bare answer is required; an answer outside a closed label set, even a near-spelling of a label; a stringified message wrapper; reasoning that runs out or loops before an answer |
| `scorer_false_negative` | The answer is correct, but the scorer failed it | The answer matches the gold in meaning (equivalent number, unit, or wording) and the gold is right; the scorer's parsing or matching missed it |

A failure that fits none of these gets `extended.<slug>` (lowercase letters, digits, underscores). Extended categories are not trended until they are promoted to this table.

### Mapping rules

- A gold that matches how the benchmark labels the same situation in other seed rows is a convention of the benchmark, not `ground_truth_noise`: label the failure by what the model missed.
- A judge verdict that a failed row's answer is correct maps to `ground_truth_noise` when the gold is wrong, and to `scorer_false_negative` when the gold is right; a failed row never gets a pass verdict.

## Pass Verdicts (service-assigned, one per labeled pass)

The service labels a pass only when it is near the threshold (Labeling Method).

| Verdict | Signals |
|---|---|
| `pass_confirmed` | The answer is correct for the gold and the input |
| `scorer_false_positive` | The scorer passed an answer that is wrong, not grounded in the input, or a lucky surface match |

## Labeling Method

The client runs no judge. Labels come from a GapAnalysis job on the evaluation, run as `overview.md` says; the job's request and outputs are in `references/io-contract.md`.

**Which rows the service labels.** This is the service's behavior, described so the analysis can state its coverage:

- Only `seed`, `dev` and `train_probe` rows; a train_probe row follows the same rules as a seed row. It never labels `test`. A job holding `selection` rows is submitted as it is: the service seals those rows, reports their aggregates only, and never labels them.
- Every regressed failing row, and every other failing row up to the service's per-split cap (`seed`, `dev` and `train_probe` separately), which the summary reports as `splits.<split>.labeling.cap`. Above the cap it labels a deterministic stratified sample by score, and the summary's per-split `labeling` block lists the failing rows it skipped (`unlabeled_ids`).
- Every near-threshold pass: a pass whose margin in the passing direction is at most a tenth of the observed seed and dev score range, and that is not at the best observed seed or dev score; the same band applies to train_probe passes. A binary score has none. No other pass is labeled.

**Reading the labels.** Take the `gap_rows`, `pass_labels` and `summary` paths from the job's `completed` entry. A failing row's category is its `category` in the failing-rows file; a near-threshold pass's verdict is its `verdict` in the pass-label file. The label coverage stays in the summary (`splits.<split>.labeling`), which the analysis reaches through `labels.gap_analysis_job_entry` (*The analysis entry* in `references/io-contract.md`).

**Unlabeled iterations.** An iteration is unlabeled when no GapAnalysis job completed on its evaluation: then it also has no per-split scores, so the calling plan step reruns the job or says what follows. Within a labeled iteration, a split whose labeling was sampled has unlabeled failing rows (`labeling.unlabeled_ids`). For them:

- Category-based targeting reads the labeled rows only (`ids --category`); an unlabeled failing row still counts as a failure of its split.
- An earlier iteration's semantic categories are not reused: they describe another model's predictions, and targeting evidence is seed or train_probe rows of this iteration; dev rows never originate it.
- Dev labels may prioritize or confirm a target, never originate it.

## Trend Definitions

The service applies these conditions to a category's current and prior shares of failures; the agent records its interpretation in the analysis.

| Trend | Condition |
|---|---|
| `new` | No prior iteration exists |
| `persistent_rate` | Category present in prior; fraction change within ±2% |
| `worsening` | Category present in prior; fraction increased > 2% |
| `improving` | Category present in prior; fraction decreased > 2% |
| `newly_broken` | Category absent in prior, present now |
| `newly_fixed` | Category present in prior, absent now (all failures resolved) |

**Trend sources.**

- **Main-chain job** (it has a prior job, `prior_entry` in its launch entry): take categories, shares, severity and trends from its summary. Read the prior job's client iteration K and its model from the entry `prior_entry` names, and cite each trend as "vs <model> (iteration K)".
- **A chain's first job:** take categories, shares and severity from its summary, but not its trends, which are all `new` without a prior; state that trends are unavailable. Its paired changes against init and the base are its `comparisons` (*Comparisons* in `references/io-contract.md`). Never cite such a job's `trend`, `trend_streak`, `delta_vs_prior` or `data_addressable`.

Severity is the summary's `severity`: the category's share of the failures times how bad its mean score is in the metric's direction (*Failure Score Threshold*, below).

**Not data-addressable.** A category that has been `persistent_rate` or `worsening` on seed or dev for 3 or more consecutive iterations goes in the analysis's `signals.not_data_addressable`. Use the service's `data_addressable` only when the job's prior model is the analyzed model's `init_from` model. Otherwise read the recorded per-split interpretations in those iterations' analyses; when an interpretation is absent, apply this reference to the shares in those iterations' summaries. An unlabeled iteration breaks the streak, because its shares are unknown. The signal tells next-step-recommender that the levers already tried did not move the category (R-5 in `next-step-recommender/references/recommender-rules.md`); it is never a reason to stop.

## Failure Score Threshold

A row passes when its score satisfies the per-sample pass condition `<score> <operator> <threshold>`, with `>`, `>=`, `<` or `<=`: the `PerSamplePassConditions` entry of the run's EvaluationCriteria, which the service applies (`provenance.sample_threshold`). A score equal to the threshold passes under `>=` and `<=` and fails under `>` and `<`. A row's `margin` is positive in the passing direction: `score − threshold` under `>` and `>=`, `threshold − score` under `<` and `<=`. The approved threshold is recorded as `references/threshold-approval-workflow.md` says.

**Metric direction.** Severity and the recorded threshold's `direction` read the metric's direction from the first source that has it:

1. The pass condition's operator: `>` or `>=` means higher is better, `<` or `<=` lower is better. A threshold in the EvaluationCriteria is a success condition, so its operator states the direction (`direction_source` `evaluation_criteria` once registered; `threshold_operator` for a recorded but unregistered threshold).
2. Else the Evaluator's `OutputMetrics` `Direction` (`evaluator`).
3. Else higher is better, assumed (`default`). The analysis states the assumption.

The service follows the same order for its severity and records it as `provenance.metric_direction` and `direction_source` in the summary.

Use the same scoring method and threshold across iterations; switching either breaks trend comparability.

Use the scorer's primary verdict, including for ad-hoc analyses. Missing or non-finite scores remain unknown; nothing replaces them with local exact matching.

<!-- markdownlint-disable-file MD033 -->
