# Prepared Config

`scripts/choose_compute.py` prints this object. `finetuning` and `training-jobs` consume it as it is and do not rerun a check of compute selection.

## Fields

```text
path                       serverless | serverful, set to the customer's pick after approval, null before; serverful already when explicit_compute.met is true
explicit_compute           {requested, instance_types, met, reason}: requested is true when the request named instance types or asked for serverful compute (for example "my own instances"). met: the named compute passes every check, so it is the pick (no options screen). reason: why it cannot run the job, when not met; the rest of the config is then computed without the named compute
recommended                serverless | serverful, null when neither is eligible
reasons                    plain-English reasons, one per eligible option
signals                    why serverful is recommended: training_plan, row_count, fixed_instances, node_control
longest_row_tokens         the longest row's token count: exact when the customer gave it, else an estimate from the dataset-quality report
longest_row_source         customer | estimate
longest_row_estimate       the estimate_row_tokens.py output (method, tokens_per_char, margin, max_row_chars_basis, column_max_chars and is_upper_bound for the report's column maxima), else null
dataset_rows               the training dataset's row count (S4), else null
dataset_rows_source        customer | dq_report, null with dataset_rows
row_count_threshold        S4: {unit: row_epochs, row_epochs (the technique's value, null when it has none), technique, epochs, epochs_source (job | config | technique_default), trained_fraction 0.9, dataset_row_epochs}. row_count is a signal when dataset_row_epochs reaches row_epochs.
hpo_requested              true when the customer asked for a hyperparameter search (check H)
hpo_signal                 the trigger, H1 to H5, else null
serverful                  present when eligible, else null
  recipe                   Hub recipe name, null for a request with its own script or image
  recipe_family            verl | llmft | unknown (neither name nor image says), null without a recipe
  instance_preferences     up to 5 entries, Active-plan-backed first, then the recipe's types in order
    instance_type
    instance_count
    training_plan_arn      only on an entry backed by an Active plan
    label                  for example: not on the recipe's tested list
  quota_notice             text when no listed type has quota, else null
  scheduled_plan_notice    a Scheduled plan (not started) that could hold one of the chosen recipe's types, else null: plan_name, training_plan_arn, instance_type, instance_count, start_time, text
  longest_row_tokens
  recipe_sequence_length   the recipe's sequence length in tokens
  recipe_length_is_ceiling true when the recipe's length is the most the job uses
  sequence_length_raise_needed  true when the job raises the recipe's length to fit the longest row
serverless                 present when eligible, else null
  config                   the serverless config
  max_sequence_length      the serverless maximum for the model and technique
unmet                      the first unmet requirement of each option, null when eligible
  serverless
  serverful
  codes                    the requirement code of each unmet requirement (for example S3, H, F4), null when eligible
  alternatives             when neither is eligible
```

## Rules for the launching reference

1. Use `serverful.instance_preferences` as the job's instance preference list, in the order given, with the count of each entry. Do not add, reorder or drop entries.
2. Use `serverful.recipe` as the recipe. Do not choose another recipe for the same instance list. A recipe whose family is `unknown` launches like any other; only a verl recipe lists an instance type off its tested list, and only one the request names.
3. Take the token count from `longest_row_tokens` and do not count again. For serverless, `serverless.max_sequence_length` bounds the length setting. For serverful, `recipe_sequence_length` bounds it when `recipe_length_is_ceiling` is true. When it is false, set the length to cover `longest_row_tokens`, and when `sequence_length_raise_needed` is true, tell the customer the job raises the recipe's default and runs only on instances with memory for it. Pass `enforce_sequence_length` to the serverful trainer with the value of `recipe_length_is_ceiling`.
4. Say only the billing sentence in § Presenting serverful, and at the finish the billable seconds it allows, about a serverful job's cost: no rate, total or estimate.
5. The config is the job's only compute input. When the customer asks for a different instance type, instance count or training plan before the job starts, including after seeing the approval summary, do not edit the config or the script: run compute selection again with the request (`customer.requested_instance_types`, or `serverful.byo_instances` for a job with its own script or image) and the row figures from the first run unchanged, paste the new config, and show the approval summary again. When the request fails a check, say `explicit_compute.reason` and keep the current config until the customer chooses.

## Presenting serverful

Show the preference list in order with each entry's instance count. For a plan-backed entry, name the plan. Show the quota notice when it is set. When `scheduled_plan_notice` is set, add its `text` as one line after the list, as information only: the plan has not started, so it is not in the list, not an option to pick, and did not decide the recipe or the recommendation. Do not offer to wait for it or to switch the job to it. Say this sentence, once on each screen where it appears, and nothing more about cost: "This runs on your SageMaker training instances and is billed while it runs; stopping it doesn't refund time already used." It appears under the serverful option on the options screen, in the approval summary, when asking to stop, resubmit or rerun a serverful job, and in the finish report of a serverful job. The finish report may also give the job's billable seconds and instance count, as read: still no rate, total or estimate. Beyond it, show nothing about cost for serverful: no rate, no total, no estimate, no line about a plan's capacity being paid for, and no cost row, cell or note in the serverful column or section, not even "none shown", "not shown" or "no cost" (each reads as free). When you compare the options in a table, leave cost out of the table: give the serverless price on its own line under the serverless option, and the billing sentence on its own line under the serverful option. Say nothing about serverful cost unless the customer asks; then say only that this option shows no cost figure, and do not describe what a training plan covers or what someone paid for it. The customer should know these gaps before choosing:

- The serverful path has no hyperparameter search (check H in `compute-eligibility-checks.md`).
- SFT and DPO have no training-time estimate.
- verl SFT and DPO jobs report no validation curve during training.

A quota above 0 does not mean the instance type has free capacity. Say that a job can still wait or fail for capacity at launch, and that the customer can then retry the same config.

## Recommendation

When `explicit_compute.met` is true there is no recommendation step: the customer named the compute, `path` is already `serverful`, and the launching reference takes the config to its own approval summary. Everything below applies to a request that did not name its compute, or whose named compute failed a check.

The script recommends serverless unless a signal holds: an Active training plan backs an entry of the list, the training dataset's row-epochs reach the technique's S4 value (`row_count`; `row_count_threshold.row_epochs`), the customer prefers fixed instances, or the customer wants control over node count and parallelism. A Scheduled plan is never a signal. When S4 is the reason, give the row count and where it came from (an estimate is called one), the epochs, the row-epochs and the technique's value. The customer decides either way: the recommendation is not a default, and nothing launches, no approval summary is written and no job is created until the customer picks. When only one option is eligible, that option is the recommendation, and the unmet requirement of the other is part of what the customer sees.

## At launch

The launching reference submits the prepared preference list. SageMaker starts the job on the first listed type with capacity. To say which instance a job runs on, read `ResourceConfig.SelectedInstanceType` and `ResourceConfig.SelectedInstanceCount` from `DescribeTrainingJob` (`aws sagemaker describe-training-job --training-job-name <name> --query ResourceConfig`). `ResourceConfig.InstanceType` is empty for a job started from a preference list and `InstanceCount` is 0: that is not a missing field, so never tell the customer the description does not report the instance type. The two Selected fields appear once the job has started; before that, say it is still waiting for capacity and show the preference list.

When SageMaker rejects the request because a listed type's quota is in use by another job, or the job fails with `InsufficientCapacityError`:

1. Tell the customer what happened.
2. ⏸ Offer to retry the same prepared config, and nothing else: no second instance type, training plan, serverless or other Region unless the customer asks. A retry is a new job, so it needs the customer's yes.
3. Do not switch to serverless, and do not change the list on your own initiative, because a shortage affects both options.

When the job fails because a row is longer than its length setting, the failure comes from the recipe template in the training container, not from serverful compute, and the row-length figure was too low. Stop, tell the customer the row length the error reports, and ask how to go on: shorten or drop the long rows (`../dataset-transformation/overview.md`), or raise the length where `recipe_length_is_ceiling` is false (`overview.md` Section 1.5). Do not shorten rows or relaunch on your own initiative.

When `quota_notice` is set, tell the customer before launch how to request the increase (Service Quotas, quota name `<instance type> for training job usage`). Do not submit the request.
