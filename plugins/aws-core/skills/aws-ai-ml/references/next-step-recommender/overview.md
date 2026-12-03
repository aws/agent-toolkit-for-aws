# Next-Step Recommender

Recommends what to do after a model has been evaluated: fix the measurement or the evaluator, repair the data, optimize the prompt, add data, train with a technique, or stop. It decides from evidence: the evaluation's scores and the gap analysis, whose diagnosis is the output of the GapAnalysis job that `gap-analysis` ran (*The GapAnalysis job's output*, below). It submits no GapAnalysis job itself. It answers "what next?" for a model the user evaluated and records a next-step record, which exists only as its run-log entry (`references/next-step-record.md`).

## When to Use

- The user has evaluation results with per-row scores and asks what to do next: "here are my eval results, what next?", "what should I try next?", "how do I improve this model?", "training didn't help, what now?", "should I keep training or stop?".
- The user has a GapAnalysis job's report, or arrives from the next-step statement of `gap-analysis/overview.md`, and asks what it says to do: "what does my GapAnalysis job say I should do?", "recommend a next step from my GapAnalysis report".

Diagnosing failures without a recommendation is `gap-analysis/overview.md`, a "which technique?" question without results `finetuning-technique/overview.md`, a direct request to optimize a prompt `prompt-optimization/overview.md`, and comparing scored candidates `leaderboard/overview.md`.

## Inputs

Use the project artifacts below. The managed jobs process the datasets; the recommender reads their summaries, ids and the bounded samples they return, never an evaluation's rows. Evidence follows the Standalone Data Rule below. The decision rules are R-0 to R-15 in `references/recommender-rules.md`.

| Evidence | Source | Use |
|---|---|---|
| Evaluation results | the evaluated job's GapAnalysis summary, primary metric and any user target (`model-evaluation/overview.md`) | per-split scores, and the gap to that target |
| Analysis | the `gap-analysis` `analysis` entry's `analysis`, when present | the interpretation of the comparisons and the scorer/reward signals; its `labels.gap_analysis_job_entry` names the GapAnalysis job below, whose summary holds the comparisons and their noise bands (`comparisons`) |
| GapAnalysis job output | the job the analysis's `labels.gap_analysis_job_entry` names (*The GapAnalysis job's output*, below) | categories with severity and trends, label coverage, per-split blocks, pass verdicts, and the labeled row ids for targeting |
| Model health | the evaluated job's GapAnalysis `health`: its tripped `health.checks[]`, from which the agent names the cause (*Health and the budget gate* in `gap-analysis/references/io-contract.md`) | whether the model regressed in form, labels or length, and why |
| `init_from`'s job | for a fine-tuned model, the GapAnalysis job of the model it was trained from, on seed and train_probe (R-10) | pass rates, failing and passing ids, completed-response tokens |
| Generation settings | the evaluation's applied decoding, when the user or the run log gives it; otherwise it is unknown: state that in `rationale` | the thinking mode and training lengths |
| Model | the model's thinking mode: from the conversation or the run log first, else the model's chat template in its hub metadata, else ask the user | feasible levers and budgets |
| Data | the user's description of the training data and its location (URI or ARN); the data itself is not read locally | which levers the data allows |
| Reward signals | the analysis's `signals.reward_suspect` (*Reward signals* in `gap-analysis/references/io-contract.md`), for a model trained with RLVR | whether the reward misled training |
| Model lineage | the run log's training entries for the evaluated model first, else the base, technique and training data the user names | prior levers |

### The GapAnalysis job's output

The diagnosis comes from the GapAnalysis job of the evaluated model. The analysis's `labels.gap_analysis_job_entry` is the `id` of that job's `completed` `gap-analysis` `job` entry. That entry names the downloaded category summary (`summary`), failing-rows file (`gap_rows`), pass-label file (`pass_labels`) and pass-sample file (`pass_samples`); its launch entry records `chain` and `prior_entry`. Those entries are *Run-log entries* in `gap-analysis/references/io-contract.md`, and the files' fields are in `gap-analysis/references/api-output-schema.md`; this table names only what the recommender reads from them.

| Field | Read for | Rules |
|---|---|---|
| Category summary `gap_taxonomy.categories[]` and `splits.<split>.categories`: `severity`, `trend`, `trend_streak`, `data_addressable` | which categories to target, ranked on `severity`, and whether the last lever moved them. Trends are read as *Trend sources* in `gap-analysis/references/taxonomy.md` says. The analysis's `signals.not_data_addressable` says the levers tried have not moved a category (the taxonomy's *Not data-addressable* rule says when the service's `data_addressable` counts toward it): a signal to change the lever, never a stop | R-1, R-5 |
| `labeled_count` and each split's `labeling` (`sampled`, `failures_labeled`, `unlabeled_ids`) | label coverage. When a split's `sampled` is `true` (*Labeling Method* in `gap-analysis/references/taxonomy.md`), say so in `rationale`, and size targets from the labeled rows, not from the estimated `count` | R-1 |
| `splits.seed`, `splits.train_probe`, `splits.dev` | per-split scores, pass rates and categories, and the seed and train_probe `passing_ids`. Seed and train_probe originate targets; dev only prioritizes or confirms; how a train_probe score is read is *Scores, categories and verdicts* in `gap-analysis/references/io-contract.md` | R-1, R-10 |
| Failing-rows file `id`, `split`, `category` | targeting evidence, written as a row-id file (`gap-analysis/scripts/read_gap_output.py ids --role seed_failure` or `--role train_failure`, with `--category <name>`) | R-1 |
| Pass-sample file | the model's or `init_from`'s passing responses beside their gold, a bounded sample | R-11 |
| `pass_verdicts.<split>.scorer_false_positive` and the pass-label file's `scorer_false_positive` rows | scorer-defect evidence, a lead for `signals.scorer_suspect` until inspection confirms it | R-12 |
| Categories `scorer_false_negative` and `ground_truth_noise` | scorer-defect leads, and gold noise (a `stop` when the failures are mostly gold noise) | R-12 |
| `comparisons` and `health` | the paired changes against the previous, init and base models with their dev noise bands, and the output health against the base (*Comparisons*, *Noise band and MDE (R-8)* and *Health and the budget gate* in `gap-analysis/references/io-contract.md`) | R-5, R-8, R-10, R-13 |
| `provenance.metric_direction` | which way the key metric improves, for severity and for each expected effect; `higher_is_better` when absent | R-1 |

- **Unlabeled rows.** A sampled split's failing rows outside the failing-rows file have no category; follow *Unlabeled iterations* in `gap-analysis/references/taxonomy.md`.
- **Finding the job.** When a GapAnalysis job ran on the evaluated job (the user names it, or a `completed` `gap-analysis` `job` entry in the project's run log), read the same fields. If no `gap-analysis` `analysis` entry names it yet, run *Diagnose* and *Save and present* in `gap-analysis/overview.md` first. Without such a job, have gap-analysis run one (*Use on an evaluated model* in `gap-analysis/overview.md`) before recommending. Rows of a held-out evaluated set never become targeting evidence (Standalone Data Rule, below). The split tags that make rows targeting evidence are set as *Use on an evaluated model* (step 2) in `gap-analysis/overview.md` says.
- The recommender reads the category summary and row-id files; it does not load the failing rows' text in bulk. Exemplars are a few ids of the failing-rows file and the pass-sample file.

## Workflow

1. **Trust the measurement (R-0).**
   - the evaluation job completed, and a GapAnalysis job on it completed with `health.budget_gate.passed` not `false`;
   - each scorer-suspect kind with rows was inspected, as *Scorer inspection* in `gap-analysis/references/io-contract.md` describes.

   A failed check makes the decision `fix_measurement`, or `fix_evaluator` for a confirmed scorer defect (R-12). Record the result as the record's `measurement`.
2. **Read the diagnosis.** The failure categories, severity, trends, label coverage and pass verdicts come from the GapAnalysis job's output, read as *The GapAnalysis job's output* under Inputs says, with its comparisons and health, and the signals from the analysis.
3. **Read the free signals.** None needs a new job: `init_from`'s GapAnalysis output (R-10), the gold check on the pass-sample file (R-11), and the noise bands and MDE in the job's summary (R-8).
4. **Choose.** The agent determines the decision. For `train`, it chooses the technique by the *Use when* line of `finetuning-technique/references/finetune_technique_selection_guide.md` that the task matches, with the GapAnalysis signals R-10 reads as its evidence. For the training lengths, the job's category summary (which holds `health.current.<split>.completed_response_tokens`) goes in `handoff.inputs`, and the thinking mode is stated in `rationale`. Before any fine-tuning, `optimize_prompt` is a candidate, the cheapest lever (R-3), when prompt-optimization can target the evaluated model (a Bedrock-served model, When to use in `prompt-optimization/overview.md`). For `add_data` handed off to synthetic-dataset-generation, the record's `data.sdg` block names the SDG job it asks for (`references/next-step-record.md`).
5. **Draft, check, and record.** Every recommendation, for every decision, renders its summary from the checked record before it is recorded, and the entry names it (`references/presentation-format.md`). Draft the record, check its rules, render its summary and record its validated `recommend-next-step` entry with the shared writer (Validation in `references/next-step-record.md`). Then recommend the decision and confirm it with the user. Present the summary and its path. ⏸ The user chooses; nothing is launched.

## Standalone Data Rule

- Rows of a held-out evaluated set (`split_role` `heldout`) stay held out: no lever targets them, and no SDG input, target, or repair row comes from them. A targeted lever needs training-side evidence, rows of the user's training data with the model's results on them. The exception is measurement evidence (`measurement` and `evaluator` levers), which may cite any evaluated row, because the scorer is measurement, not training content.
- For corrected labels or a fixed scorer, recommend a new evaluation through the `fix_measurement` or `fix_evaluator` handoff rather than re-scoring stored responses on the client: only a new evaluation gives scores a GapAnalysis job can read.

## Handoff

The record's `handoff.reference` names the reference that carries out the decision, and the user starts it. `fix_measurement` and `fix_evaluator` go to model-evaluation, `repair_data` to dataset-transformation, `optimize_prompt` to prompt-optimization, `add_data` to synthetic-dataset-generation when its lever is `data.sdg` (with the record's `data.sdg` block, which that reference starts from, State C in `synthetic-dataset-generation/overview.md`), or to data-discovery when its lever is `data.collect` (more real data the user finds or brings), and `train` to finetuning-technique. `stop` hands off nothing. For `add_data`, the agent picks the target from the record's lever; when both levers have evidence, it hands off the one with the greater expected effect and puts the other in `alternatives` (R-15). The user confirms the target with the decision (Workflow step 5).

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- DPO as a recommended lever: the GapAnalysis output carries no preference-pair evidence.
- RLAIF as a recommended technique: the record's `technique` is SFT or RLVR, the techniques the GapAnalysis signals can support; for RLAIF, use `finetuning-technique/overview.md` directly.
- A recommendation from an aggregate score without a GapAnalysis job's output.
- Launching the recommended step's jobs from this reference; the handoff's reference launches them.

## References

- `references/recommender-rules.md` — R-0 to R-15.
- `references/next-step-record.md` — the record, its fields and its validation.
- `references/presentation-format.md` — the recommendation summary every recommendation renders, and how its entry names it.
