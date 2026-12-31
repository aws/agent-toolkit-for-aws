# Metric Sources

Where the sweep's objective comes from, and how to tell a bad score from a broken one.

| Mode | Objective | Jobs per trial | Read from |
|------|-----------|----------------|-----------|
| `eval_score` | the evaluation's `evaluation.objective_metric` | 2 | the evaluation's `_scores.json` in S3 |
| `ft_loss` | the fine-tune's own last reading of its loss or reward metric | 1 | the fine-tune job's CloudWatch log |

`eval_score` measures downstream quality of the tuned model, which is what the
customer cares about. `ft_loss` is a cheaper proxy: how well the fine-tune fit its
own data, which is not the same as being a better model for the task. It is not
available for every model (below).

## `eval_score`: the results JSON

No API field returns an evaluation's score; the scores file the evaluation writes
to S3 is the only source. The manifest records the evaluation's job name, and the
scorer reads that job's newest `run-*/eval_results/_scores.json` under
`<evaluation.s3_output_path>/<job name>/`, through the SDK's
`GenAIEvaluationExecution.scores()`.

### What one evaluation costs

An evaluation's size is set by its dataset and `evaluation.sampling_config` `MaxRecords`
(1 to 50 rows; absent scores the whole dataset); a fine-tune's is set by the training
dataset. Each evaluation of a fine-tuned model also serves it on a GPU endpoint the
service provisions for that run
([model-evaluation](../../../model-evaluation/overview.md) § *Execution role permissions*),
and a judge or custom-scorer criteria also calls its judge model or scorer Lambda. Every
trial pays for one evaluation, `budget.n_trials` times, which is why the row cap is
asked for even when the objective is settled.

Do not quote a figure for either side. The sweep prints a token projection after
trial 1, but it counts the fine-tunes only: an evaluation reports no token count. Give
the user that number and say the evaluations come on top.

### Finding the number

`evaluation.objective_metric` is read by exact name. The SDK flattens
`_scores.json` into each metric's bare name, taken from the first task that reports it,
plus `<task>_<metric>` for every task. When several tasks report a metric, its bare
name is the first task's value; name `<task>_<metric>` to rank on one task's copy. A
missing name is refused, and the error lists the names present; a value that is not a
finite number is refused too.

A built-in judge (`Builtin.*`) reports its score as the task's `mean`, so the name its
criteria's CEL expression binds is not a scores key: `helpfulness >= 0.75` reads
`{"helpfulness": {"mean": ...}}`, which flattens to `helpfulness_mean` and `mean`.
Rank on `<task>_mean` there.

### A score below chance means broken, not bad

On a multiple-choice benchmark an untrained model still scores at chance: 0.25 for
`gpqa_diamond`'s four options, 0.10 for `mmlu_pro`'s ten. The SDK does not report
option counts, so confirm against the benchmark's documentation. A score below
chance almost always means answers are not being scored, most often because a
generation cap under chain-of-thought cuts off the final answer, which then scores
zero. The sweep does not check this; investigate before trusting the ranking.

## `ft_loss`: the fine-tune job's log

The metric depends on the trainer behind the model's recipe, its recipe family.
The sweep reads the family off the recipe at startup and refuses `ft_loss` for a
pair the table below does not give a metric; Nova DPO is one, since its log prints
the loss but not the reward margin. The refusal comes from the running sweep job,
not from Step 3b, so check the pair here before choosing `ft_loss`.

| Recipe family | Technique | `ft_loss` reads (direction) | ASHA polls (MLflow) |
|---|---|---|---|
| `llmft` | `sft` | `eval_total_loss` (minimize) | `total_loss` |
| `llmft` | `dpo` | `rewards/margins` (maximize) | `rewards/margins` |
| `verl` | `sft` | `train/loss` (minimize) | `train/loss` |
| `verl` | `dpo` | `dpo/reward_margin` (maximize) | `dpo/reward_margin` |
| `verl` | `rlvr` | `critic/rewards/mean` (maximize) | `critic/rewards/mean` |
| `verl` | `rlaif_builtin` | `critic/rewards/mean` (maximize) | `critic/rewards/mean` |
| `verl` | `rlaif_custom_prompt` | `critic/rewards/mean` (maximize) | `critic/rewards/mean` |
| `nova` | `sft` | `reduced_train_loss` (minimize) | `reduced_train_loss` |
| `nova` | `dpo` | none: `ft_loss` is refused | `train_rewards_margins` |
| `nova` | `rlvr` | `critic/rewards/mean` (maximize) | `critic/rewards/mean` |

A pair not in the table has no `ft_loss` metric and no early stopping.

verl's SFT recipes never validate and Nova's SFT logs no validation loss, so for
those the objective is the training loss. It keeps falling with more epochs, so a
sweep over `max_epochs` leans toward the longest runs; prefer `eval_score` when the
budget allows.

LLMFT SFT's log name is `eval_total_loss`; `val_eval_total_loss` is the MLflow name
and matches nothing in the log. A serverless fine-tune has no
`AlgorithmSpecification` to register `MetricDefinitions` on and returns no
`FinalMetricDataList`, so the sweep scrapes `/aws/sagemaker/TrainingJobs` itself.
The value follows the metric's name:

```text
100%|##########| 225/225 [05:38<00:00, 1.50s/it, eval_gpt_loss=0.00512, eval_total_loss=0.00512]
```

The last reading is the objective; earlier ones describe a partially trained model.
For SFT's loss, a reading of zero or below (wrong metric or parse error) or a very
large one (divergence) is logged as a warning, not an error, since both are still
rankable. Reward metrics get no such check.

## ASHA's mid-run metrics

Early stopping polls MLflow for the running fine-tune's step-wise history of one
metric per recipe family and technique (the ASHA column of the table in
*`ft_loss`: the fine-tune job's log*). With no metric for the pair, early stopping is off.
These are MLflow names, which can differ from the log names `ft_loss` reads: LLMFT
SFT's log prints the held-out `eval_total_loss`, while ASHA reads the training
`total_loss`.

Readings do appear while the job is `Training`, and `StopTrainingJob` stops a
serverless fine-tune and its billing. Nothing shows in MLflow for the first minutes,
so "no reading yet" is normal and ASHA waits rather than pruning. See
`resume_and_failure.md` for how a pruned trial is treated.

## If the manifest is lost

Nothing rebuilds it from the account. The manifest is the only place the sweep
pairs a fine-tune with the evaluation that scored it. To find a trial's evaluation
by hand, list `evaluation.s3_output_path`: each evaluation writes under its own
job name, which starts with that trial's prefix, `hpo-<sweep_id>-tNN-` (a long sweep
id is cut, keeping `-tNN`).
