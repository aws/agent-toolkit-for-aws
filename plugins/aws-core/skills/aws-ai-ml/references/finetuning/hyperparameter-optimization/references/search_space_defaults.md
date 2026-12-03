# Search Space Defaults

Which hyperparameters the sweep tunes, over what ranges, and what is deliberately
left out. The table lives in the sweep's code in the SDK; this document is
the reasoning behind it. These are defaults, not options: there is no
customer-editing path in this release.

## What is tuned

| Knob | Techniques | Range | Why |
|------|-----------|-------|-----|
| `learning_rate` | SFT | log, 1e-5 to 1e-3 | Largest effect on the objective. Log-scaled because it spans orders of magnitude. Below 1e-5 LoRA SFT rarely trains much in 1 to 10 epochs. |
| `learning_rate` | DPO | log, 1e-7 to 1e-4 | DPO's loss, built from log-prob ratios, is sharper than SFT's, and DPO usually starts from an SFT model, so it wants a 10x to 100x smaller rate. |
| `learning_rate` | RLVR, RLAIF (both variants) | log, 1e-6 to 1e-4 | Closer to SFT than DPO: GRPO's ratio bounds each step and its data refreshes every step. |
| `lora_rank` | all | one of 8, 16, 32, 64, 128 | Adapter capacity. A closed set because the recipe declares an enum. |
| `max_epochs` | all | int, 1 to 10 | Searched on purpose; epochs is compute-aliased (below). |
| `adam_beta` | DPO | log, 0.001 to 0.1 | DPO's preference-strength beta, despite the name. Searched so a DPO sweep tunes preference behaviour; the recipe default is 0.01. |
| `kl_loss_coef` | RLVR, RLAIF (both variants) | log, 1e-4 to 1e-1 | Trades reward against drift from the reference model. The recipe declares 0 to 0.1 (default 0.001); the search floors at 1e-4 because 0 switches the KL term off, which is a different algorithm. |

Three dimensions (four for DPO and RL) is the recommended budget. RLVR and RLAIF each
declare 29 settable knobs, `lora_rank` among them with the same enum as SFT.

**DPO's beta is `adam_beta`.** DPO's spec declares 24 knobs and no `beta`; its
preference-strength beta is `adam_beta` (display name "Beta value"), the only knob
DPO has that SFT does not.

## What is fixed, and why

| Knob | Techniques | Why |
|------|-----------|-----|
| `global_batch_size` | all | Tied to epochs (see below). Left at the recipe default, not pinned small. The RL recipes' enum starts at 128 rather than SFT's 8. |
| `lora_alpha` | all | Sets adapter capacity together with `lora_rank`, so searching both spends the budget twice on one axis. |
| `rollout_n` | RL | The batch-size trap again: GRPO's cost scales almost linearly with it, so the searcher would be choosing the bill. One of 1, 2, 4, 8, 16, 32, default 8. |
| `clip_ratio_low`, `clip_ratio_high` | RL | GRPO stability controls (0 to 0.5, default 0.2); a blind sweep is as likely to destabilise training as improve it. |
| `warmup_steps` | RL | Schedule shaping, partly compute-aliased through `lr_warmup_steps_ratio`. Every trial on a verl recipe sets it to 0, so warmup follows the ratio and cannot outlast a short trial. |
| `weight_decay` | RL | Regularisation with a conventional default of 0.01; revisit with expert input. |

### Batch size and epochs are compute-aliased

At a fixed epoch count, optimizer steps = rows / batch size, and held-out loss
follows step count far more than anything about the batch itself. A sweep over
batch size drives it to its minimum and reports a boundary optimum,
indistinguishable from a broken searcher. Pinning it small by hand is the same
confound. **The only reason to change batch size is a memory limit**, such as an
out-of-memory failure.

Epochs has the same problem in a smaller way: part of any gain is "trained longer".
It is still searched, over 1 to 10, because the right epoch count is a real choice
per dataset. Trial cost scales with epochs, so a 10-epoch trial costs about 10x a
1-epoch one; tell the user this at cost confirmation. The cap of 10 bounds that
spread. A winner at the top
of the range may just reflect more training.

### Every range is cut to the recipe's limits

Recipes set each knob's limits per model, and the ranges above can reach past them
(one model's SFT recipe allows learning rates only up to 1e-4). At start-up each
numeric range is cut to the base model's recipe `min` and `max`, and each cut is
logged. A range wholly outside the limits stops the sweep before anything is
submitted.

## Every knob is checked before anything is submitted

At start-up, one value per knob (range middle, integer low end, first choice) is
applied to a throwaway trainer and read back. The job fails fast if a knob is not
settable, that value is rejected, or it does not take. Other rejected values fail
only their trial. Names are checked against the Hub override spec, not the
resolved recipe.

### Nova has no `lora_rank`

Nova's recipes size the adapter with `lora_alpha` alone, so a Nova sweep searches
its technique's space without `lora_rank`, which is dropped
at start-up.

### A recipe that ignores `lora_rank`

verl's Megatron recipes (the Nemotron models) fix the adapter rank in a field the
trainer reads and send `lora_rank` to one it ignores, so every trial would train at
the fixed rank. At start-up the sweep reads the resolved recipe
(`trainer.get_resolved_recipe()`) and drops `lora_rank` from the search space when
the rank there does not follow it.

### The `overrides=` trap

Candidates are applied by assignment (`trainer.hyperparameters.<knob> = value`),
never through `overrides=`, because `overrides=` silently drops any key the recipe
template lacks. `lora_rank` is such a key, so an `overrides=` sweep would report a
search over rank while training every trial at the default. Assignment also raises
on unknown names and out-of-range values, listing what is allowed.

### Remaining limitation

The ranges are static, and declared bounds vary by model. Prerequisite 5 in
`overview.md` checks that each tuned knob exists, not its bounds. A recipe with
narrower bounds or a different enum fails with the SDK's message naming the allowed
values.

## Reading a result

- **Is the objective moving?** A near-flat objective across 15 trials means the
  sweep found nothing, not that the defaults are optimal. See `metric_sources.md`
  for the "below chance means broken" case.
- **Is the winner at a range boundary?** Then the range is misplaced or the knob is
  aliased to training volume. Read a small sweep as directional, not conclusive.
