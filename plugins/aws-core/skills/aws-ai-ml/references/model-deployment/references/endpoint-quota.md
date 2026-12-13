# Endpoint Quota Before a Deployment

Sub-workflow of Step 4d of `../overview.md`. Before a deployment creates an endpoint, it reads
whether the account's quotas cover the endpoint: for each instance type the endpoint can run on,
and for the account's instances across all endpoints. `../../quota_headroom_check.md` gives the
rules that this check shares with the checks of the other skills: what headroom is, how to run the
script, and how to read a row of its result.

A type that fits its quota can still fail with `InsufficientInstanceCapacity`, and
`capacity-error.md` owns that failure.

This reference reads the instance quotas of a real-time endpoint only.
`../../training-jobs/references/training-quota.md` reads the quotas of a training job, and
`../../model-evaluation/references/evaluation-quota.md` those of an evaluation.

## Prerequisites

- The check calls `servicequotas:ListServiceQuotas`, `servicequotas:ListAWSDefaultServiceQuotas`,
  `sagemaker:ListEndpoints`, `sagemaker:DescribeEndpoint` and `sagemaker:DescribeEndpointConfig`.
  Without the SageMaker three it reads the instances in use with `cloudwatch:GetMetricData` instead.
- The lowest `boto3` release for the count is 1.43.1. An older release drops the instance pools of
  an endpoint from the response.

## Step 1: Run the Check

Run, with the chosen instance type first, then every candidate fallback type, and the instance
count of the deployment (the hand-off's `instance_count` for a JumpStart base model, else 1):

`python3 model-deployment/scripts/check_endpoint_quota.py --region <region> --instance-types <type>[,<type>...] --instance-count <instance-count>`

Run it once for all the types, in the deployment's region, before the pathway's configuration
summary. It prints one JSON object. The steps of this reference read these fields:

- `instance_types`: one row for each type, where `fits` says that the headroom covers
  `instance_count` on that type.
- `account_total`: the row of the account's `Number of instances across active endpoints` quota,
  which every new instance also counts against.
- `usage`: its `source` is `endpoints` when the script counted the instances of the account's
  endpoints.

When the deployment fails with `ResourceLimitExceeded`, run this step again for the failed type,
with the same instance count. Go to Step 3 with the row of the quota that the error names: the row
of that type, or `account_total`. When each row fits, quote the error, and offer an increase of the
quota that it names (`../../quota_increase_request.md`). The desired value is the utilization that
the error gives plus its request delta.

## Step 2: Use the Result

- **Every row fits**: continue.
- **A row with a null `fits`** after the second run (§ Read a Row of
  `../../quota_headroom_check.md`): keep the type.
- **A candidate fallback type that does not fit** (`fits` is false): leave it out of the fallback
  instance types, because its quota cannot take the deployment's instances. Name that type in the
  configuration summary, with its quota and the instances in use.
- **The chosen type does not fit, or `account_total` does not fit, on on-demand capacity**: the
  deployment as chosen cannot start. Go to Step 3.
- **The chosen type does not fit, or `account_total` does not fit, on a training plan or an ML
  reservation** (`reserved-capacity.md`): keep the deployment and skip Step 3. The check has no
  validated reading for reserved capacity (Out of Scope). Name in the configuration summary the
  quota that does not fit. Say that SageMaker rejects the deployment with `ResourceLimitExceeded`
  if that quota applies to the reservation's instances. The user can ask for the increase first
  (Step 4).

The pathway's configuration summary reports the result for each type the deployment keeps: the
quota, the instances in use, and the headroom, or could not check with the error. Report the
account total only when it does not fit or has a null `fits`.

For a question with no deployment (Where to start, under Workflow, in `../overview.md`), report
each row in the reply. Offer the ways forward of Step 3 only for a row that does not fit.

## Step 3: When the Chosen Type or the Account Total Does Not Fit

Read the open increase requests for the quota that does not fit (Step 1 of
`../../quota_increase_request.md`). The offer then names an open request, not a second one.

Tell the user which quota does not fit, by its `quota_name`. Give the quota, the instances in use
(could not check when `in_use` is null), and the instances the deployment asks for. With each offer
of an increase, say what Step 2 of `../../quota_increase_request.md` gives for the offer. That step
says when the user's choice of the increase is the approval of the request. The ways forward:

- **Another instance type**, when a candidate fallback type has a true `fits` and `account_total`
  fits.
- **A quota increase** to `increase_to` (Step 4), or a wait for the open request.
- **Freed quota**, when `in_use` is more than 0: the user deletes or scales in an endpoint they no
  longer use, and Step 1 runs again. Name the quota to free. This reference deletes nothing.
- **A stop**: the user deploys after the quota covers the endpoint.

When another instance type fits and `account_total` fits, do not stop here. Order the candidates
that fit as the **Order** item of Step 4c of `../overview.md` (`fallback-instance-types.md`) says. Recommend the first as the
chosen type, as the pathway reference's instance choice allows. Confirm that type in the pathway's
configuration summary, with its tradeoff (Step 4c). The summary also says that quota set the first
choice aside, and that the user can ask for its increase instead.

When no instance type fits (a candidate with a null `fits` is not one that fits), or
`account_total` does not fit, nothing can deploy until the quota covers the endpoint. Ask the user
to choose among the other ways forward, and recommend the quota increase.

⏸ Wait for the user's choice when no instance type fits or `account_total` does not fit.

## Step 4: Request a Quota Increase

Do Steps 2 and 3 of `../../quota_increase_request.md` with the row's `quota_code` and the
deployment's region. Do its Step 1 first when Step 3 of this reference did not run. The desired
value is `increase_to`, or a higher value that the user asks for. After AWS approves the request,
run Step 1 of this reference again before the deployment.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- The quotas of an endpoint other than its instance quotas, such as request rates and serverless
  endpoints
- Checking the quota of an endpoint on a training plan or an ML reservation
- The account's `Maximum number of instances per endpoint` quota, which limits a deployment with
  a large instance count
- A quota applied at a level other than the account
