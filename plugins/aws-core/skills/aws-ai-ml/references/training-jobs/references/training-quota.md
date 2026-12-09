# Training Quota Before a Training Job

Sub-workflow of Preflight step 2 of `../overview.md` (a recipe job or a JumpStart job), and of a
serverless fine-tuning job in `../../finetuning/overview.md`. It also answers a quota question on a
training job, with no job to start. It reads whether the account's quotas cover the job, against
what the training jobs that run hold. `../../quota_headroom_check.md` gives the rules that this
check shares with the checks of the other skills: what headroom is, how to run the script, and how
to read a row of its result.

Compute selection (`../../finetuning/references/compute-selection.md`) prepares the instance list of
a job with its own script or image, and of a serverful fine-tuning job. This check never changes
that list.

## Prerequisites

- The check calls `servicequotas:ListServiceQuotas`, `servicequotas:ListAWSDefaultServiceQuotas`,
  `sagemaker:ListTrainingJobs`, `sagemaker:DescribeTrainingJob` and, for a job on training
  instances, `sagemaker:ListTrainingPlans`. Without the two training job actions it reads what is
  in use with `cloudwatch:GetMetricData` instead.
- The lowest `boto3` release for the count is 1.43.90. An older release drops the instance
  preference list of a job from the response.

## Step 1: Run the Check

For a job on training instances, run the instance form. Give the requested instance type first, then
every other type the job can run on, and the job's instance count:

`python3 training-jobs/scripts/check_training_quota.py --region <region> --instance-types <type>[,<type>...] --instance-count <instance-count>`

Add `--spot` for managed spot training, which has its own quotas. The other types that a job can
run on:

- A JumpStart job with no instance override: the requested type is `DefaultTrainingInstanceType`
  of the model's Hub document, and the other types are its `SupportedTrainingInstanceTypes`
  (`aws sagemaker describe-hub-content --hub-name SageMakerPublicHub --hub-content-type Model --hub-content-name <model-id> --region <region> --query HubContentDocument`).
- A job with a prepared compute config: the instance types of its `instance_preferences`, in
  order. When the entries have different counts, run the check one time for each count.

For serverless fine-tuning jobs, run, with the number of jobs that start together:

`python3 training-jobs/scripts/check_training_quota.py --region <region> --serverless --jobs <jobs>`

The script prints one JSON object. The steps of this reference read these fields:

- `instance_types` (the instance form): one row for each type, with its `instance_type`, where
  `fits` says that the headroom covers `instance_count` on that type.
- `account_total` (the instance form): the row of the quota on the instances across all the
  account's training jobs of that kind (on-demand or spot).
- `per_job` (the instance form): the limit on the instances of one job, with `quota` and `fits`. It
  has no `in_use`.
- `training_plans` (the instance form): the Active and Scheduled training plans for training jobs
  that reserve one of the types, each with `name`, `arn`, `status`, `instance_types`,
  `available_instance_count` and `end_time`. Null when the script could not list the plans, with
  the error in `training_plans_detail`.
- `serverless_jobs` (the serverless form): the row of the quota on serverless fine-tuning jobs at
  the same time, where `fits` says that the headroom covers `jobs`.
- `usage`: where each `in_use` came from. A `source` of `training_jobs` is the script's count of
  the jobs that run.

## Step 2: Use the Result

The approval summary of the job reports the result: the quota, what is in use, and the headroom, or
could not check with the error. For a job on training instances, the result is the row of the
requested type. Report `account_total` and `per_job` only when one does not fit or has a null
`fits`. For serverless fine-tuning jobs, the result is the row of `serverless_jobs`. For a question
with no job to start, the reply reports the same result. It gives the ways forward below only when
a quota does not fit.

When `training_plans` is not empty and the user named no plan, name each plan in that summary. Give
its status, instance types, free instances and end time. Say that the job runs on on-demand
capacity unless the user picks a plan. A job takes the `arn` of a plan where its template has a
`TRAINING_PLAN_ARN` setting. A job on a plan still counts against the training job quota of its
instance type ([training plan quotas](https://docs.aws.amazon.com/sagemaker/latest/dg/training-plan-quotas.html)).
When `training_plans` is null, say that the check could not list the plans, with the error.

When the requested type, `account_total` or `per_job` does not fit, the job as requested cannot
start. Tell the user which quota does not fit, by its `quota_name`. Give the quota, the instances in
use (could not check when `in_use` is null, and none for `per_job`), and the instances the job asks
for. Ask the user to choose a way forward:

- **Another instance type** from the result with a true `fits`, when `account_total` fits: show each
  such type with its headroom. Offer only a type the job can run on.
- **Fewer instances**, when `per_job` or the headroom is less than the instance count.
- **A wait**, when `in_use` is more than 0: the training jobs that run hold the quota until they
  end.
- **A quota increase** to `increase_to`. A training workflow does not send the request, which is
  its exception to `../../quota_increase_request.md`. Do Step 1 of that file, which reads an open
  request. Then give the user the row's `quota_name`, its `quota_code` and the value to ask for, for
  a request that the user sends in Service Quotas.
- **Another region**, only when the user names one: run Step 1 there. The data and the job stay in
  one region.

⏸ Wait for the user's choice. Never switch the instance type, the count or the region without it.

## Serverless Fine-Tuning Jobs

When `serverless_jobs` does not fit, the account cannot run that many serverless fine-tuning jobs
at the same time. Tell the user the quota, the jobs that run, and the jobs asked for. Ask the user
to choose a way forward:

- **Fewer jobs:** start only as many jobs as the headroom covers.
- **A wait**, when `in_use` is more than 0: a job that runs holds the quota until it ends.
- **A quota increase** to `increase_to`, explained as Step 2 says and not sent.

⏸ Wait for the user's choice.

## When a Job Fails for Quota or Capacity

- **`ResourceLimitExceeded` at launch:** run Step 1 in the form of the job. Tell the user which
  quota is in use, with the numbers of its row. When the row does not fit, give its `quota_name`,
  its `quota_code` and its `increase_to`, for a request that the user sends in Service Quotas.
- **A capacity failure, or a long `Pending` with no capacity:** the check reads no capacity. Run it
  only when the user asks which instance types have headroom.

The workflow of the job owns what comes next, and the approval of each new job:

- **A job on training instances:** `troubleshooting.md` gives the repair of each failure category.
  For another instance type or a training plan, the result of the check has them: each type with
  a true `fits`, and the plans of `training_plans`. A new job gets the approval of § Preflight and
  confirmation of `../overview.md` again.
- **Serverless fine-tuning jobs:** offer the ways forward of § Serverless Fine-Tuning Jobs. Section 5
  of `../../finetuning/overview.md` names the approval of a new job.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- The quotas of warm pools, processing jobs and HyperPod clusters, and the longest run time of a job
- The quotas of the jobs of a hyperparameter search
- A quota applied at a level other than the account
- Whether a training plan has free instances at the time the job starts
