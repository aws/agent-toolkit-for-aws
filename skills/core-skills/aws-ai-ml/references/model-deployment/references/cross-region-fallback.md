# Cross-Region Fallback for a JumpStart Base Model

Sub-workflow of `deploy-jumpstart-sagemaker.md`, entered when the user picks "Another
region" in `capacity-error.md`. When every instance type of a new JumpStart endpoint failed for lack of capacity, it
checks the regions the user chooses for the same model and the user's quota, shows what it found as
a plan, and, once the user approves it, tries deploying in those regions one at a time until one
succeeds. The
endpoint is standalone.

A standalone endpoint is a full endpoint that the user manages themselves: nothing after deployment
follows it to the other region, because evaluation, monitoring, and the SageMaker project only work
with resources in the project's region.
The **project's region** is the region in the active project's `ProjectArn`, else the session REGION
from `sdk-getting-started`.

## When to Offer It

Offer it only when all of these hold:

- The pathway is the JumpStart base model one, and a capacity error is known for the instance types
  tried: from a failed deployment (its `FailureReason`) or from what the user reports.
- The plan has no evaluation or monitoring of this endpoint after deployment: neither
  `<project-dir>/specs/PLAN.md` nor the user's requests include evaluating or monitoring the
  deployed model.
- No SageMaker endpoint URL is configured for this environment (`AWS_ENDPOINT_URL_SAGEMAKER` or
  `AWS_ENDPOINT_URL`, or an `endpoint_url` in the AWS config file): a configured URL, such as a VPC
  interface endpoint, serves one region.
- The endpoint is real-time: the deployment sets no `async_inference` block (Out of Scope in `async-inference.md`).

When the plan includes evaluating or monitoring the endpoint, do not offer it. If the user asks for
another region anyway, handle it in Step 1: say that the plan's evaluation and monitoring would
not work on an endpoint in another region, and ask the user to choose between keeping the plan (the
other ways forward in `capacity-error.md`) and dropping those steps from it to continue here.

## Step 1: Choose the Regions

Start here only after the user picked this way forward.

Take the instance count from the hand-off's `instance_count` (the count the failed deployment asked for), and the model version from its `model_version`. When it is `None`, read the version the
current region deploys:
`aws sagemaker describe-hub-content --hub-name SageMakerPublicHub --hub-content-type Model --hub-content-name <model-id> --query HubContentVersion --output text`.
List the regions the account can use with
`aws account list-regions --region-opt-status-contains ENABLED ENABLED_BY_DEFAULT --query "Regions[].RegionName"`;
when that is denied, `aws ec2 describe-regions --query "Regions[].RegionName"` lists the same enabled
regions.

Name only the instance types known to have failed, from the error or the user's own words; never
extend a failure to types that were not tried. Ask the user to choose the regions to check, in one
question that tells the user:

- **What choosing does:** the agent runs a read-only check on every region picked: whether the model
  is offered there, and the endpoint quota. It then shows a plan with what it found, and nothing is
  deployed until the user approves that plan. The check can't see capacity: a region only proves it
  has room when a deploy there succeeds.
- **Where requests go:** requests to the endpoint, and the data they carry, are processed in the
  region it ends up running in.
- **The endpoint is standalone**, as defined above; when a SageMaker project is active, add that the
  project won't track it.
- **The regions to check:** pick any number, or describe them ("any US region", "all of them").

The regions are every region in that list except the current one, grouped by geography, nearest to
the current region first, with none chosen in advance. Each region is its code and name only (for
example, `us-east-1`, US East (N. Virginia)): no descriptions, tags or badges, such as size,
availability, popularity or "recommended". Closeness is the only basis for the order: no source tells
the agent which region has capacity or when it frees up, so never say or imply either. Do not describe
the endpoint as only for testing. A description such as "any US region", "anywhere outside the EU" or
"all of them" is an answer too, resolved against the list, nearest first. Word the choice as approval
of the read-only check, never of a deployment.

The regions the user chooses are permission to look in them (Step 2), and nothing more: they never
approve a deployment, even when the request says to go ahead. A region choice the user already made
(for example "just try any US region") answers this step; resolve it and continue. Until then, make
no AWS call in any region but the current one, not even to list or describe existing resources there;
after it, only Step 2's check in the chosen regions.

⏸ Wait for the user to choose the regions, unless they already did. Record the choice by running the
writer (`../../directory-management/overview.md` § _Run Log_):
`run_log.py write --project-dir <project-dir> --kind approval --step cross-region-check --iteration <n> --status approved --field regions='["<region>", ...]'`.

## Step 2: Look in the Chosen Regions

Run, in the `sdk-getting-started` environment, with the regions comma-separated, nearest first, and
the instance types the user confirmed:

`python3 model-deployment/scripts/check_cross_region.py --regions <region>[,<region>...] --model-id <model-id> --model-version <model-version> --instance-types <type>[,<type>...] --instance-count <instance-count> --home-region <current-region> --inference-config-name <inference-config-name>`

Omit `--inference-config-name` when the hand-off's value is `null`. The check returns within about
20 seconds: a region still waiting then is reported as it stands, with `quotas_read: false` when its
quotas were not read in time (they count as unknown), or with reason `timeout`. Add `--only-instance-types` only
when the user opted out of an instance pool (Step 3). It is read-only and checks every region at once.
Per region it reports whether the confirmed setup fits (`eligible`), why not (`reason`), each
instance type's endpoint quota (`null` means it could not be read, and the deploy is then the check),
for a region that fits, `instance_pool`: the confirmed types that fit there, followed by the config's
other types there that fit, closest first, at most 5, so a single confirmed type still gets
fallbacks; and, for a region where the confirmed setup does not fit, `alternatives`: other
instance types it offers that fit, closest to the confirmed types first, under
`alternatives_config`. That is the confirmed inference config when the region has it, else the
region's config closest to it (`null` is the model's default). `model_version`, present only when the
region's hub does not have the version from Step 1, is the version it has, and the region was checked
with that one. Read the hourly price of each instance
type the plan will name as Step 4c of `../overview.md` (`fallback-instance-types.md`) reads prices, for that region.

When the check counted a region's endpoints, each instance type there also has `in_use`: the
instances of that type that those endpoints hold. A type then fits on its headroom (the quota minus
`in_use`). Without `in_use`, it fits on the quota alone. Each region also has `account_total`: its
`Number of instances across active endpoints` quota, with `in_use` when the check counted the
endpoints. A region whose `account_total` does not cover the instance count does not fit
(`no_quota`), whatever its instance types. The count of a region's endpoints has the prerequisites
of the check of `endpoint-quota.md`.

## Step 3: Show the Plan and Get It Approved

Show the user, from what Step 2 found, every region they chose, as one list in the order the agent
will try them: regions that fit the setup, nearest first, then regions that fit with other instance
types or another model version, nearest first, then the skipped ones with their reasons. Every region
that fits in any way is in the plan by default; the user can drop any region, reorder them, or opt out
of the added types. Give each region one of these statuses, in these words: **Fits your setup**
(`eligible`, no `model_version`), **Fits with model version <version>** (`model_version` present),
**Fits with other instance types** (only `alternatives`), or **Skipped** (with the reason). Never call
a region or an instance type "available" (say it is offered there, or has quota): the check reads the
model, instance types and quota, not capacity. Never mark an option "recommended". For a region with `quotas_read: false`,
say its quotas could not be read in time, so the deploy there is the check.

- **Each region, in the order to try them:** its `instance_pool` (for a region with only
  alternatives, those alternatives, in their order), as an instance pool: the confirmed
  types first, in the order the user confirmed them, then the added types ordered by ascending hourly
  price as Step 4c of `../overview.md` (`fallback-instance-types.md`) orders fallbacks, each with its quota and hourly price; or, for
  a region that does not fit, why not. Say which types were added for the pool and that the user can
  opt out and deploy only the confirmed types: then run Step 2 again with `--only-instance-types`. A region with `access_denied` or
  `blocked_by_policy` is not in the plan: say the credentials in use cannot read that region (an IAM
  or organization policy limits it), quote its `detail`, and say that a deployment there needs the
  same access, so it can be added once that access is granted and the check is run again. A region with `endpoint_url_configured` is not in the plan: say that a SageMaker endpoint URL is configured for this environment, quote its `detail`, and say that the URL serves one region (When to Offer It). For `no_quota`, name the instance types
  that need quota, or the account total when `account_total` does not cover the deployment. A quota increase is possible.
  For that increase, run Step 1 of `endpoint-quota.md` with that region. Then follow `../../quota_increase_request.md`
  with the `quota_code` and the `increase_to` of the row that does not fit. For a region with alternatives, show
  them with their prices and the config they belong to, saying when it differs from the confirmed one.
  For a region with another model version, name both versions.
  Show the instances in use of each type next to its quota, when the check counted them. When it did not, say that
  the instances in use there are unknown, so a quota that is in use still shows as a fit.
- **What the agent then does on its own:** deploys in the regions in order until one succeeds. A
  region that fails for lack of capacity has its endpoint, endpoint configuration and models deleted
  (permanent) before the next one. After 3 failed regions the agent stops and asks before trying more.
- **Deployment:** the same model, version (the one read in Step 1, or the region's own where it
  differs), inference config and instance count, on each region's instance pool or alternatives. No
  data capture, and trace capture off, because the agent does not monitor this endpoint.
- **Cost:** each endpoint bills per instance-hour while it runs, even when idle, until the user
  deletes it. Do not advise deleting it when done testing.
- **Where requests go** and **the endpoint is standalone**, as Step 1 said.
- **License:** present the model's license as Step 4 of `../overview.md` says.

When no region fits and none has alternatives, say so and return to the other ways forward in
`capacity-error.md`.

⏸ Wait for the user to approve the plan and accept the license terms. Then record the approval by running
the writer: `run_log.py write --project-dir <project-dir> --kind approval --step cross-region-fallback --iteration <n> --status approved --field regions='[{"region": "<region>", "instance_types": [...], "inference_config_name": "<name>", "model_version": "<version>"}, ...]' --field model_version='"<version>"' --field standalone_endpoint=true`.

## Step 4: Deploy, Region by Region

The deployment itself is the main workflow's: for each region in the approved plan, in order, without
asking again, run Steps 4 to 7 of `deploy-jumpstart-sagemaker.md` with the region as its
region, the approved plan in place of Step 4's approval, and only these changes:

- `[REGION]` and every `--region` are this region's; `model_version` is the plan's version for this region, and the inference config and
  instance types are the plan's for this region, as `CONFIG["instance_type"]` and, in order and at
  most 4, `CONFIG["fallback_instance_types"]`; `TRACE_CAPTURE_ENABLED = False`.
- Before Step 5, record the attempt by running the writer:
  `run_log.py write --project-dir <project-dir> --kind decision --step cross-region-attempt --iteration <n> --status launched --field region='"<region>"' --field endpoint_name='"<endpoint-name>"'`.

Read the outcome: on success, go to Step 5. On a capacity error, delete what the attempt created with
that reference's Cleanup, `--region <region>` added to each command, and continue with the next
region. On any other error, stop and handle it as that reference's Common Issues say. Record each
outcome with the same writer and the same `region` and `endpoint_name` as its `launched` entry, so a
later turn can match them:
`run_log.py write --project-dir <project-dir> --kind decision --step cross-region-attempt --iteration <n> --status <deployed|capacity-failed|failed> --field region='"<region>"' --field endpoint_name='"<endpoint-name>"'`
(`capacity-failed` after the deletion).

**The fallback outlives the turn.** When the turn ends while the endpoint is still creating, as Step 7
of that reference allows, tell the user the region, the endpoint name, and that the agent continues
the approved plan, with no new approval, the next time they write or ask for its status. At the start
of any later turn, when the run log has a `cross-region-attempt` entry with status `launched` and no
later entry for the same endpoint, first read
`aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --region <region> --query "[EndpointStatus, FailureReason]"`
and act on it as above: `InService` is success, `Failed` with a capacity reason is a capacity error,
any other `Failed` is another error, and `Creating` means it is still running: say so.

After 3 regions failed for lack of capacity, report them and ask the user whether to try the remaining
ones. ⏸ Wait for the user's answer. When no region is left, say so and return to the other ways
forward in `capacity-error.md`.

## Step 5: After Deployment

Give that reference's Post-Deployment Summary, with `--region <region>` in every command, the region
named along with the regions tried before it, and these changes: in place of the monitoring offer,
say the endpoint is standalone and skip Step 6b of the main workflow; in place of the advice to delete
the endpoint when done testing, say it bills per instance-hour while it runs, even when idle, and give
Cleanup as the way to delete it whenever the user decides to.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this
reference. If the user's request matches one of these, let them know and proceed with best-effort
guidance using general AWS knowledge:

- Copying model weights or other data to another region

<!-- markdownlint-disable-file MD033 -->
