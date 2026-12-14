# Hosting Quota Before an Evaluation

Sub-workflow of § Candidate and scorer support of `../overview.md`, for a candidate that the service
hosts: an open JumpStart base model or a fine-tuned model package. For each such evaluation, the
service starts one SageMaker AI recommendation job, which hosts the candidate on a temporary GPU
endpoint. The service selects the instance type. This reference reads the headroom of the quotas
that this hosting counts against, before the launch. `../../quota_headroom_check.md` gives the
rules that this check shares with the checks of the other skills: what headroom is, how to run the
script, and how to read a row of its result.

The service hosts no Bedrock candidate and no existing SageMaker endpoint: skip this reference for
them. The quota on the evaluation jobs themselves is not a quota of this reference: § How the
evaluation runs of `../overview.md` owns a rejected `CreateJob` call.

## Prerequisites

- The launch template `../code_templates/genai_evaluation_sdk.py`, which submits the evaluation
  that this reference describes. If that file is not in this skill, this reference does not
  apply: its check is no check of an evaluation that `../overview.md` starts. Say so, and do not
  report its result for such an evaluation.
- The check calls `servicequotas:ListServiceQuotas`, `servicequotas:ListAWSDefaultServiceQuotas`,
  `sagemaker:ListAIRecommendationJobs`, `sagemaker:ListEndpoints`, `sagemaker:DescribeEndpoint` and
  `sagemaker:DescribeEndpointConfig`. Without the SageMaker four it reads what is in use with
  `cloudwatch:GetMetricData` instead.
- The lowest `boto3` release for the two counts is 1.43.1.

## Step 1: Run the Check

Run, with the number of evaluations of such candidates that this launch starts together (one for
each candidate model):

`python3 model-evaluation/scripts/check_evaluation_quota.py --region <region> --evaluations <evaluations>`

Run it in the region of the evaluation, before the configuration summary. It prints one JSON
object. The steps of this reference read these fields:

- `recommendation_jobs`: the row of the `Maximum number of parallel AI recommendation jobs` quota.
  Its `in_use` is the AI recommendation jobs that run, and its `fits` says that the headroom covers
  `evaluations`.
- `account_total`: the row of the account's `Number of instances across active endpoints` quota,
  for one instance for each evaluation.
- `gpu_headroom`: each GPU instance type whose endpoint quota has headroom, with that headroom.
- `gpu_no_headroom`: each GPU instance type whose endpoint quota has no headroom, with its
  `quota_code`, `quota`, `in_use` and `increase_to`.
- `hosting_fits`: true when `account_total` fits and a GPU instance type has headroom. False when
  `account_total` does not fit, or when no GPU instance type has headroom. Null when the script
  could not decide.
- `usage`: where each `in_use` came from, for `recommendation_jobs` and for `endpoints`.

A null `hosting_fits` has the rule of a null `fits`. Its error is in `usage` or in `quotas_detail`.
With no error there, Service Quotas lists no endpoint quota of a GPU instance type in the region:
report that.

## Step 2: Use the Result

The configuration summary reports the result: the parallel AI recommendation jobs (the quota, the
jobs that run, and the headroom), and whether a GPU instance type has endpoint headroom. Report
`account_total` only when it does not fit or has a null `fits`. Say that the service selects the
instance type. Name no type as the one the evaluation runs on. The check does not read which
instance types the service can host the model on. A true `hosting_fits` is thus no proof that the
evaluation fits: say that a GPU instance type has endpoint headroom, and no more.

For a question with no launch, report the same result in the reply.

When a quota does not fit, say so in that summary. Give its `quota_name`, the quota, what is in use,
and what the launch asks for. Give its ways forward, and recommend the first one whose condition
holds. With an offer of an increase, say what Step 2 of `../../quota_increase_request.md` gives for
the offer. The user's reply to the summary decides. It approves the launch as it is, or it picks a
way forward. A pick of fewer evaluations approves that smaller launch. A launch after a wait or
after an increase gets the approval of the configuration summary again.

- **`recommendation_jobs` does not fit:** SageMaker can refuse the AI recommendation job of an
  evaluation that the quota does not cover. That evaluation then fails soon after it starts.
  SageMaker can also accept such a job, so report this row as a risk, not as a sure failure. The
  ways forward:
  - When the headroom is more than 0: start only as many evaluations as the headroom covers, and
    the others after one ends.
  - When `in_use` is more than 0: wait, because the AI recommendation jobs that run hold the quota
    until they end.
  - Request a quota increase to `increase_to` (`../../quota_increase_request.md`, with this row's
    `quota_code`).
- **`account_total` does not fit:** the endpoints of the account leave room for fewer evaluations
  than the launch starts. The ways forward:
  - When the headroom is more than 0: start only as many evaluations as the headroom covers.
  - When `in_use` is more than 0: the user deletes or scales in an endpoint they no longer use, and
    Step 1 runs again. This reference deletes nothing.
  - Request a quota increase to `increase_to` (`../../quota_increase_request.md`, with this row's
    `quota_code`).
- **No GPU instance type has headroom** (`gpu_headroom` is empty, and `hosting_fits` is false):
  the service finds no GPU instance type that the endpoint quotas permit, and the evaluation fails
  for quota. The ways forward:
  - Evaluate through an endpoint that already serves the model, as § Choosing the candidate of
    `../overview.md` describes.
  - When a row of `gpu_no_headroom` has an `in_use` of more than 0: the user deletes or scales in
    an endpoint of that type, and Step 1 runs again.
  - Request a quota increase for a GPU instance type that the user names, to the `increase_to` of
    its row in `gpu_no_headroom` (`../../quota_increase_request.md`, with that row's `quota_code`).
    Say that the service still selects the instance type. An increase for one type is thus not
    sure to make the evaluation fit.

## When an Evaluation Fails for Quota

When the `FailureReason` names a failed AI recommendation job, `hosting-fallback.md` owns the
recovery, and this section is its quota-help choice.

The `FailureReason` of a `Failed` evaluation of such a candidate can name a quota: the parallel AI
recommendation jobs, or the endpoint quota of an instance type. Run Step 1 again. Tell the user
which quota the reason names, and the row of that quota from the new result. Offer Step 2's ways
forward for it. A new evaluation is a new billed job: get the approval of the configuration summary
again before it starts.

A `FailureReason` that names capacity and no quota is not a quota failure, and no quota increase
repairs it.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Hosting the candidate of an evaluation in another region
- A quota applied at a level other than the account
