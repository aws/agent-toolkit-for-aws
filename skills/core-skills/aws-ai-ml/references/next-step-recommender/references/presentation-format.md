# Presentation Format

What the recommendation summary must contain. Every next-step record has one, for every decision. Fill it from the checked record only (`references/next-step-record.md`) and from the files the record names; it adds no decision, number or evidence of its own. The summary is a view of the entry that records the record: the entry holds the record, and nothing reads the summary back in its place.

## Required content

1. **Title.** Name the iteration (0 for a next-step record), the model it is for (`model.id`), and the run-log entry of the analysis it rests on (`gap_analysis_entry`). Give the evaluation it read: `evaluation.results`, `evaluation.primary_metric` with `evaluation.score` on `evaluation.rows` rows (`evaluation.split_role`), and `evaluation.target`, or that no target was given.
2. **Decision.** The `decision` and, for `train`, its `technique`; for `stop`, its `stop_reason`. The lean (`lean`: its name, the signal it read and the signal's value), and the measurement verdict (`measurement`, with each issue when it is not trusted).
3. **Why.** The `rationale`, then each piece of evidence it rests on, named by path or entry id as the record names it.
4. **What changes.** One item per lever (`levers`), with what changes, the evidence it rests on, the expected effect and its size, the cost, and whether it can be undone. A `stop` has none, and the section says so.
5. **Synthetic data handoff.** When the record has a `data.sdg` block, show the whole block, so the summary shows what the synthetic-dataset-generation skill receives:
   - `use`, `spec_action` (with `rewrite_reason` for a rewrite), `spec_path`, and `from_spec_path` when the action changes or reuses a spec;
   - each `targeting[]` entry: the target, its `evidence_path` with the number of ids it holds, `min_rows` or `target_share`, the `anchor_selector`, and each item of `constraints_to_add` and `checks_to_add`;
   - each `input_data[]` entry: its role, selector, `ids_path` and row count;
   - the job fields: `num_samples`, `generator_model`, `verification_mode`, `verifier_model` and `output_format`.

   When there is no `data.sdg` block, say that no synthetic data is generated.
6. **Alternatives.** Each option considered and not chosen with its reason (`alternatives`).
7. **Handoff.** `handoff.reference` and `handoff.inputs`, and that the user starts it; nothing is launched. For `stop`, say that there is no handoff reference.
8. **Limitations.** Each warning the checks raised, as one sentence, and each unavailable noise band or MDE that `rationale` names (R-8).

Do not show the content of any evaluation row. Cite rows only by the id files the record names (Standalone Data Rule in `overview.md`). The gap analysis itself (categories, per-split scores, comparisons and noise bands) is the gap-analysis summary report, `<project-dir>/manifests/gap_analysis_summary_iter_{N}.md` with `N` the iteration of the analysis entry `gap_analysis_entry` names (*Save and present* in `gap-analysis/overview.md`); link it rather than repeat it.

## Recording

The summary's path is `<project-dir>/manifests/recommendation_summary_iter_0.md`. A summary is never overwritten: when that path already holds an earlier record's summary (a second recommendation), use `recommendation_summary_iter_0_v{K}.md` with the smallest K from 2 that is free. A summary that no entry's `report` names (its write failed) is overwritten by the retry.

Render the summary from the checked record before recording it, and record both together: the writer command that records the record (Validation in `references/next-step-record.md`) names the summary's path in the entry's `report` field. Record nothing until the summary file exists.

Present the summary and its path at the user's choice (Workflow step 5 in `overview.md`).
