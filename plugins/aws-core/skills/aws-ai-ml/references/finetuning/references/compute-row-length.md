# Row Length

The longest training row, in the model's tokens, decides whether a row fits the serverless maximum and the recipe's sequence length. This file says how to get that figure. It comes from the customer or from a dataset-quality job, and from nowhere else: do not read, sample, stream, download or count the dataset yourself, in code, a shell command or a job, even when a local copy already exists.

## The customer gives it

When the customer states the longest row in tokens, use that figure and set `longest_row_source` to `customer`. Say it is their figure when you show it. Compare it with the limits as given, with no margin: a row at exactly a limit fits it.

## A dataset-quality report

Otherwise the figure comes from a dataset-quality `aggregate/quality_report.json` that ran `character_count` on the training data's text columns. When the project has none for this data and the customer has not given a figure, present the job as the next step, for example "To calculate the row length for compute selection, we'll run a data-quality job on your training data", and offer to run it, following `../dataset-quality/overview.md`, which owns the job and its approval. The customer may give their own figure instead. Never tell the customer you cannot, may not or are not allowed to read, check or measure the data, and do not offer to continue with no figure: that applies only after they decline the job (§ No figure). The job runs in SageMaker and reads the data there; only its report comes into this session. A report made before a step that only drops rows, such as a filter or a train/validation split, still holds: dropping rows cannot make a row longer.

The report gives one maximum per column, not per row, and the longest prompt and the longest completion can be in different rows. Their sum is an upper bound on the longest row. Turn it into tokens with:

```
python3 scripts/estimate_row_tokens.py --quality-report <quality_report.json>
```

The script multiplies the characters by a fixed, conservative 0.5 tokens per character and adds a 10 percent margin; for a preference dataset (`prompt`, `chosen`, `rejected`) it counts the prompt twice, as the DPO trainer packs it. Set `longest_row_source` to `estimate` and put its whole output in `longest_row_estimate`.

`--max-chars` takes a longest-row character count the customer gave, in place of a report. Never pass it a figure computed from the data.

An upper bound above a limit does not show that a row is too long. When it is the only reason a limit is not met, tell the customer the figure is an upper bound (the sum of the columns' maxima at a fixed ratio) and ask for their longest row, naming the limits it decides: the serverless maximum (the S3 table in `references/compute-eligibility-checks.md`) and the recipe's sequence length (`sequence_length_tokens` of the matching recipe in `serverful.recipes`). Use their figure when they give one; keep the bound when they cannot.

## No figure

A training job, where the request named a recipe or the instance or brings its own script or image, has no figure by design: set `longest_row_tokens` to null and ask nothing about rows (`../training-jobs/overview.md` § The customer's data).

When the customer declines the dataset-quality job, it cannot measure the columns, and they do not know their longest row, there is no figure: set `longest_row_tokens` to null, which skips the two length checks, and tell the customer the job stops at launch if a row is too long.

## Showing the figure

Show an estimate as an estimate: the report's column maxima, summed as an upper bound, the fixed tokens per character, and the margin. Do not call it the longest row's exact length.

An estimate can be low, for example for code or text in another language. At launch, a row longer than the job's length setting stops the job, and `references/compute-prepared-config.md` § At launch says what to do then.
