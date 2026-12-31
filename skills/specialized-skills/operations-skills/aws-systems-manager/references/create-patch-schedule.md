# Create Patch Schedule

## Overview

Using the Quick Setup `CreateConfigurationManager` API, a patch policy is created with customer-specified fields. The patch policy defines the patching schedule, baselines, and targets for managed nodes in the current account and Region (organization-wide policies are out of scope for this skill). The configuration definition uses the type `AWSQuickSetupType-PatchPolicy`, and the response returns a `ManagerArn`.

## Usage

Use this skill when:

- The customer wishes to create a patch policy (patch schedule)
- The customer wishes to set up recurring patching using Quick Setup
- The customer wants to configure patching for a single account (organization-wide patch policies are out of scope; see Common Patterns)

## Instructions

### Prerequisites

Before executing this skill, the customer must provide at minimum:

- **Region** — The region to create the patch policy in

All other parameters will be gathered through a guided conversation.

### Step 1: Guided Conversation

Ask the customer the following questions **one at a time**. If the customer already provided information upfront (e.g., in their initial message), skip those questions. Only ask what's missing.

#### Question 1: Patch Policy Name
> "What would you like to name this patch policy? (e.g., `weekly-security-patching`)"

#### Question 2: Targets
> "Which instances should this patch policy cover?
>
> - All managed instances in the current account/region
> - Instances with a specific tag
> - A specific resource group"

Set `TargetType` from the answer: `*` for all managed instances, `Tags` with `TargetTagKey` and `TargetTagValue` for a tag, or `ResourceGroups` with `ResourceGroupName` for a resource group. Omit the tag and resource group parameters that don't apply.

#### Question 3: Patch Operation (required)
> "What operation should the schedule perform?
>
> - **Scan only** — checks what patches are missing without installing
> - **Scan and Install** — scans for missing patches and installs them"

The only valid values are `Scan` and `ScanAndInstall`. This question must always be asked if not already provided by the customer. Do not silently assume a default.

#### Question 4: Scan Schedule
> "How often should patches be scanned? For example:
>
> - 'Every day at 1 AM'
> - 'Every Sunday at 2 AM'
> - 'First Saturday of every month at 3 AM'"

Convert the customer's natural language to a cron expression:

- "Every day at 1 AM" → `cron(0 1 * * ? *)`
- "Every Sunday at 2 AM" → `cron(0 2 ? * SUN *)`
- "First Saturday of every month at 3 AM" → `cron(0 3 ? * SAT#1 *)`

The `#` operator selects the nth weekday of the month (e.g. `SAT#1` is the first Saturday). Note: Cron expressions use **UTC**. If the customer specifies a timezone, convert accordingly.

#### Question 5: Install Schedule (if Scan and Install)
> "When should patches be installed? For example:
>
> - 'Every Saturday at 2 AM'
> - 'First Saturday of every month at 2 AM'"

Only ask if the operation is "Scan and Install".

#### Question 6: Reboot Option
> "If patches require a reboot, should the instance reboot automatically?
>
> - **RebootIfNeeded** — automatic reboot after install
> - **NoReboot** — no reboot; you'll need to schedule one separately"

The only valid values are `RebootIfNeeded` and `NoReboot`. `RebootIfNeeded` reboots nodes after installing patches when needed; AWS notes this can cause availability issues. `NoReboot` installs without rebooting, so installed patches stay `InstalledPendingReboot` and the nodes are Non-Compliant until they reboot and are scanned again. Present both options neutrally and send the customer's answer. If a value is unavoidable and the customer has no preference, use `NoReboot`, the conservative choice, and say so. Neither value is an API-enforced default.

#### Question 7: Patch Baselines
> "Which patch baselines should be used?
>
> - **Default AWS baselines** — use the AWS-provided default baselines for each OS
> - **Custom baselines** — specify custom baselines per OS"

By default, Patch Manager uses the AWS predefined patch baselines for each OS. `PatchBaselineUseDefault` accepts `default` or `custom`, and `SelectedPatchBaselines` maps each OS to its baseline. Both choices need an entry for every OS (see Step 4); an empty map leaves the nodes with no baseline. If custom, ask for the baseline ID or ARN for each OS the customer wants to customize, and use the AWS default baseline for the other operating systems. Build the map now, before the Step 3 summary, with the read-only lookup in Step 4, and ask here about any OS whose account default differs, so the summary shows the baseline for each targeted OS and nothing is asked after the customer approves.

#### Question 8: Rate Control (always asked)
> "How many nodes should be patched at the same time, and how many failures should stop the policy? Each can be a number or a percentage of nodes."

- Rate control concurrency: number or percentage of nodes patched at the same time. Ask the customer. You may suggest a value, labelled as a suggestion. If omitted, the Quick Setup template uses 10%.
- Rate control error threshold: number or percentage of nodes that can fail before the policy stops. Ask the customer. If omitted, the Quick Setup template uses 2%.

#### Question 9: Attach required policies to existing instance profiles (`IsPolicyAttachAllowed`)
> "Should Quick Setup attach the required Systems Manager policies to the instance profiles already on your nodes?"

If `true`, Quick Setup attaches `AmazonSSMManagedInstanceCore` and `AWSQuickSetupPatchPolicyBaselineAccess`, and a `QSConfigId-<id>` tag, to the instance-profile or service roles already on your nodes, including nodes created later. If `false` (the API default), nodes that already have a profile can patch only after you add the S3 access policy and the tag yourself. Present both outcomes neutrally and send the customer's answer. If a value is unavoidable and the customer has no preference, send `false`, the conservative choice, and include the Step 3 warning about nodes that already have a profile.

#### Question 10: Anything else?
> "Would you like to customize any of the following?
>
> - **S3 output logging** — save patch results to an S3 bucket
> - **First scan timing**: the first scan runs at the next scheduled scan time; if you want a scan sooner, I can run the policy's scan once after Quick Setup finishes deploying"

`OutputLogEnableS3` is an optional customer choice. If the customer does not want S3 logging, send `false` explicitly. Omitting the field enables logging (template default `true`). If the customer names an output bucket, confirm it is in this account (SKILL.md Shared safety envelope, S3 bucket ownership) before the summary.

**Additional parameters:** If the customer requests a parameter not listed above, include it in the `CreateConfigurationManager` call. The full set of supported parameters is documented at: https://docs.aws.amazon.com/systems-manager/latest/userguide/quick-setup-api.html

### Step 2: Apply Required Technical Defaults

These parameters are optional in the API (`ConfigurationDefinitionInput`). The skill sets them explicitly so the result does not depend on template defaults. They are always set to these values unless the customer explicitly requests otherwise:

| Parameter | Value | Reason |
|-----------|-------|--------|
| HasDeletedBaseline | `false` | Indicates no baselines have been removed |

`IsPolicyAttachAllowed` (Question 9) and `OutputLogEnableS3` (Question 10) are customer choices, not technical defaults. `IsPolicyAttachAllowed` has schema default `false`, and it does not by itself target instances. Send `OutputLogEnableS3` as `false` explicitly when the customer does not want S3 logging.

Note: always send `ConfigurationOptionsScanNextInterval` as `true`, so the first scan waits for the next scheduled scan time. The scan reads the policy's baseline file from the Quick Setup baseline bucket, which is ready once the deployment has finished, so the first scan must start after that. If the customer wants a scan right away, still send `true`, and follow "Running the first scan on demand" in Step 6 after the deployment finishes.

Note: `ConfigurationOptionsInstallNextInterval` is **not** a no-impact technical default — it controls whether the **first install waits for the next scheduled install window** (`true`) or runs immediately (`false`), which is operationally significant. It applies **only** when the operation is `ScanAndInstall`; a `Scan`-only policy has no install phase, so omit it entirely for `Scan` (mirroring Question 5, which is only asked for Scan and Install). For `ScanAndInstall`, decide it with the customer rather than hardcoding — if they express no preference, default to `true` (wait for the next window) and tell them that is the behavior.

All other parameters (scan schedule, install schedule, reboot option, baselines, rate control, etc.) must come from the guided conversation in Step 1. Do not assume default values for operationally-significant parameters. For rate control, always ask for both values and send them explicitly.

### Step 3: Confirm with Customer

Before presenting the confirmation, verify that the prerequisite IAM roles exist. Check the getting-started role pair first:

```bash
aws iam get-role --role-name AWS-QuickSetup-PatchPolicy-LocalAdministrationRole
```

```bash
aws iam get-role --role-name AWS-QuickSetup-PatchPolicy-LocalExecutionRole
```

If either is missing, check the alternative pair used in the Quick Setup API guide example:

```bash
aws iam get-role --role-name AWS-QuickSetup-StackSet-Local-AdministrationRole
```

```bash
aws iam get-role --role-name AWS-QuickSetup-StackSet-Local-ExecutionRole
```

Reuse whichever complete pair exists, use its names in Step 4, and report which pair was found. If only one role of a pair exists, report it and stop.

Before reusing a pair, check the `GetRole` output (and the roles' attached and inline policies). The expected configuration is: the administration role trusts `cloudformation.amazonaws.com` with `aws:SourceAccount` and an `aws:SourceArn` of `arn:<partition>:cloudformation:*:<account-id>:stackset/AWS-QuickSetup-*`, and its only permission is `sts:AssumeRole` on the execution role; the execution role trusts the administration role and holds `AWSQuickSetupPatchPolicyDeploymentRolePolicy`; neither role has a permissions boundary. If the execution role has a `PermissionsBoundary`, or a role differs from that configuration, report it and stop. Do not change the role (Shared safety envelope, pre-existing resources). A boundary on the execution role makes deployments fail with `no permissions boundary allows the cloudformation:CreateStack action`; explain that to the customer and let them decide.

**If neither pair exists** (`NoSuchEntity`), ask the customer:
> "The standard Quick Setup IAM roles (`AWS-QuickSetup-PatchPolicy-LocalAdministrationRole` and `AWS-QuickSetup-PatchPolicy-LocalExecutionRole`) were not found in this account. These roles are required for Quick Setup patch policies. Would you like me to:
>
> 1. **Create the roles for you** — I'll set up both roles with least-privilege permissions. The execution role uses the AWS managed deployment policy `AWSQuickSetupPatchPolicyDeploymentRolePolicy`. Quick Setup applies a permissions boundary to the roles it creates.
> 2. **Use custom roles** — provide your own administration role ARN and execution role name
> 3. **Set them up manually** — I'll point you to the console to create them"

- If the customer chooses **option 1** (create roles), proceed to create both roles using the policy documents below. **Do not create roles without explicit customer consent.**

  Treat role creation as its own IAM change that needs its own confirmation. A general instruction to finish the task (for example, "just create whatever is needed") does not confirm a specific IAM change. Before calling `CreateRole`, show the customer exactly what will be created: the two role names, each trust principal and its `aws:SourceAccount` / `aws:SourceArn` conditions, the administration role's `sts:AssumeRole` grant on the execution role, the managed policy `AWSQuickSetupPatchPolicyDeploymentRolePolicy` on the execution role, and the `CreatedBy=PatchManagerAgent` tag on both roles. Wait for an explicit yes to that list. This follows AWS guidance to require user confirmation of agent actions to reduce excessive agency (Well-Architected Generative AI Lens, GENSEC05-BP01) and to grant only the permissions a task needs (IAM security best practices).
- If the customer chooses **option 2** (custom roles), use those in the `CreateConfigurationManager` call instead of the defaults.
- If the customer chooses **option 3** (manual setup), guide them:
  > "To create the required roles manually:
  > 1. Go to the Systems Manager Quick Setup console: `https://<region>.console.aws.amazon.com/systems-manager/quick-setup`
  > 2. Start creating any configuration — the console will prompt you to create prerequisite roles
  > 3. Once the roles exist, let me know and I can proceed with creating the patch policy."

**Creating the roles (option 1):**

If the customer consents to role creation, return a structured outcome to the dispatcher so it loads the Quick Setup IAM role workflow next:

```
next_route: quicksetup-iam-roles
reason: Quick Setup patch policy requires its administration and execution roles, which were not found
consent: granted
account_id: <account-id>
region: <region>
```

The dispatcher loads `quicksetup-iam-roles` next; that workflow holds the exact `CreateRole` and policy calls for both roles, and when they are created it returns `next_route: create-patch-schedule` so the dispatcher reloads this workflow at the resume point below. When creating these roles, observe the trust model and boundary rules:

- The administration role trusts `cloudformation.amazonaws.com`; the execution role trusts the administration role for `sts:AssumeRole`.
- The administration role is granted only `sts:AssumeRole` on the execution role. The execution role gets the `AWSQuickSetupPatchPolicyDeploymentRolePolicy` managed policy (AWS manual-onboarding procedure).
- Do not set a permissions boundary on either StackSet role. Quick Setup applies `AWSQuickSetupPatchPolicyPermissionsBoundary` itself to the roles it creates when the configuration deploys. A boundary on the execution role blocks `cloudformation:CreateStack`, and the deployment fails.
- Never attach `AWSQuickSetupPatchPolicyPermissionsBoundary` to any role or user yourself. AWS says it "should only be attached to Quick Setup managed roles".
- For the execution role, prefer letting Quick Setup create the roles, or attaching the AWS managed policy by ARN, over hand-copying an inline policy, which can drift.

**Resume here after `quicksetup-iam-roles` returns** (`next_route: create-patch-schedule`). Silently verify both roles exist by calling `GetRole` on each:

```bash
aws iam get-role --role-name AWS-QuickSetup-PatchPolicy-LocalAdministrationRole
```

```bash
aws iam get-role --role-name AWS-QuickSetup-PatchPolicy-LocalExecutionRole
```

- If both return successfully, the roles are confirmed. Do not surface this verification to the customer.
- If either returns `NoSuchEntity`, report the failure to the customer and do not proceed.

If a role exists but its trust policy or attached policies differ from the expected configuration, report it and do not change it. If deployments fail with `no permissions boundary allows the cloudformation:CreateStack action`, explain the cause to the customer and let them decide. Do not remove the boundary yourself.

Once verified, confirm to the customer:
> "I've created the required Quick Setup IAM roles:
>
> - `AWS-QuickSetup-PatchPolicy-LocalAdministrationRole` (administration role, limited to assuming the execution role)
> - `AWS-QuickSetup-PatchPolicy-LocalExecutionRole` (execution role)
>
> The execution role uses the AWS managed deployment policy `AWSQuickSetupPatchPolicyDeploymentRolePolicy`. Quick Setup applies a permissions boundary to the roles it creates. The administration role can only assume the execution role, to enforce least privilege. Proceeding with patch policy creation."

Do not proceed with creation until valid roles are confirmed (either pre-existing, custom-provided, or newly created with consent).

**Check for overlapping patch operations.** Before the summary, list the patch policies and patch associations that already exist in the Region:

```bash
aws ssm-quicksetup list-configuration-managers --region '<region>' \
  --query "ConfigurationManagersList[?ConfigurationDefinitionSummaries[?Type=='AWSQuickSetupType-PatchPolicy']]"
```

```bash
aws ssm list-associations --region '<region>' \
  --association-filter-list key=Name,value=AWS-RunPatchBaseline
```

Repeat the second call with `value=AWS-RunPatchBaselineAssociation`. `list-configuration-managers` returns only the patch policies whose home Region is `<region>`. A Quick Setup patch policy runs through `AWS-RunPatchBaseline` associations named `AWS-QuickSetup-PatchPolicy-ScanForPatches-<id>` and `AWS-QuickSetup-PatchPolicy-InstallPatches-<id>` in each Region it targets, so the association list also catches a policy homed in another Region; count each policy once, and for a policy found only through its associations, judge the overlap from the associations' `Targets`. For each patch policy, read its targets with `aws ssm-quicksetup get-configuration-manager --manager-arn '<manager-arn>' --region '<region>'` (`TargetType`, `TargetTagKey` / `TargetTagValue`, `ResourceGroupName`, `TargetInstances`). A result overlaps when it targets all nodes (an association with `InstanceIds=*`, or a patch policy whose `TargetType` is `*`), the same tag or resource group, or any node the new policy targets. List every overlap (name, operation, schedule, targets) in the summary. If the customer has not approved yet, include the overlaps in the summary they approve. If the customer already gave an itemised approval of this policy, an overlap does not block creation: create the policy, then report each overlap prominently in the result (name, targets, operation) with a recommendation for removing the double-patching risk, such as narrowing or deleting one of them (this skill changes the existing one only if the customer asks). Stop only if the customer asked to avoid overlaps or the overlap is a policy the customer is asking to replace. Overlapping policies run scans, installs and reboots on the same nodes more often than expected, and two patch operations on one node at the same time conflict (`AWS-RunPatchBaseline` exits with code `4` when another patch operation is in progress).

**Find the instance-profile roles on the targeted nodes**, for both values of `IsPolicyAttachAllowed`, before the summary. List the instance profiles on the targeted nodes with `aws ec2 describe-iam-instance-profile-associations --region '<region>' --filters Name=state,Values=associated 'Name=instance-id,Values=<instance-ids>'`, then the role in each with `aws iam get-instance-profile --instance-profile-name '<profile-name>'` (the profile name is the last segment of `IamInstanceProfile.Arn`). Show each role name, or say that none were found, in the summary.

On every create, including with `IsPolicyAttachAllowed=false` and when the role already exists, Quick Setup attaches `AWSQuickSetupPatchPolicyBaselineAccess` to its own `AmazonSSMRoleForInstancesQuickSetup` role and tags it `QSConfigId-<id>=<id>`, so list these in the summary as changes Quick Setup makes, not changes you make. The tag fails once the role has 50 tags, because Quick Setup doesn't remove a `QSConfigId-*` tag when its patch policy is deleted, and the baseline bucket policy then denies the nodes that use that role.

- **If `true`:** Quick Setup changes the instance-profile roles found above. The attachments may stay on the roles after the patch policy is deleted; detaching them later is a separate IAM change.
- **If `false` and any targeted node already has an instance profile:** warn in the summary that patch policy scans and installs on those nodes will be denied access to the policy's baseline bucket (`aws-quicksetup-patchpolicy-<account-id>-<id>`). The bucket policy allows only roles that are tagged `QSConfigId-<id>=<id>` and have `AWSQuickSetupPatchPolicyBaselineAccess`. With `false`, Quick Setup adds that policy and tag only to its own role, `AmazonSSMRoleForInstancesQuickSetup`, and it attaches that role's profile only to nodes that have no profile (`AWS-AttachIAMToInstance` runs with `ForceReplace=false`), so it leaves the existing profiles in place. Offer two remedies: set `IsPolicyAttachAllowed` to `true`, or, after creation, attach `AWSQuickSetupPatchPolicyBaselineAccess` to each listed role and tag it `QSConfigId-<id>=<id>`, using the `<id>` that the created policy returns. The second remedy is a separate IAM change: show each role, the policy and the tag, and wait for an explicit yes. Present the two remedies neutrally and let the customer choose.

**If both roles exist**, present the full configuration in a clear summary:

> "Here's the patch policy I'll create:
>
> - **Name:** [policy name]
> - **Operation:** Scan / Scan and Install
> - **Scan schedule:** [human-readable] (`cron(...)`)
> - **Install schedule:** [human-readable] (`cron(...)`) (if applicable)
> - **Reboot:** [option]; with `RebootIfNeeded`, targeted nodes may reboot during the install window
> - **Baselines:** Default / Custom, with the baseline for each OS of the targeted nodes [OS: baseline name]
> - **Targets:** [description] (resolves to N managed nodes now, from `DescribeInstanceInformation` for all managed nodes, `DescribeInstanceInformation` with a `tag:<key>` filter for a tag, or the resource group's members; a skill practice, not an AWS requirement)
> - **Rate control:** concurrency [value], error threshold [value]
> - **Attach policies to existing instance profiles (`IsPolicyAttachAllowed`):** true / false. If true: the roles that will get `AmazonSSMManagedInstanceCore`, `AWSQuickSetupPatchPolicyBaselineAccess` and the `QSConfigId-<id>` tag [role names], plus the roles of nodes that become targets later; the attachments may stay after the policy is deleted. If false and targeted nodes already have instance profiles: the N nodes with profiles [role names] will be denied access to the Quick Setup baseline bucket on every scan and install until you set this to true, or attach `AWSQuickSetupPatchPolicyBaselineAccess` to those roles and tag them `QSConfigId-<id>=<id>` after creation
> - **Changes Quick Setup makes to its own role:** attaches `AWSQuickSetupPatchPolicyBaselineAccess` to `AmazonSSMRoleForInstancesQuickSetup` and tags it `QSConfigId-<id>=<id>`, with either `IsPolicyAttachAllowed` value
> - **Overlapping patch operations:** none found / [name, operation, schedule, targets of each]
> - **S3 output logging:** off (`OutputLogEnableS3=false`) / on, bucket [name]
> - **Scan timing:** the first scan runs at the next scheduled scan time, [date and time] (`ScanNextInterval=true`). If you want a scan sooner, I can run the policy's scan once after Quick Setup finishes deploying; that is a separate change that I'll confirm with you
> - **Install timing:** the first install waits for the next scheduled install time (`InstallNextInterval=true`) (if applicable)
>
> Shall I go ahead and create this?"

Adjust the install timing line if the customer chose another value.

Wait for explicit confirmation before proceeding. If the customer wants changes, adjust and re-confirm.

### Step 4: Create the Patch Policy

Call `CreateConfigurationManager` with the confirmed parameters. Check every value against the SKILL.md Input allow-lists first (policy name, cron expressions, rate control values, tag key and value, S3 bucket name and prefix, account ID and Region), and build the configuration definitions with `jq`, so no value is spliced into the JSON by hand. Write the baseline map (built as described below in this step) to `<workdir>/selected-baselines.json` first; `tojson` turns it into the string that `SelectedPatchBaselines` takes. Pass an empty string for a parameter that doesn't apply; the last filter drops it:

```bash
jq -n \
  --arg policyName '<confirmed-policy-name>' \
  --arg adminRoleArn 'arn:<partition>:iam::<account-id>:role/<administration-role-name>' \
  --arg execRoleName '<execution-role-name>' \
  --arg operation '<Scan or ScanAndInstall>' \
  --arg scanCron '<confirmed-scan-cron>' \
  --arg installCron '<confirmed-install-cron, or empty>' \
  --arg installNextInterval '<true or false, or empty>' \
  --arg rebootOption '<RebootIfNeeded or NoReboot, from Question 6>' \
  --arg baselineUseDefault '<default or custom>' \
  --arg region '<region>' \
  --slurpfile baselines '<workdir>/selected-baselines.json' \
  --arg concurrency '<number or percentage>' \
  --arg errorThreshold '<number or percentage>' \
  --arg outputLogEnableS3 '<true or false>' \
  --arg outputBucket '<bucket if S3 logging enabled, or empty>' \
  --arg outputPrefix '<prefix if S3 logging enabled, or empty>' \
  --arg outputBucketRegion '<region if S3 logging enabled, or empty>' \
  --arg policyAttach '<true or false, from Question 9>' \
  --arg accountId '<account-id>' \
  --arg targetType '<*, Tags or ResourceGroups, from Question 2>' \
  --arg tagKey '<tag key if TargetType is Tags, or empty>' \
  --arg tagValue '<tag value if TargetType is Tags, or empty>' \
  --arg resourceGroup '<resource group if TargetType is ResourceGroups, or empty>' \
  '[{
    Type: "AWSQuickSetupType-PatchPolicy",
    LocalDeploymentAdministrationRoleArn: $adminRoleArn,
    LocalDeploymentExecutionRoleName: $execRoleName,
    Parameters: ({
      PatchPolicyName: $policyName,
      ConfigurationOptionsPatchOperation: $operation,
      ConfigurationOptionsScanValue: $scanCron,
      ConfigurationOptionsScanNextInterval: "true",
      ConfigurationOptionsInstallValue: $installCron,
      ConfigurationOptionsInstallNextInterval: $installNextInterval,
      RebootOption: $rebootOption,
      PatchBaselineUseDefault: $baselineUseDefault,
      PatchBaselineRegion: $region,
      SelectedPatchBaselines: ($baselines[0] | tojson),
      RateControlConcurrency: $concurrency,
      RateControlErrorThreshold: $errorThreshold,
      OutputLogEnableS3: $outputLogEnableS3,
      OutputS3BucketName: $outputBucket,
      OutputS3KeyPrefix: $outputPrefix,
      OutputBucketRegion: $outputBucketRegion,
      IsPolicyAttachAllowed: $policyAttach,
      HasDeletedBaseline: "false",
      TargetAccounts: $accountId,
      TargetRegions: $region,
      TargetType: $targetType,
      TargetTagKey: $tagKey,
      TargetTagValue: $tagValue,
      ResourceGroupName: $resourceGroup
    } | with_entries(select(.value != "")))
  }]' > '<workdir>/configuration-definitions.json'
```

```bash
aws ssm-quicksetup create-configuration-manager \
  --name '<confirmed-policy-name>' \
  --description 'Patch policy for <targets>' \
  --region '<region>' \
  --configuration-definitions 'file://<workdir>/configuration-definitions.json'
```

> The install-phase parameters `ConfigurationOptionsInstallValue` and `ConfigurationOptionsInstallNextInterval` apply only to `ScanAndInstall` policies, so omit both for `Scan`-only policies. Likewise, include the `OutputS3*`/`OutputBucketRegion` parameters only when S3 output logging is enabled, `TargetTagKey`/`TargetTagValue` only for `Tags`, and `ResourceGroupName` only for `ResourceGroups`.

`TargetAccounts` (this account's ID, from `aws sts get-caller-identity`) and `TargetRegions` are required for a single-account policy. Quick Setup rejects the call with "Either TargetAccounts or TargetOrganizationalUnits must be defined in parameters." when both target fields are missing, and `TargetRegions` must include `PatchBaselineRegion`.

Use the role pair found or created in Step 3 (or the customer's custom roles). `LocalDeploymentAdministrationRoleArn` and `LocalDeploymentExecutionRoleName` are both required for a single-account deployment.

`SelectedPatchBaselines` is a JSON string that maps each operating system to the baseline Quick Setup copies into the policy's `baseline_overrides.json`. Quick Setup reads only the `value` of each entry, so an empty map (`"{}"`) writes an empty file, and every scan and install then fails with exit code `163` and "Unable to find Baseline Override for Operating System". Never send `"{}"`.

For default baselines, set `PatchBaselineUseDefault: "default"` and send one entry for each OS that has an AWS default baseline, so nodes with any OS, including nodes added later, have a baseline. List the AWS default baselines with a read-only call:

```bash
aws ssm describe-patch-baselines --region '<region>' --filters Key=OWNER,Values=AWS \
  --query "BaselineIdentities[?ends_with(BaselineName, 'DefaultPatchBaseline')].[OperatingSystem,BaselineId,BaselineName,BaselineDescription]" \
  --output text
```

This returns one baseline per OS, for example `AWS-AmazonLinux2023DefaultPatchBaseline` for `AMAZON_LINUX_2023` and `AWS-DefaultPatchBaseline` for `WINDOWS`. Check that every OS of the targeted nodes is in the list. If `aws ssm get-default-patch-baseline --operating-system '<OS>' --region '<region>'` returns a different baseline for an OS, the account has registered its own default for that OS. Ask the customer which one the policy should use during Question 7, before the summary.

For custom baselines, set `PatchBaselineUseDefault: "custom"`, put the customer's baseline in the entry for each OS they named, and keep the AWS default baseline for every other OS. Each entry has `value` (the baseline ID or ARN), `label` (the baseline name), `description` and `disabled` (`false`). For example, with a custom Amazon Linux 2023 baseline:

```json
{
  "AMAZON_LINUX_2023": {"value": "pb-0123456789abcdef0", "label": "my-al2023-baseline", "description": "Custom baseline for Amazon Linux 2023", "disabled": false},
  "WINDOWS": {"value": "arn:aws:ssm:<region>:<aws-owner-account>:patchbaseline/pb-yyy", "label": "AWS-DefaultPatchBaseline", "description": "Default Patch Baseline Provided by AWS.", "disabled": false},
  "UBUNTU": {"value": "arn:aws:ssm:<region>:<aws-owner-account>:patchbaseline/pb-zzz", "label": "AWS-UbuntuDefaultPatchBaseline", "description": "Default Patch Baseline for Ubuntu Provided by AWS.", "disabled": false}
}
```

Include an entry for every other OS from the `describe-patch-baselines` list as well. Check each baseline ID or ARN against the SKILL.md Input allow-lists, and the label and description against the free-text rule. Build one file per OS with `jq`, then merge the files into `<workdir>/selected-baselines.json`:

```bash
jq -n --arg os 'AMAZON_LINUX_2023' --arg id '<baseline-id-or-arn>' \
  --arg label '<baseline-name>' --arg description '<baseline-description>' \
  '{($os): {value: $id, label: $label, description: $description, disabled: false}}' \
  > '<workdir>/baseline-AMAZON_LINUX_2023.json'
jq -n --arg os 'WINDOWS' --arg id '<baseline-id-or-arn>' \
  --arg label '<baseline-name>' --arg description '<baseline-description>' \
  '{($os): {value: $id, label: $label, description: $description, disabled: false}}' \
  > '<workdir>/baseline-WINDOWS.json'
jq -s add '<workdir>/baseline-AMAZON_LINUX_2023.json' '<workdir>/baseline-WINDOWS.json' \
  > '<workdir>/selected-baselines.json'
```

Run the per-OS command once for each OS in the list, and name every per-OS file in the `jq -s add` command. The Step 4 command passes the map as a string.

> **Note:** S3 encrypts every bucket with SSE-S3 by default, and this cannot be turned off. Recommend, per the Amazon S3 security best practices, that the output bucket has all four Block Public Access settings on and a bucket policy that denies requests where `aws:SecureTransport` is `false`. SSE-KMS is optional if the customer wants control of the key. Targets need write access to the bucket; for organization deployments the management account needs read access. These are AWS recommendations, not Patch Manager requirements.

### Step 5: Verify the Deployment

The policy works only after Quick Setup has deployed it and written its baseline file. Poll the deployment until the `Deployment` status summary is `SUCCEEDED`. It usually takes a few minutes. If it reports `FAILED`, report the status message and stop.

```bash
aws ssm-quicksetup get-configuration-manager --manager-arn '<manager-arn>' --region '<region>' \
  --query "{Id: ConfigurationDefinitions[0].Id, Deployment: StatusSummaries[?StatusType=='Deployment']}"
```

Take the configuration definition `Id` (the `<id>` used in the `QSConfigId-<id>` tag) from the output, and check the baseline file with a read-only call:

```bash
aws s3api list-objects-v2 --bucket 'aws-quicksetup-patchpolicy-<account-id>-<id>' \
  --expected-bucket-owner '<account-id>' \
  --prefix baseline_overrides.json --region '<region>' --query "Contents[].{Key: Key, Size: Size}"
```

The file must be listed and larger than 2 bytes. A 2-byte file is an empty list (`[]`), which means `SelectedPatchBaselines` had no entries, and every scan and install will fail with exit code `163`. Read the file with `aws s3 cp 's3://aws-quicksetup-patchpolicy-<account-id>-<id>/baseline_overrides.json' - --expected-bucket-owner '<account-id>' --region '<region>'` and check that it has a baseline whose `OperatingSystem` matches each OS of the targeted nodes. If the file is missing, empty, or lacks a targeted OS, tell the customer the policy is not ready and why. Don't say the policy is ready until this check passes. Fixing the policy (UpdateConfigurationDefinition) is not covered by this skill.

### Step 6: Report Results

After the patch policy is created, report to the customer:

- **Configuration Manager ARN** — the `ManagerArn` from the response
- **Policy Name** — the name used
- **Status** — creation status
- **Scan Schedule** — in human-readable and cron format
- **Install Schedule** — in human-readable and cron format (if applicable)
- **Targets** — what instances/groups are covered
- **Overlapping patch operations:** each overlap found in Step 3 (name, targets, operation) with the recommendation, or none found
- **Console link** — `https://<region>.console.aws.amazon.com/systems-manager/quick-setup`

Inform the customer that:

- The first scan runs at the next scheduled scan time, [date and time], and the first install waits for the next install window (`InstallNextInterval=true`) (if applicable; adjust to the value actually sent)
- If they want a scan sooner, you can run the policy's scan once after the deployment finishes (see "Running the first scan on demand")
- They can view and manage the policy in the Systems Manager Quick Setup console
- The policy creates State Manager associations behind the scenes to execute patching, and a managed node's patch compliance status matches the status of its State Manager association execution for that node

### Running the first scan on demand

When the customer asks for a scan sooner than the next scheduled scan time:

1. Confirm that Step 5 passed: the deployment is `SUCCEEDED` and `baseline_overrides.json` is larger than 2 bytes and covers each targeted OS. If not, run Step 5 now, and if it fails, report it and stop.
2. Find the scan association, `AWS-QuickSetup-PatchPolicy-ScanForPatches-<id>`, and its association ID:

   ```bash
   aws ssm list-associations --region '<region>' \
     --association-filter-list 'key=AssociationName,value=AWS-QuickSetup-PatchPolicy-ScanForPatches-<id>'
   ```

3. Running the association is a write. Show the customer the association name and ID and the number of targeted nodes, and wait for an explicit yes. If the policy uses `IsPolicyAttachAllowed=false`, also repeat the warning from the summary: nodes whose existing roles lack `AWSQuickSetupPatchPolicyBaselineAccess` and the `QSConfigId-<id>=<id>` tag will be denied access to the baseline bucket until one of the remedies is applied. Then run it once:

   ```bash
   aws ssm start-associations-once --association-ids '<scan-association-id>' --region '<region>'
   ```

4. Report that the scan has started, and that results appear in patch compliance when it finishes.

## Error Handling

| Scenario | Action |
|----------|--------|
| Invalid cron expression | Ask customer to verify cron syntax. Provide examples of valid expressions |
| IAM role not found | Follow Step 3. Offer to create the roles with the customer's itemised consent (`quicksetup-iam-roles`), to use custom roles, or to set them up in the console. |
| A policy with this name is already listed (ListConfigurationManagers) | Suggest a different name. Updating an existing policy (UpdateConfigurationDefinition) is not covered by this skill. |
| Insufficient permissions | Note that `ssm-quicksetup:CreateConfigurationManager` and `iam:PassRole` on the deployment roles (condition `iam:PassedToService`) are required, along with Quick Setup deployment role permissions |
| Invalid baseline ARN | Ask customer to verify the baseline exists in the specified region |
| Organization access denied | If targeting multiple accounts, ensure AWS Organizations is configured and the customer is signed in to the Organizations management account (a delegated administrator cannot create organization patch policies) |

## Common Patterns

**Single account, daily scan + weekly install:**

1. Scan: `cron(0 1 * * ? *)` (daily at 1 AM UTC)
2. Install: `cron(0 2 ? * SAT#1 *)` (first Saturday at 2 AM UTC)
3. Use default AWS baselines
4. The customer's reboot choice (`RebootIfNeeded` or `NoReboot`)

**Organization-wide patching:**
Organization-wide patch policies are out of scope for this skill. They must be created from the AWS Organizations management account. Route to clarify/abstain.

**Scan-only (compliance reporting):**

1. Operation: Scan only
2. Schedule: `cron(0 1 * * ? *)` (daily)
3. No reboot needed for scan operations

## Common Mistakes

**Mistake 1**: Creating a patch policy without the required Quick Setup IAM roles.
**Fix**: Ensure an administration and execution role pair exists in the account (`AWS-QuickSetup-PatchPolicy-LocalAdministrationRole` / `AWS-QuickSetup-PatchPolicy-LocalExecutionRole`, or the `AWS-QuickSetup-StackSet-Local-*` pair). The getting-started pair is created automatically when Quick Setup is first used in the console.

**Mistake 2**: Using overly aggressive install schedules without rate control.
**Fix**: Always ask for both `RateControlConcurrency` and `RateControlErrorThreshold` and send them explicitly to prevent patching too many instances simultaneously.

**Mistake 3**: Not informing the customer when the first execution will occur.
**Fix**: Always calculate and report when the schedule will first trigger based on the cron expression.

**Mistake 4**: Confusing scan and install schedules.
**Fix**: The scan schedule checks for missing patches. The install schedule actually installs them. Both need to be configured for Scan and Install operations.

**Mistake 5**: Sending `SelectedPatchBaselines` as `"{}"` for default baselines.
**Fix**: Send one entry per OS from `describe-patch-baselines` (Step 4), and check after deployment that `baseline_overrides.json` is larger than 2 bytes (Step 5).

## Security Considerations

Defer to the Shared safety envelope in SKILL.md for the generic IAM, least-privilege, encryption, and data-sensitivity guidance — do not restate it here. Operation-specific details:

- **IAM.** The Quick Setup patch policy requires an administration and execution role pair (see Step 3). Minimum caller permissions: `ssm-quicksetup:CreateConfigurationManager`, `ssm-quicksetup:GetConfigurationManager`, and `iam:PassRole` on `arn:<partition>:iam::<account>:role/AWS-QuickSetup-*` (or the custom role ARNs from option 2), with condition `iam:PassedToService` in [`ssm-quicksetup.amazonaws.com`, `cloudformation.amazonaws.com`]. Add `iam:GetRole`, `iam:ListAttachedRolePolicies`, `iam:ListRolePolicies` and `iam:GetRolePolicy` on `role/AWS-QuickSetup-*` for the Step 3 role checks; `ssm:DescribeInstanceInformation` (or `resource-groups:ListGroupResources` for a resource group) for the node count; `ssm-quicksetup:ListConfigurationManagers` and `ssm:ListAssociations` for the overlap check; `ssm:DescribePatchBaselines`, `ssm:GetDefaultPatchBaseline` and `sts:GetCallerIdentity` for the baseline map and `TargetAccounts`; `s3:ListBucket` and `s3:GetObject` on the Quick Setup baseline bucket for the Step 5 check; `ec2:DescribeIamInstanceProfileAssociations` and `iam:GetInstanceProfile` for the Step 3 instance-profile lookup; `ssm-quicksetup:TagResource` if you pass tags; and `s3:GetBucketLocation` on the output bucket for the ownership check when S3 logging is on.
- **Least privilege.** The execution role carries the broad `AWSQuickSetupPatchPolicyDeploymentRolePolicy` — review it before enabling in production; the administration role can only assume the execution role. Never attach the `AWSQuickSetupPatchPolicyPermissionsBoundary` permissions boundary to your own users or roles; it is only for the Quick Setup managed roles.
- **Data sensitivity.** Patch policy configurations reveal maintenance windows, patching cadences, and target infrastructure. Output logs may contain hostnames, IP addresses, and package version details.
- **Encryption.** S3 encrypts every bucket with SSE-S3 by default, and this cannot be turned off. Recommend, per the Amazon S3 security best practices, that the output bucket has all four Block Public Access settings on and a bucket policy that denies requests where `aws:SecureTransport` is `false`. SSE-KMS is optional if the customer wants control of the key. Targets need write access to the bucket; for organization deployments the management account needs read access. These are AWS recommendations, not Patch Manager requirements.
