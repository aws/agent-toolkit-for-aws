# SageMaker Endpoint Tracing Prerequisites

Besides the access the deployment itself needs, trace capture (`TracingConfig`) on a SageMaker endpoint needs
three things in the endpoint's account and region:

1. **Transaction Search**: CloudWatch Transaction Search turned on.
2. **Execution role**: an execution role that can publish traces, and create and write to the endpoint's trace log
   group.
3. **Delivery policy**: a CloudWatch Logs resource policy that lets X-Ray deliver traces.

A fourth is needed only to query those traces, and the monitoring results written beside them, in the CloudWatch
Dataset. It must be in place for any view or query that reads the CloudWatch Dataset. Monitoring scores without it:

- **CloudWatch Dataset**: a CloudWatch Dataset integration with an existing role. It forwards log groups to the
  CloudWatch Dataset, the store CloudWatch Omni queries (not a SageMaker dataset).

References that read other X-Ray spans, such as Bedrock AgentCore runtime spans, need only the Transaction
Search item. The agent runs only the Checks and the read-only lookups under Values. Never run Set Up or Turn
Off, even if the user asks: they change IAM permissions and CloudWatch settings that every workload in the
account and region shares, so the account's administrator reviews and applies them.

## Hand-Over

Give the user each item's result. Open with the values the results rest on: account, partition, region,
endpoint, and each execution role. For an item that is not in place, give these for the user to run themselves:

- Missing: the **Before You Run These** notes, the item's Check, its numbered Set Up step with its filled policy
  document, step 5, and its Turn Off line. Of the execution role's step 2, give only the parts that apply: the
  `put-role-policy` command, its policy document and its Turn Off line once for each role that has a Missing
  action, and the `create-log-group` command when a role has an action that is not in place or a running
  endpoint has no trace log group. For each action that is not in place, give what the table under the Check
  says.
- Could not be checked (its Check failed, for example with `AccessDenied`): the same, and say to run the Check
  first and the Set Up step only if the Check shows the item missing. Where the role lookup under Values says
  what to give instead, give that.
- Transaction Search turning on (`PENDING`, as its Check says): only its Check, to run again before relying on
  traces.

Trace capture needs only the first three items, and monitoring scores without the fourth. Give the CloudWatch
Dataset item's result apart from theirs: when it is missing or could not be checked, say that it is needed only to
query the traces and monitoring results in the CloudWatch Dataset, and never report trace capture as not set up
because of it.

Each Set Up step names its policy template in `references/model-deployment/code_templates/`. Read it, fill its
placeholders, and show the filled document in the reply under the file name the step's command reads. Step 4
names two templates: show each under the file name its command reads. Write it into the user's project only if
they ask, once they confirm the path and the values it is filled with, and never over an existing file. The
hand-over is the same in notebook mode and script mode: commands and policy documents in the reply.

## Values

Take each value from the conversation, the reference that sent you here, or the project's files, such as the
deployment code that names the endpoint and its region. If an existing endpoint's name is still unknown, list
the candidates with `aws sagemaker list-endpoints --region <region>` (`sagemaker:ListEndpoints`) and ask the
user to choose. Ask for the region only if nothing gives it. Fill in:

- `<region>`: the endpoint's region code, for example `us-east-1`.
- `<account-id>` and `<partition>`: the 12-digit account ID, for example `111122223333`, and the partition of
  the `Arn`, for example `aws`, both from
  `aws sts get-caller-identity --region <region> --query "[Account, Arn]" --output text`.
- `<endpoint-name>`: the endpoint's name, for example `my-endpoint`; for a new endpoint, the name it will be
  created with.
- `<execution-role-arn>`: a role the endpoint's models run under, for example
  `arn:aws:iam::111122223333:role/service-role/MyEndpointRole`; never a monitoring configuration's role, which
  runs monitoring and not the endpoint. For a new endpoint, that's the role it's deployed with. For an existing
  endpoint, read the roles as the next two entries say, and run the Execution role Check for each distinct
  role.
- `<endpoint-config-name>`: the `EndpointConfigName`, for example `my-endpoint-config`, that
  `aws sagemaker describe-endpoint --endpoint-name <endpoint-name> --region <region>` returns. Run
  `aws sagemaker describe-endpoint-config --endpoint-config-name <endpoint-config-name> --region <region> --query "{Role: ExecutionRoleArn, Models: [ProductionVariants[].ModelName, ProductionVariants[].InstancePools[].ModelNameOverride, ShadowProductionVariants[].ModelName, ShadowProductionVariants[].InstancePools[].ModelNameOverride][]}" --output json`.
  A `Role` that is not `null` (an inference-component endpoint) is the role. Otherwise each model in `Models`
  has its own.
- `<model-name>`: each name in `Models`, for example `my-model`. Its role is what
  `aws sagemaker describe-model --model-name <model-name> --region <region> --query ExecutionRoleArn --output text`
  returns. If a model's role cannot be read (the model was deleted, or the read is denied), ask the user which
  role the model runs under. If they do not know, the Execution role item could not be checked: give them this
  lookup to run.
- `<execution-role-name>`: the text after the last `/` in that ARN, for example `MyEndpointRole`.
- `<dataset-integration-arn>`: the `Arn` of the integration that the CloudWatch Dataset Check lists, for example
  `arn:aws:observabilityadmin:us-east-1:111122223333:dataset-integration/default`. After
  `create-dataset-integration`, the Verify run lists the new `Arn`.
- `<dataset-role-name>`: the text after the last `/` in the `RoleArn` that Check lists for the integration, for
  example `SageMakerEndpointDatasetForwarding-us-east-1`.
- `[PARTITION]`, `[REGION]` and `[ACCOUNT_ID]` in the policy templates: `<partition>`, `<region>`, and
  `<account-id>`.

The role lookups need `sagemaker:DescribeEndpoint`, `sagemaker:DescribeEndpointConfig`, and
`sagemaker:DescribeModel`.

Validate each value before it goes into a command, because the agent runs these commands in a shell and a
malformed value could change the command. The whole value has to match its format, for example with Python's
`re.fullmatch` and the `re.ASCII` flag: `<endpoint-name>`, `<endpoint-config-name>` and `<model-name>` match
`^[a-zA-Z0-9](-*[a-zA-Z0-9])*$` with at most 63 characters, `<region>` matches `^[a-z]{2,}(-[a-z]+)+-\d+$`,
`<account-id>` matches `^\d{12}$`, `<partition>` matches `^aws[a-z-]*$`, `<execution-role-arn>` matches
`^arn:aws[a-z-]*:iam::\d{12}:role/[\w+=,.@/-]+$`, and `<dataset-role-name>` matches `^[\w+=,.@-]{1,64}$`. Ask the
user about any value that does not.

## Checks

Each Check is read-only and needs the permission named with it. The commands are AWS CLI commands: they run with
or without the AWS MCP server, which is recommended but not required. They need an AWS CLI version 2 that knows
what they read. A command that is an invalid choice means the CLI is too old for it: report that command's item
as could not be checked. For an existing endpoint, first run
`aws sagemaker create-endpoint-config --generate-cli-skeleton input`, which sends no request and prints the
request's fields. If they do not include `InstancePools`, the CLI is too old: it leaves an instance pool's model
out of the role lookup without an error, so ask the user to update it, and report the Execution role item as
could not be checked until then. If the command fails, the CLI's age is unknown: say with the Execution role
result that an instance pool's model may be missing from it.

### Transaction Search

`aws xray get-trace-segment-destination --region <region>` (`xray:GetTraceSegmentDestination`)

In place when `Destination` is `CloudWatchLogs` and `Status` is `ACTIVE`. `CloudWatchLogs` with `PENDING` means
it is turning on, and traces sent before `ACTIVE` may not be stored. `XRay`, with either status, means it is
missing.

### Execution role

Run these two for each role (`iam:SimulatePrincipalPolicy`). `xray:PutTraceSegments` takes no resource, and the
simulator reports it as denied when one is named, so its command names none:

`aws iam simulate-principal-policy --policy-source-arn <execution-role-arn> --action-names xray:PutTraceSegments --context-entries "ContextKeyName=aws:RequestedRegion,ContextKeyValues=<region>,ContextKeyType=string" "ContextKeyName=aws:PrincipalArn,ContextKeyValues='<execution-role-arn>',ContextKeyType=string" "ContextKeyName=aws:PrincipalAccount,ContextKeyValues=<account-id>,ContextKeyType=string" "ContextKeyName=aws:ResourceAccount,ContextKeyValues=<account-id>,ContextKeyType=string" --region <region> --query "EvaluationResults[].{Action: EvalActionName, Decision: EvalDecision, MissingContext: [MissingContextValues[], ResourceSpecificResults[].MissingContextValues[]][], AllowedByOrganizations: OrganizationsDecisionDetail.AllowedByOrganizations, AllowedByBoundary: [PermissionsBoundaryDecisionDetail.AllowedByPermissionsBoundary, ResourceSpecificResults[].PermissionsBoundaryDecisionDetail.AllowedByPermissionsBoundary][], MatchedPolicies: [MatchedStatements[].SourcePolicyId, ResourceSpecificResults[].MatchedStatements[].SourcePolicyId][]}" --output json`

`aws iam simulate-principal-policy --policy-source-arn <execution-role-arn> --action-names logs:CreateLogGroup logs:CreateLogStream logs:PutLogEvents --resource-arns "arn:<partition>:logs:<region>:<account-id>:log-group:/aws/sagemaker/Endpoints/<endpoint-name>/traces:log-stream:*" --context-entries "ContextKeyName=aws:RequestedRegion,ContextKeyValues=<region>,ContextKeyType=string" "ContextKeyName=aws:PrincipalArn,ContextKeyValues='<execution-role-arn>',ContextKeyType=string" "ContextKeyName=aws:PrincipalAccount,ContextKeyValues=<account-id>,ContextKeyType=string" "ContextKeyName=aws:ResourceAccount,ContextKeyValues=<account-id>,ContextKeyType=string" --region <region> --query "EvaluationResults[].{Action: EvalActionName, Decision: EvalDecision, MissingContext: [MissingContextValues[], ResourceSpecificResults[].MissingContextValues[]][], AllowedByOrganizations: OrganizationsDecisionDetail.AllowedByOrganizations, AllowedByBoundary: [PermissionsBoundaryDecisionDetail.AllowedByPermissionsBoundary, ResourceSpecificResults[].PermissionsBoundaryDecisionDetail.AllowedByPermissionsBoundary][], MatchedPolicies: [MatchedStatements[].SourcePolicyId, ResourceSpecificResults[].MatchedStatements[].SourcePolicyId][]}" --output json`

Together they return one result for each action. Read each result with the first row of this table that applies:

| The result has                       | The action is                                                                              | What the user gets for it                                                                                                                                                                                                                                                                                                                                                                    |
| ------------------------------------ | ------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `AllowedByOrganizations` `false`     | Blocked by a service control policy of the organization, as far as the simulation can tell | The finding, for the account's administrator to confirm: the simulation evaluates a service control policy with the context values the command passes and the principal and organization keys it fills in, and does not list the ones it lacked. Set Up step 2 cannot lift it                                                                                                                |
| `AllowedByBoundary` contains `false` | Blocked by the role's permissions boundary                                                 | The finding, for the administrator. Set Up step 2 cannot lift it                                                                                                                                                                                                                                                                                                                             |
| `Decision` `explicitDeny`            | Blocked by a Deny statement                                                                | The finding, with the policies `MatchedPolicies` names; if it names none, the Deny is in a policy the simulation does not name, such as a service control policy. Set Up step 2 cannot lift it                                                                                                                                                                                               |
| `Decision` `implicitDeny`            | Missing                                                                                    | Set Up step 2. If `MissingContext` lists an `aws:`, `xray:` or `logs:` key, also those keys, each once: the role's policies use them in conditions and the command passes no value for them, so a grant that depends on one reads as missing here. The administrator can tell from those policies whether one does; if one does, Set Up step 2 would grant the action without that condition |
| `Decision` `allowed`                 | In place                                                                                   | Nothing                                                                                                                                                                                                                                                                                                                                                                                      |

`AllowedByOrganizations` is `null` when the simulation reports no organization decision, as for an account
outside an organization, and `AllowedByBoundary` is empty for a role without a permissions boundary: neither is
`false`. If an action is still Missing after Set Up step 2, have the user confirm that the policy was put on
that role as filled. If it was, give that result and both commands' output to the account's administrator.

For an endpoint that is already running with trace capture on, also read whether its trace log group exists
(`logs:DescribeLogGroups`):

`aws logs describe-log-groups --log-group-name-prefix /aws/sagemaker/Endpoints/<endpoint-name>/traces --region <region> --query "logGroups[].logGroupName" --output text`

An endpoint creates the group when an instance starts, if its role allows that then, and does not try again. If
the output does not list `/aws/sagemaker/Endpoints/<endpoint-name>/traces`, the endpoint has no trace log group,
and its traces are not stored until it has one: the user gets the `create-log-group` command of Set Up step 2.

In place when every action is in place for every role and such an endpoint has its trace log group. Otherwise
the item is missing if any action is missing or blocked or the group does not exist, and could not be checked if
not. The simulation does not cover resource control policies or VPC endpoint policies
([IAM policy testing with the IAM policy simulator](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_testing-policies.html)).

### Delivery policy

`aws logs describe-resource-policies --region <region>` (`logs:DescribeResourcePolicies`)

In place when an account-level policy has statements that allow `xray.amazonaws.com` both
`logs:CreateLogStream` and `logs:PutLogEvents` on the log streams of the endpoint's trace log group, that is on
a resource that matches
`arn:<partition>:logs:<region>:<account-id>:log-group:/aws/sagemaker/Endpoints/<endpoint-name>/traces:log-stream:*`,
their `aws:SourceAccount` and `aws:SourceArn` conditions, if they have them, admit this account's X-Ray in
`<region>`, and no statement denies them. The command returns account-level policies only: a policy attached to
the log group itself is not read.

### CloudWatch Dataset

`aws observabilityadmin list-dataset-integrations --region <region>`
(`observabilityadmin:ListDatasetIntegrations`), then, when it lists an integration with a `RoleArn`,
`aws iam get-role --role-name <dataset-role-name> --region <region>` (`iam:GetRole`)

Read the result with the first row of this table that applies:

| The result has                                                        | The item is | What the user gets for it                                                                                                                                                |
| --------------------------------------------------------------------- | ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| An empty `DatasetIntegrationSummaries`                                | Missing     | Set Up step 4, with its `create-dataset-integration` command                                                                                                             |
| An integration without a `RoleArn`, or `NoSuchEntity` from `get-role` | Missing     | Set Up step 4, with its `update-dataset-integration` command. Report it as an integration without a role: it has no role CloudWatch Logs can assume, so nothing forwards |
| A `Role` from `get-role`                                              | In place    | Nothing to run. Report it as integration and role found: that is all the Check reads, not the role's trust policy or the log groups it allows                            |

If a command fails in any other way, for example with `AccessDenied`, the item could not be checked. If the CLI
reports `list-dataset-integrations` as an invalid choice, also ask the user to update it.

## Set Up

**Before You Run These.**

- Whoever runs these needs: for step 1, the permissions in the Prerequisites section of
  [Enable Transaction Search](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Enable-TransactionSearch.html);
  for steps 2 and 3 and for Turn Off, `xray:UpdateTraceSegmentDestination`, `logs:PutResourcePolicy`,
  `logs:DescribeResourcePolicies`, `logs:DeleteResourcePolicy` and `logs:CreateLogGroup` in the region, and
  `iam:PutRolePolicy` and `iam:DeleteRolePolicy` on the role; for step 4, `iam:CreateRole` (or
  `iam:UpdateAssumeRolePolicy` on a re-run), `iam:PutRolePolicy` and `iam:PassRole` on the role it creates, and
  `observabilityadmin:CreateDatasetIntegration` or `observabilityadmin:UpdateDatasetIntegration`, and for its
  Turn Off line `observabilityadmin:DeleteDatasetIntegration`, `iam:DeleteRolePolicy` and `iam:DeleteRole`; for
  step 5, the permission named with each Check.
  If CloudFormation, the AWS CDK or Terraform manages the role or the policies, make the change there: one made
  by hand drifts from the template.
- `put-resource-policy` and `put-role-policy` create their policy or replace one of the same name. An account
  holds at most 10 CloudWatch Logs resource policies per region
  ([CloudWatch Logs quotas](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/cloudwatch_limits_cwl.html)).
  If `put-resource-policy` fails with `LimitExceededException`, add the statement to an existing policy: copy
  that policy's `policyDocument` from `aws logs describe-resource-policies --region <region>`, add the statement
  with its own `Sid`, and put it back under the existing name.
- Traces can carry request and response payloads, such as prompts and user identifiers. The endpoint's traces
  are stored in its `/aws/sagemaker/Endpoints/<endpoint-name>/traces` log group; spans that name no log group
  are stored in `aws/spans`. CloudWatch Logs encrypts both at rest. To use a customer managed key on the
  endpoint's trace log group, see
  [Encrypt log data in CloudWatch Logs using AWS KMS](https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/encrypt-log-data-kms.html):
  a key covers what is ingested after it is associated. For `aws/spans`, see
  [Encrypting spans with a customer managed key](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Enable-TransactionSearch.html#Enable-TransactionSearch-kms).
  Anyone who can read these log groups can read the payloads, and the endpoint's trace log group keeps them
  until a retention period is set: set one, and limit read access to them, for example `logs:GetLogEvents`,
  `logs:FilterLogEvents` and `logs:StartQuery`.

**1. Turn on Transaction Search.** It applies to the whole account in that region, not one endpoint: every span
X-Ray ingests there is then stored in CloudWatch Logs and billed at
[CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/). Turn it on in the CloudWatch console as
[Enable Transaction Search](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Enable-TransactionSearch.html)
describes, or save the filled
[tracing-transaction-search-policy.json](model-deployment/code_templates/tracing-transaction-search-policy.json)
as `tracing-transaction-search-policy.json`. Then run
`aws logs put-resource-policy --policy-name TransactionSearchXRayAccess --policy-document file://tracing-transaction-search-policy.json --region <region>`
and `aws xray update-trace-segment-destination --destination CloudWatchLogs --region <region>`.

**2. Let the execution role publish traces, and create and write to the endpoint's trace log group.** Save the
filled [tracing-role-policy.json](model-deployment/code_templates/tracing-role-policy.json) as
`tracing-role-policy.json`. `xray:PutTraceSegments` takes no resource ARN, so its `Resource` is `*`; the
CloudWatch Logs actions are limited to the endpoints' trace log groups. Then run
`aws iam put-role-policy --role-name <execution-role-name> --policy-name SageMakerTracingPermissions --policy-document file://tracing-role-policy.json --region <region>`.
An endpoint creates its trace log group only when an instance starts, and does not try again after a denial. So
that an endpoint that starts, or has started, before its role has the permission still has its group, also run
`aws logs create-log-group --log-group-name /aws/sagemaker/Endpoints/<endpoint-name>/traces --region <region>`.
`ResourceAlreadyExistsException` means the group is there.

**3. Let X-Ray deliver traces to the endpoints' trace log groups.** Save the filled
[tracing-xray-delivery-policy.json](model-deployment/code_templates/tracing-xray-delivery-policy.json) as
`tracing-xray-delivery-policy.json`. It covers the trace log group of every endpoint in the account and region,
so it is set once. Then run
`aws logs put-resource-policy --policy-name SageMakerTracingXRayDelivery --policy-document file://tracing-xray-delivery-policy.json --region <region>`.

**4. Forward the endpoint log groups to the CloudWatch Dataset.** These steps follow
[Forwarding to the Dataset](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-telemetry.html).

- **What it does:** an account has one CloudWatch Dataset integration per region, and its role's
  `logs:IntegrateWithDataset` permission decides which log groups it forwards. The role below allows only the
  `/aws/sagemaker/Endpoints/*` log groups, where endpoint traces and monitoring results land, so other log groups do
  not reach CloudWatch Omni until the role allows them. Traffic from before forwarding starts may not reach
  CloudWatch Omni, so a new endpoint should have this before it takes traffic.
- **Data and cost:** those groups hold captured prompts and responses, which anyone who can query the CloudWatch
  Dataset can read. CloudWatch Omni queries the telemetry CloudWatch already stores, at CloudWatch's ingestion and
  storage rates, and bills queries above an included allowance; pricing can change, so see
  [CloudWatch Omni pricing](https://aws.amazon.com/cloudwatch/omni/pricing/). A CloudWatch Dataset that uses a
  customer managed KMS key also needs the `AllowCallerDatasetForwarding` statement, with this role as its principal,
  in that key's policy, as
  [Data encryption in CloudWatch Omni](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-data-encryption-in-cloudwatch-omni.html)
  shows.

Save the filled
[tracing-dataset-trust-policy.json](model-deployment/code_templates/tracing-dataset-trust-policy.json) as
`tracing-dataset-trust-policy.json`, the role's trust policy, and the filled
[tracing-dataset-forwarding-policy.json](model-deployment/code_templates/tracing-dataset-forwarding-policy.json)
as `tracing-dataset-forwarding-policy.json`, the role policy. AWS lists no resource type for
`cloudwatch:PutRecords`, so its `Resource` is `*`, as in the procedure this step follows. Then run
`aws iam create-role --role-name SageMakerEndpointDatasetForwarding-<region> --assume-role-policy-document file://tracing-dataset-trust-policy.json --region <region>`
and
`aws iam put-role-policy --role-name SageMakerEndpointDatasetForwarding-<region> --policy-name SageMakerEndpointDatasetForwarding --policy-document file://tracing-dataset-forwarding-policy.json --region <region>`
(the role is named for the region, since IAM role names are account-wide; if `create-role` reports
`EntityAlreadyExists` from an earlier run, run
`aws iam update-assume-role-policy --role-name SageMakerEndpointDatasetForwarding-<region> --policy-document file://tracing-dataset-trust-policy.json --region <region>`
in place of `create-role`, then `put-role-policy` as above). With no integration, run
`aws observabilityadmin create-dataset-integration --role-arn arn:<partition>:iam::<account-id>:role/SageMakerEndpointDatasetForwarding-<region> --region <region>`;
with one whose role does not exist, run
`aws observabilityadmin update-dataset-integration --arn <dataset-integration-arn> --role-arn arn:<partition>:iam::<account-id>:role/SageMakerEndpointDatasetForwarding-<region> --region <region>`.
A change to the role's permissions takes a few minutes to apply.

**5. Verify:** run the Check for each item again. Trace capture needs the first three in place; the CloudWatch
Dataset item is needed only to query the traces and monitoring results in the CloudWatch Dataset.

## Turn Off

Each command undoes one Set Up step, and running that step again restores it. Turning Transaction Search off
affects every workload in the account and region; deleting the delivery policy stops trace delivery for every
endpoint there; deleting the role policy affects every endpoint that runs under that role; deleting the Dataset
integration stops forwarding for every log group in the account and region. A trace log group stays: it holds the
endpoint's traces.

- `aws xray update-trace-segment-destination --destination XRay --region <region>`, then
  `aws logs delete-resource-policy --policy-name TransactionSearchXRayAccess --region <region>`; if it was turned
  on in the CloudWatch console, turn it off there instead
- `aws iam delete-role-policy --role-name <execution-role-name> --policy-name SageMakerTracingPermissions --region <region>`
- `aws logs delete-resource-policy --policy-name SageMakerTracingXRayDelivery --region <region>`
- `aws observabilityadmin delete-dataset-integration --arn <dataset-integration-arn> --region <region>`, then
  `aws iam delete-role-policy --role-name SageMakerEndpointDatasetForwarding-<region> --policy-name SageMakerEndpointDatasetForwarding --region <region>`
  and `aws iam delete-role --role-name SageMakerEndpointDatasetForwarding-<region> --region <region>`. The first
  command deletes the region's integration even when step 4 only updated one that named a missing role; delete the
  role only after it, since an integration whose role is gone forwards nothing. Records already forwarded stay in
  the CloudWatch Dataset until their retention ends

If a statement was added to an existing policy instead, remove that statement the same way rather than deleting
the policy.
