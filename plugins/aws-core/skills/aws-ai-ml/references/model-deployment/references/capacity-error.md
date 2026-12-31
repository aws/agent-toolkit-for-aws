# Capacity Error on a New Endpoint

When a new endpoint fails because SageMaker could not provision the instances
(`InsufficientInstanceCapacity`, `CapacityError: Unable to provision requested ML compute capacity`),
give every way forward in one reply, with one recommendation, and let the user choose. This reference
is the whole path to that reply: read no other reference, and run no script, before it. The one exception
is `fallback-instance-types.md`, for the GPU-count and container rules of a Multi-Adapter Endpoint (Step 2).

Until the user chooses, change nothing: do not delete the failed endpoint, its configuration or its
model, and do not retry. A failed endpoint runs no instances and does not bill. Do not check again what
the conversation already shows, such as the failed endpoint's status.

When the user's message already picks a way forward (for example "just try any US region", or "try
the other instance types"), do not ask again: go to Step 3 and follow that choice.

## Step 1: Read the Model's Configs

When the conversation does not already show the model's inference configs and their instance types,
read them with at most two read-only calls in the current region. Use the commands below, not
`../../model-selection/scripts/get_model_details.py`, even when an earlier turn ran it: this reply
runs no script, and that run's output in the conversation may be cut off.

- When the user named the model but not its ID, find it:
  `aws sagemaker list-hub-contents --hub-name SageMakerPublicHub --hub-content-type Model --name-contains <words> --query "HubContentSummaries[].HubContentName"`.
- `aws sagemaker describe-hub-content --hub-name SageMakerPublicHub --hub-content-type Model --hub-content-name <model-id> --query HubContentDocument --output text`
  (add `--hub-content-version <version>` when the user gave one). Each entry of `InferenceConfigs`
  is a config; its instance types are the `SupportedInferenceInstanceTypes` of the components it
  names in `InferenceConfigComponents`, else the document's own.

Make no other AWS call before the reply, and none in another region.

## Step 2: Offer the Ways Forward

Name only the instance types that failed (from the error, or the user's own words); never say that
types that were not tried, or all types, are out of capacity. When the user says every type failed but
only some are named, in the error or in their words, the named ones are the failed ones and the rest
count as untried: say so in one line and do not ask, since the instance pool includes them either way.
When no failed type is named, the types of the failed deployment are the failed ones, and the user's
word extends them: "every type" to every type of that deployment's config, "every type the model
supports" or "every type and every config" to every type the model's configs list. Say in one line
which types that makes and that it rests on what they said.

Then ask one question that offers these ways forward:

- **Instance pool here**, when the config has untried types: retry in this region with the failed
  types plus the config's untried types as fallbacks, named. SageMaker provisions the first one it can.
  On a new fine-tuned OSS Multi-Adapter Endpoint, offer this only for a LoRA model (_How to check if a model was
  LoRA or FFT fine-tuned_ in `overview.md`), and only untried types that meet Step 4c's GPU-count and container
  rules (`fallback-instance-types.md`); a pool that breaks one fails in Cell 4 before the endpoint is created, and
  Cell 3's Model remains (Common Issues in `deploy-oss-sagemaker.md`).
- **Different config**, when the model publishes other inference configs with an untried type: each
  with its instance types, the ones that share no type with the failed ones first.
- **Another region**, for a JumpStart base model. Leave it out only when one of these holds, and then
  say in one line which: the model is fine-tuned; this is an `evaluation-hosting-fallback` deployment;
  `<project-dir>/specs/PLAN.md` or the user's requests
  include evaluating or monitoring this endpoint; a SageMaker endpoint URL is configured for this environment
  (`AWS_ENDPOINT_URL_SAGEMAKER` or `AWS_ENDPOINT_URL`, or an `endpoint_url` in the AWS config file;
  `cross-region-fallback.md` § _When to Offer It_). Leave it out for an asynchronous endpoint too. Say in one line that the agent first runs a
  read-only check of the regions the user picks and shows a plan, and that the endpoint would be
  standalone, as `cross-region-fallback.md` defines it.
- **Another model**, for a JumpStart base model, except an `evaluation-hosting-fallback`: that
  handoff must keep the evaluated model, so leave this option out. Otherwise choose a different base
  model and deploy that one instead. Say in one line that the model is chosen through
  model-selection from the live catalog
  (Step 3). When `<project-dir>/specs/PLAN.md` names the failed model, say in the same line which
  plan steps a new model would change, because later steps (evaluation, fine-tuning, monitoring)
  refer to the model by its ID; choosing this option is then the user's confirmation. For a
  fine-tuned model, don't offer Another model; give the reason where you say why Another region
  doesn't apply: this workflow redeploys the fine-tuned artifact as-is.
- **Capacity:** retry later, or ask AWS Support or the account team; a Service Quotas increase does
  not guarantee capacity.

Do not advise deleting the endpoint when the user is done with it, or describe it as only for
testing; the user decides that. Saying a running endpoint bills per instance-hour is fine.

Recommend one option, and say why, from these facts only: the instance pool when the config has
untried types, else a different config that shares no type with the failed ones, else another region
when it applies, else the Capacity option. Another model is offered, never recommended: no fact says a different model's
instance types have capacity. Never say or imply that a region, instance type, model or time is more
likely to have capacity: no source tells the agent that.

⏸ Wait for the user's choice.

## Step 3: Follow the Choice

- **Instance pool here:** continue at Step 4 of `deploy-jumpstart-sagemaker.md` with those types as
  the fallback instance types (Step 4c of `../overview.md`), with a new endpoint name, or the failed
  one's after its Cleanup (Endpoint name below).
- **Different config:** continue at Step 1 of `deploy-jumpstart-sagemaker.md` with the chosen config
  and its instance types.
- **Another region:** continue at Step 1 of `cross-region-fallback.md`.
- **Another model:**
  1. **Route:** read `../../model-selection/overview.md` and follow its base model deployment path,
     which runs `../../model-selection/references/select-for-deployment.md`.
  2. **What carries over:** skip what the failed deployment already settled:
     - the fine-tune-or-deploy question: the goal is base model deployment;
     - the region check and hub discovery: reuse the failed deployment's region and hub;
     - with no use-case spec, every spec step in model-selection and select-for-deployment; the
       next bullet supplies what the spec would have;
     - take the task (model-selection's use case) from the conversation and project files. ⏸ When
       they do not give it, ask the user for it before any catalog run, and do not assume one or
       infer it from the failed model: this overrides model-selection's default of ranking with
       the `none` use case when the user gives none, because the shortlist and the new model's
       config are chosen for that task. When the user's answer still names no task, rank with the
       `none` use case and say that the shortlist is not specific to a task. Take a size ceiling
       or context window only when the user or the project files give one, and do not ask for
       them. They stand in for the spec's Deployment Constraints, which select-for-deployment
       maps to its filters.
  3. **What to exclude:** leave the failed model off the candidate list. When the instance type
     select-for-deployment recommends already failed in this region, say so, recommend the next type
     the model supports that has not failed, and ask the user to confirm it. Leave the failed types
     out of the fallbacks (Step 4c of `../overview.md`).
  4. **The model:** the agent names no model it chose from this reference, the conversation or
     general knowledge, because a model named that way skips model-selection's live catalog check;
     a model the user names goes through model-selection like any other. The model, its
     instance type and its config come from select-for-deployment's hand-off and model-selection's
     confirmation (its EULA check and summary).
  5. **The deploy:** continue at Step 4 of `../overview.md` with the hand-off's `model_id`, so the
     new model's license gate applies, and follow it from there. When `PLAN.md` names the failed
     model, update its model ID in the plan steps the offer named once the new endpoint is
     InService, and tell the user which steps changed.
- **Capacity:** nothing to deploy now; say how to retry when the user is ready.

**Endpoint name:** for a choice that deploys again, the agent proposes a new endpoint name, which
the user confirms in the Step 4 approval of `deploy-jumpstart-sagemaker.md`. Reuse
the failed endpoint's name only if the user asks, and only once the user confirms deleting the
failed endpoint, its configuration and its Model with the Cleanup of `deploy-jumpstart-sagemaker.md`
(permanent).

**The failed endpoint's resources:** the failed deployment wrote no run-log entry, so name the
failed endpoint, its configuration, its Model and any fallback Models the deploy cell printed
(`Fallback Models:`) in the reply, and offer their Cleanup (permanent) once the new endpoint is
InService or the user stops. Nothing here bills, so they need no run-log entry.

For a fine-tuned OSS or Nova model, the same options apply except those Step 2 leaves out for a
fine-tuned model, and the deploy continues in that pathway's reference. For OSS, another configuration or instance type
is chosen in Step 2 of `deploy-oss-sagemaker.md`, then Step 5 is confirmed again, with the endpoint
name as above and that reference's Cleanup. For Nova, follow `deploy-nova-sagemaker.md`.
