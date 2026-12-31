# Reserved Capacity at Deployment

Deploys a SageMaker real-time endpoint onto reserved capacity the user holds: a
**training plan** (Flexible Training Plan, FTP) targeted at endpoints, or an **ML
reservation**. The endpoint config names the reservation in
`ProductionVariants[].CapacityReservationConfig.MlReservationArn`, and the variant's
`InstanceType` must equal the reserved instance type. Here "reserved capacity" means a
training plan or an ML reservation, not the `reserved-capacity/` block inside a training
plan, which is not a deploy target.

This applies when deployment creates a **new** endpoint for a JumpStart base model.
An existing endpoint (`add` or `replace`) keeps its own instance type, and a
Bedrock-hosted model has no instance to reserve, so neither asks. A fine-tuned OSS or
Nova model deploys on on-demand capacity (Out of Scope).

## Prerequisites

- Listing training plans needs `sagemaker:ListTrainingPlans` on the caller's role.

## Step 1 — Ask once

If a `capacity_reservation` block is already recorded in this session (model selection
resolved it because the user asked to filter by it), do not ask again: use it. A
`capacity_reservation: none` from model selection's hand-off does not count as an answer,
because selection never asks: ask as below. When model
selection sends the user here to filter by a reservation, start at Step 2: the user has
already said yes.

Otherwise ask the user to choose:

> "Do you want to deploy onto reserved capacity you hold: a SageMaker training plan
> or an ML reservation? Training plans have a fixed end date, and an endpoint stops
> getting instances from a plan when its reserved capacity ends."

The training plans guide describes what happens to running instances when a plan's
capacity ends ([Reserve training plans](https://docs.aws.amazon.com/sagemaker/latest/dg/reserve-capacity-with-training-plans.html);
this behavior may change, so check the guide).

- **No** → record `capacity_reservation: none` and deploy on on-demand capacity.
- **Yes** → resolve it (Step 2) without asking which kind: list the training plans
  first, then ask about an ML reservation only if the user did not choose a plan.

Show reservations to the user by name; the ARNs, which contain an account ID, stay in
the recorded block.

## Step 2 — Resolve the reservation

Resolve in the deployment region (`REGION`): the region the pathway reference's Confirm
Region step resolved, or, during model selection, the region it searches. Ask the user only
if neither the conversation nor the project files give one.

When a reservation cannot be used, tell the user what could not be used and why, then ask
them to choose: deploy on on-demand capacity (billed per instance-hour), fix the
reservation, or stop. Never switch to on-demand capacity without that choice.
During model selection, nothing is deployed yet, so the choices are: continue
selection without the filter, fix the reservation, or stop.
During model selection, the filter uses the reserved instance types alone, so an
account in the plan's or reservation's ARN that differs from the session's account
is not a reason to stop: continue the selection.

### Training plan

The agent finds the plans itself:

```bash
aws sagemaker list-training-plans --region <region> \
    --query 'TrainingPlanSummaries[?Status==`Active` || Status==`Scheduled`].{name:TrainingPlanName,arn:TrainingPlanArn,status:Status,targets:TargetResources,start:StartTime,end:EndTime,avail:AvailableInstanceCount,types:ReservedCapacitySummaries[].InstanceType}'
```

- Keep a plan only when `targets` includes `endpoint`, `status` is `Active`, and
  `avail > 0`. A plan targeted at `training-job`, `hyperpod-cluster`, or `studio-apps`
  cannot back an endpoint. A `Scheduled` plan starts at its `start` time: tell the user
  it is not active yet.
- None usable → say so (name the reason: none found, wrong target, scheduled, or no
  free instances), then ask whether the user has an ML reservation (below). No ML
  reservation → ask the user to choose, as above.
- Name each plan left out and why (wrong target, not active yet, or no free instances).
- One usable plan → ask the user to confirm it or name an ML reservation instead.
  Several → ask the user to choose one; an endpoint uses exactly one plan. Say what
  choosing means: the endpoint runs on the plan's prepaid instances until the plan's
  `end`, then stops getting instances from it, so it has to move to other capacity or
  be redeployed to keep serving.
- After the choice, tell the user: "Your training plan `<name>` ends on `<end>`",
  showing `end` (`EndTime`) as returned, in UTC.
- The types are already `ml.`-prefixed; use them as returned.
- `AccessDeniedException` on `sagemaker:ListTrainingPlans` → tell the user the plans
  could not be read because their role lacks `sagemaker:ListTrainingPlans` (see
  Prerequisites), then ask whether the user has an ML reservation (below); it needs no
  list permission. No ML reservation → ask the user to choose, as above.

Record:

```
capacity_reservation:
  kind: training_plan
  arn: <TrainingPlanArn>
  region: <region>
  instance_types: [<the plan's types, deduplicated>]
```

### ML reservation

The SageMaker API has no operation that lists or describes ML reservations, so the
agent needs two values from the user: the reservation's ARN and the instance type it
reserves. If either is already in the conversation or the project files (for example
`use_case_spec.md`), use it; otherwise ask the user.

- The ARN must have the form `arn:<partition>:sagemaker:<region>:<account>:ml-reservation/<name>`
  (`aws` or another AWS partition, such as `aws-us-gov`)
  and its region must equal `REGION`. If it does not, tell the user it is not a usable
  ML reservation ARN here, then ask the user to choose, as above. Do not guess or
  rewrite an ARN.
- Write the instance type in `ml.<family>.<size>` form (add the `ml.` prefix when the
  user gives `p5.48xlarge`).

Record `kind: ml_reservation`, the ARN, `REGION`, and `instance_types: [<that type>]` in
the same block shape.

## Step 3 — Check that the model fits

The deployed instance type must be one of `capacity_reservation.instance_types`.

- When the selected `instance_type` is already a reserved type, it fits.
- Otherwise read the model's supported inference instance types the way
  `../../model-selection/references/capacity-reservations.md` does. When the model
  supports a reserved type, ask the user to confirm switching `instance_type` to it.
  If the match is unconfirmed (the model lists only the family, not that size), say
  so when asking: the model is not confirmed to run on that size.
- When it supports none, ask the user to choose: pick a model that fits (return to
  `../../model-selection/references/select-for-deployment.md` Step 0 with the block,
  keeping the other filters) or deploy this model on on-demand capacity. On-demand
  capacity is billed per instance-hour on top of the reservation, until the endpoint is
  deleted. A model picked this way re-enters the deployment at Step 4 of `../overview.md`
  (license), because a new model has its own license.

On the reservation path, do not configure fallback instance types (Step 4c of
`../overview.md`): SageMaker rejects instance pools with a training plan ("not supported
with heterogeneous instance pools"; this may change, so check the
[CreateEndpointConfig API reference](https://docs.aws.amazon.com/sagemaker/latest/APIReference/API_CreateEndpointConfig.html)),
and fallbacks with an ML reservation are untested: an instance placed on a fallback type
would run on on-demand capacity and bill on demand. When the reservation has no free
instance, offer deploying on on-demand capacity or waiting for the reservation, not a
fallback type.

## Step 4 — Deploy and verify

Set `CONFIG["capacity_reservation"]` in `../code_templates/deploy-jumpstart-sagemaker.py`
to the recorded block. The template validates it before any API call, deploys through
the same `ModelBuilder.deploy()` call as an on-demand endpoint with
`CapacityReservationConfig.MlReservationArn` added to the endpoint config's production
variant, and after deployment reads the endpoint's live `CapacityReservationConfig`.
For a training plan it also sets `CapacityReservationPreference: capacity-reservations-only`,
which SageMaker requires for training plans (this may change; check the
[ProductionVariantCapacityReservationConfig API reference](https://docs.aws.amazon.com/sagemaker/latest/APIReference/API_ProductionVariantCapacityReservationConfig.html)):
the endpoint launches only into the plan, and
when the plan has no free instance the deploy fails instead of using on-demand capacity.

- Cell 4 raises "is not on the reservation" → `deploy()` returned, so the endpoint
  `[endpoint_name]` exists and bills on demand. Tell the user, then ask them to keep it or
  delete the endpoint, its configuration and Model as Cleanup in the Post-Deployment Summary
  of `deploy-jumpstart-sagemaker.md` describes (permanent).
- Cell 4 fails otherwise (for a training plan, usually because the plan has no free instance) → report
  the error, name the Model and endpoint configuration Cell 3 and Cell 4 created, and ask the
  user to choose: delete them as Cleanup in the Post-Deployment Summary of
  `deploy-jumpstart-sagemaker.md` describes (permanent), keep them and retry when the
  reservation has free instances, or deploy on on-demand capacity (billed per instance-hour).
- Live config names the reservation and every instance is on it (`UsedByCurrentEndpoint` is above 0
  and at least the variant's current instance count) → tell the user the endpoint runs on the
  reservation.
- Otherwise (none or only some of the instances are on it) → tell the user how many instances
  run on on-demand capacity and are billed on demand. Then ask the user to choose: keep the
  endpoint (on-demand instances are billed per instance-hour until it is deleted), or delete it
  as that Cleanup describes (permanent: removes the endpoint, its configuration and
  Model) and retry once the reservation has free instances.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Deploying a fine-tuned OSS or Nova model onto a reservation
- Discovering ML reservations or reading their details
- Reservations in a region other than the deployment region
- Fallback instance types with an ML reservation
- Strict placement (`CapacityReservationPreference: capacity-reservations-only`) for an ML reservation, which fails the deploy instead of using on-demand capacity (a training plan always uses it; see Step 4)
- Moving an existing endpoint onto a reservation
- Extending or purchasing a training plan
- Reserved capacity for an evaluation job's temporary endpoint: the evaluator (`GenAIEvaluator`)
  takes no reservation. To evaluate on reserved capacity, deploy the model onto the reservation
  with this reference, then evaluate that endpoint as an existing SageMaker endpoint candidate
  (`../../model-evaluation/overview.md`)
