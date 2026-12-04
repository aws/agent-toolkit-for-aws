# Autoscale an Endpoint

Turns on, changes, shows or turns off target-tracking autoscaling
([Automatic scaling of SageMaker AI models](https://docs.aws.amazon.com/sagemaker/latest/dg/endpoint-auto-scaling.html))
for a SageMaker real-time endpoint, in one of two kinds:

- **`variant`:** the instance count of a single-model endpoint's production variant: a JumpStart
  base model, a fine-tuned OSS model on a single-model real-time endpoint, or a fine-tuned Nova model.
- **`inference-component`:** the copy count of one inference component, on an endpoint that already
  has managed instance scaling (§ Inference components), such as a Multi-Adapter Endpoint.

The code is `../code_templates/endpoint-autoscaling.py`, in notebook or script mode. A new endpoint
enters at § During a Deployment; an existing one at Step 1.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Managed instance scaling on an endpoint without it: turning it on for an existing endpoint, or
  setting it on a new Multi-Adapter Endpoint (the OSS deploy cannot set it yet)
- Scale to zero on a base component that has LoRA adapters (a request names the adapter, so the
  scale-out alarm would watch the wrong component), on an asynchronous endpoint, and serverless
  provisioned concurrency
- Step scaling (other than the scale-out-from-zero policy of § Scale to zero), scheduled scaling,
  predictive scaling, and custom or metric-math metrics
- The shadow variant of a shadow test (Step 8 of `../overview.md`; it runs a fixed count)
- An endpoint in another account, and an existing scaling policy that this workflow did not
  create, other than showing it

## Prerequisites

- A verified `sdk-getting-started` environment, with its `REGION`.
- The caller needs `application-autoscaling:RegisterScalableTarget`, `DeregisterScalableTarget`,
  `DescribeScalableTargets`, `PutScalingPolicy`, `DeleteScalingPolicy`, `DescribeScalingPolicies`,
  `DescribeScheduledActions`, `DescribeScalingActivities`, `ListTagsForResource` and `TagResource`
  on the target, `sagemaker:DescribeEndpoint`, `sagemaker:DescribeEndpointConfig`,
  `sagemaker:DescribeInferenceComponent`, `sagemaker:ListInferenceComponents`,
  `sagemaker:UpdateEndpointWeightsAndCapacities`, `cloudwatch:PutMetricAlarm`, `cloudwatch:TagResource`,
  `cloudwatch:DescribeAlarms` and `cloudwatch:DeleteAlarms`, and the first time in an account
  `iam:CreateServiceLinkedRole` for `AWSServiceRoleForApplicationAutoScaling_SageMakerEndpoint`
  ([prerequisites](https://docs.aws.amazon.com/sagemaker/latest/dg/endpoint-auto-scaling-prerequisites.html)).

## Step 1: Read the Endpoint

Run:

- `aws sagemaker describe-endpoint --endpoint-name <endpoint>` and
  `aws sagemaker describe-endpoint-config --endpoint-config-name <config>`. A variant with a
  `ModelName` is kind `variant`, resource ID `endpoint/<endpoint>/variant/<variant>`; one without it
  hosts inference components.
- For inference components: `aws sagemaker list-inference-components --endpoint-name-equals <endpoint>`,
  then `describe-inference-component` for each. The base component has no
  `Specification.BaseInferenceComponentName`; its adapters name it there. The resource ID is
  `inference-component/<base component>`.
- `aws application-autoscaling describe-scalable-targets --service-namespace sagemaker --resource-ids <resource-id>`,
  then `describe-scaling-policies` and `describe-scheduled-actions` with `--resource-id <resource-id>`, and
  `list-tags-for-resource --resource-arn <ScalableTargetARN>`: a target this workflow registered carries
  `created-by=sagemaker-agent-skill`.

When the endpoint is not `InService`, say to come back once it is. When it has more than one
production variant and the user named none, ask which.

**To show autoscaling** (status only): report the bounds, each policy's metric, target value,
cooldowns and scale-in setting, any scheduled actions, the current instance or copy count, and the
last scaling activities
(`aws application-autoscaling describe-scaling-activities --service-namespace sagemaker --resource-id <resource-id> --max-results 5`).
Stop there unless the user asks for a change.

## Step 2: Choose the Settings

The agent proposes each value with its source; the user confirms them in Step 3. A value with no
source (the maximum, or the target) is asked for in the Step 3 summary, not as a question of its own.

| Setting      | Proposal                                                                                                                                                                                                                                                              |
| ------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Minimum      | The current instance or copy count, at least 1 (1 on a new endpoint); 0 only with § Scale to zero                                                                                                                                                                     |
| Maximum      | The user's number; never invent one. It is the user's cost ceiling, and nothing tells the agent what they will pay for. It must be at least the minimum                                                                                                               |
| Metric       | `concurrent-requests`: it counts queued and streaming requests and updates every 10 seconds, so it scales out sooner than `invocations` (requests per minute), which is used when the user asks for it. On a base component with adapters, `concurrent-requests` only |
| Target value | § The target value                                                                                                                                                                                                                                                    |
| Cooldowns    | 300 seconds out and in, the Application Auto Scaling default, unless the user gives others                                                                                                                                                                            |
| Scale-in     | On, unless the user wants the policy never to remove capacity                                                                                                                                                                                                         |

**Maximum.** Read each instance type's endpoint-usage quota as Step 2 of `deploy-oss-sagemaker.md`
does; above it, say scale-out stops at the quota and offer the increase. Price each type in one run of
`../../pricing/references/inference-pricing.md` (SageMaker endpoint part) for the endpoint's region.

### The target value

The target is the metric's value per instance (or per copy) that the policy keeps the endpoint near.
Never propose a number without a measurement behind it. Take it from, in this order:

1. The user's value, which is used as given. When it equals the maximum their own load test or
   benchmark met, say once that the target then has no headroom and suggest about half (item 2 says
   why), but keep their value unless they change it.
2. A benchmark of this endpoint, or of the same model, instance type and configuration, in the
   conversation or the project's run log (Step 0A of `../overview.md`): propose about half of the
   measured maximum (for `concurrent-requests`, the highest concurrency per instance at which the
   benchmark met the user's latency limit; for `invocations`, the requests per minute per instance at
   that point). The target must sit below that maximum, because the endpoint runs near the target and
   a new instance takes minutes to serve; AWS recommends starting at a safety factor of 0.5
   ([load testing](https://docs.aws.amazon.com/sagemaker/latest/dg/endpoint-scaling-loadtest.html)).
   Name the benchmark run and the maximum, and say the target is a starting point to test.
3. Otherwise say that nothing measured gives a target, ask the user for one, and offer a benchmark of
   the endpoint (Step 0A) to measure it. On a new endpoint, the user can also deploy with autoscaling
   off and turn it on after the benchmark.

### Inference components

Copy-count scaling adds copies of a component; managed instance scaling adds the instances those
copies need. It is set in the endpoint configuration, and without it copies can only fill the
instances the endpoint has, so the template refuses: say managed instance scaling is needed and is
Out of Scope here. On a LoRA endpoint the base component scales: its adapters run on its copies, so
they follow it.

### Scale to zero

Only an endpoint that hosts inference components scales to zero, when managed instance scaling's
`MinInstanceCount` is 0; a single-model variant cannot
([scale to zero](https://docs.aws.amazon.com/sagemaker/latest/dg/endpoint-auto-scaling-zero-instances.html)).
With `SCALE_TO_ZERO`, the minimum is 0 copies, and the template adds a step-scaling policy and a
CloudWatch alarm on `NoCapacityInvocationFailures` that adds one copy when a request finds none. Say
in Step 3 that the endpoint bills for no instances once managed instance scaling removes the idle
ones, and that the first request at zero fails while a copy (and, if none is left, an instance)
starts, which takes several minutes.

### What to say about this endpoint

- **Reserved capacity:** on a training plan (`CapacityReservationPreference` is
  `capacity-reservations-only`), an instance beyond the plan's free instances fails to launch, so
  propose at most the plan's instance count as the maximum. On an ML reservation, instances beyond it
  run on demand (`reserved-capacity.md`).
- **Later changes:** while a variant is registered, a new endpoint configuration that changes its
  instance type or removes the variant fails
  ([update endpoints](https://docs.aws.amazon.com/sagemaker/latest/dg/endpoint-scaling-update.html)):
  turn autoscaling off first, then on again after the update.

## Step 3: Summarize and Confirm

Show the user what will change and ask them to approve it. It must state:

- Endpoint and target: `[endpoint]`, variant `[variant]` or component `[component]` (and its adapters),
  region `[region]`, now `[n]` instance(s) of `[instance types]` (and `[n]` copies)
- Action: turn on | change (each changed value as current → new) | turn off
- Bounds: `[min]`–`[max]` instances or copies, and for a component the managed instance scaling
  bounds. When the current count is below the minimum, registering adds capacity now; above the
  maximum, it removes it now
- Policy: `[metric]` target `[value]` ([its source, § The target value]), cooldowns
  `[out]`/`[in]` seconds, scale-in on | off; with § Scale to zero, its step policy and alarm
- What this endpoint adds (§ What to say about this endpoint), when any item applies, and any other
  policies or scheduled actions on the target, which stay
- Cost: per instance-hour for every running instance, from the minimum up to `[max instances]` ×
  `[hourly rate]` at the maximum (with § Scale to zero, nothing once the idle instances are removed);
  the policies' CloudWatch alarms bill as alarms ([pricing](https://aws.amazon.com/cloudwatch/pricing/))
- Undo: turn autoscaling off with this workflow. The endpoint keeps the capacity scaling left it at,
  which may be the maximum; offer to set it back (`aws sagemaker update-endpoint-weights-and-capacities`
  for a variant, `aws sagemaker update-inference-component --runtime-config CopyCount=<n>` for a component)

Autoscaling turns on only with the user's explicit opt-in, because scaling out bills for every
instance it adds. End the summary with one question that names the minimum, the maximum and the cost
at the maximum (for example "Turn on autoscaling at 1–4 instances, up to 4 × $2.80 an hour?"). A yes to
that question, or an approval of a summary that showed them, is the opt-in; the user need not repeat
the numbers. Nothing else is: not a request made before the summary showed them, not an approval of a
summary without them, and not a value still open (ask for it first).

Turning off deletes only this workflow's policies (and, with § Scale to zero, its alarm). It
deregisters the whole target only when the target carries the `created-by=sagemaker-agent-skill`
tag and has no other policies and no scheduled actions; otherwise the target and the rest stay. Say
which, and name what stays.

⏸ Wait for an explicit approval.

## Step 4: Generate the Code

Read `code_output_guide.md` for output format rules. If a project directory exists, use it;
otherwise load the **directory-management** reference to set one up. The code is
`../code_templates/endpoint-autoscaling.py`; never write a scaling script, shell script or CLI
commands of your own instead, because the template's checks stop a write to the wrong endpoint.
Change nothing in it but these:

| Placeholder                                                                      | Value                                                                                                               |
| -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `[REGION]`                                                                       | The endpoint's region                                                                                               |
| `[ENDPOINT_NAME]`                                                                | The endpoint                                                                                                        |
| `[SCALE_KIND]`                                                                   | `variant` or `inference-component` (Step 1)                                                                         |
| `VARIANT_NAME` (a setting)                                                       | `None` for the only variant, else its name in quotes                                                                |
| `INFERENCE_COMPONENT_NAME` (a setting)                                           | Kind `inference-component`: the base component's name in quotes; else `None`                                        |
| `[ACTION]`                                                                       | `apply` to turn on or change, `remove` to turn off                                                                  |
| `[EXPECT_REGISTERED]`                                                            | Unquoted `True` when Step 1 found the target registered, else `False`                                               |
| `[EXPECT_OTHER_POLICIES]`                                                        | A list of the names of the other scaling policies Step 1 found, `[]` for none                                       |
| `[EXPECT_SCHEDULED_ACTIONS]`                                                     | A list of the names of the scheduled actions Step 1 found, `[]` for none                                            |
| `[DEREGISTER_TARGET]`                                                            | For `remove`: unquoted `True` when Step 3's turn-off rule deregisters the target, else `False`; `False` for `apply` |
| `[MIN_CAPACITY]`, `[MAX_CAPACITY]`                                               | The confirmed integers; `None` for `remove`                                                                         |
| `[METRIC]`                                                                       | `concurrent-requests` or `invocations`                                                                              |
| `[TARGET_VALUE]`                                                                 | The confirmed number, unquoted; `None` for `remove`                                                                 |
| `SCALE_TO_ZERO` (a setting)                                                      | `True` only for § Scale to zero, with `MIN_CAPACITY = 0`                                                            |
| `SCALE_OUT_COOLDOWN`, `SCALE_IN_COOLDOWN`, `SCALE_IN_ENABLED` (settings)         | The confirmed values                                                                                                |
| `[PROJECT_DIR]`, `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` | As `../../directory-management/overview.md` § _Run Log_ describes; step `autoscale-endpoint`                        |

## Step 5: Run and Report

Run the cells in order; Cell 3 is the only cell that writes. Report what Cells 4–5 print. Check
scaling later with the `describe-scaling-activities` command of Step 1. When Cell 2 stops, report its
message: nothing was changed.

## During a Deployment

For a new endpoint of a pathway this workflow covers (JumpStart, fine-tuned Nova, fine-tuned OSS
`single-model` with `new`), the pathway's configuration summary carries an autoscaling line only
when the user mentioned scaling, a traffic level or pattern, a concurrency requirement, or a load
test in this conversation, or a target exists (§ The target value, items 1–2):
`Autoscaling: off | on, [min]–[max] instances, [metric] target [value] ([source]), scale-in on | off`.
Otherwise it has none, and the Post-Deployment Summary offers autoscaling once the endpoint is
InService (Step 1). When it is on, the settings follow Step 2 and the summary adds Step 3's cost and
opt-in lines, reusing the deploy's quota and pricing reads. A new Multi-Adapter Endpoint has no
managed instance scaling (Out of Scope), so its summary has no autoscaling line; `add` and `replace`
change an existing endpoint, which Step 1 covers.

When the user approves it, append Cells 1–5 of `../code_templates/endpoint-autoscaling.py` to the
deployment notebook or script after its last cell. Fill them as Step 4 says, with
`ACTION = "apply"` and `EXPECT_REGISTERED = False`. They run once the deploy cell has the endpoint
InService, after the first request; if the deploy fails, do not run them. Report their result with
the Post-Deployment Summary.

## Common Issues

- **`AccessDeniedException` on `RegisterScalableTarget`, `PutMetricAlarm`, or on creating the
  service-linked role:** name the missing permission (Prerequisites) and run Cell 3 again once the
  user has it.
- **Cell 3 warns that the target is registered but a policy or alarm write failed:** the bounds apply
  but not every policy is on it (with § Scale to zero, the minimum stays at 1); the run log records it
  with status `autoscaling-partial`. Report the error; offer to run Cell 3 again after fixing its
  cause, or to turn autoscaling off (Step 3, `remove`).
- **Cell 4 says the write was accepted but read-back does not show it yet:** Application Auto Scaling
  is eventually consistent, and the run log records the attempt with status `autoscaling-unverified`.
  Run Step 1's reads again in a minute; do not run Cell 3 again before they show the state.
- **Scale-out does not add capacity:** read `describe-scaling-activities`. `InsufficientInstanceCapacity`
  (the endpoint keeps serving): offer a lower maximum or a new endpoint with fallback instance types
  (Step 4c of `../overview.md`), not `capacity-error.md`. `ResourceLimitExceeded`: offer the quota
  increase. A component also stops at managed instance scaling's `MaxInstanceCount`.
- **Deleting the endpoint:** turn autoscaling off first, unless it is a variant and the caller has
  `application-autoscaling:DeregisterScalableTarget`, with which `DeleteEndpoint` deregisters it
  ([delete endpoints](https://docs.aws.amazon.com/sagemaker/latest/dg/endpoint-delete-with-scaling.html)).
