# Presentation Format

What the gap-analysis summary must contain. Fill it from the iteration's analysis (*The analysis entry* in `references/io-contract.md`), after *Save and present* in `overview.md` records it, and from the GapAnalysis job's summary, whose `comparisons` blocks the analysis names; save the filled summary to the file *Save and present* names, which also says what is presented.

## Required content

1. **Heading** — `Gap Analysis Summary — Iteration {N}`, the model evaluated (the model the user or the calling plan step named), and the evaluation harness version when the run records one.
2. **Scores** — the dev score of the key metric first, with its change against the previous iteration, the `init_from` model, and the base, each with the noise band and a "within noise" mark when the change lies inside it, or the reason a comparison is unavailable. Then seed, and train_probe labeled as train-side fit. Pass rates beside the scores, and the candidate's serving caveat beside them when its evaluation launch entry records one (`serving_caveat`). At iteration 0, the run-to-run variation and how it was set (`run_to_run_variation[].value` and `how`) and the MDE (`splits.dev.mde`); a dev noise band exists only on a comparison, which the iteration-0 job has none of.
3. **Where it fails** — per split: the categories by share of failures and counts, with the analysis's severity/trend interpretations, and the structural categories with their counts.
4. **What changed** — per split, the fixed and broken ids against the `init_from` model and the base (their counts, with a few ids as examples), the category share changes, and the summary's `diff_counts` against the previous iteration.
5. **Signals** — not-data-addressable categories; measurement issues (gold noise, scorer false negatives and false positives) with their counts, pointing to the scorer check (*Scorer inspection* in `references/io-contract.md`); the scorer-suspect kinds confirmed as scorer defects and those dismissed, and the rows inspected; for each candidate trained with a reward, its reward kinds with the training curves and comparisons behind them, or the reason they are null.
6. **Label coverage** — label coverage from the GapAnalysis job's summary (`splits.<split>.labeling`), with the count of failing rows left unlabeled per split.
7. **Largest gaps** — with their evidence (seed or train_probe id files and counts), stated as evidence for the next step, not as a chosen lever.
