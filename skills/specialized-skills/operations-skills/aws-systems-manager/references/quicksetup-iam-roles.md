# Quick Setup IAM Roles for Patch Policy

This reference contains the IAM role definitions required by Quick Setup patch policies. These roles are created only when the customer consents and neither the default roles nor custom roles are available. Reached from the create-patch-schedule workflow when it returns `next_route: quicksetup-iam-roles`.

Create each role with its trust policy. The administration role gets only `sts:AssumeRole` on the execution role: in the CloudFormation StackSet self-managed permission model the administration role only assumes the execution role, so the deployment policy is reserved for the execution role (least privilege). For the execution role, prefer letting Quick Setup create the roles, or attaching the AWS managed policy by ARN as shown, over hand-copying an inline policy, which can drift. The administration role's inline policy is a single grant with no published managed equivalent.

- The administration role is granted only `sts:AssumeRole` on the execution role. The execution role gets the `AWSQuickSetupPatchPolicyDeploymentRolePolicy` managed policy (AWS manual-onboarding procedure).
- Do not set a permissions boundary on either StackSet role. Quick Setup applies `AWSQuickSetupPatchPolicyPermissionsBoundary` itself to the roles it creates when the configuration deploys. A boundary on the execution role blocks `cloudformation:CreateStack`, and the deployment fails.
- Never attach `AWSQuickSetupPatchPolicyPermissionsBoundary` to any role or user yourself. AWS says it "should only be attached to Quick Setup managed roles".

These are the role names from the Quick Setup getting-started guide. Create them only after the customer has confirmed the itemised list from the create-patch-schedule workflow (role names, trust principals and conditions, the `sts:AssumeRole` grant, the managed policy, and the `CreatedBy=PatchManagerAgent` tag on both roles).

Source: https://docs.aws.amazon.com/systems-manager/latest/userguide/quick-setup-getting-started.html

Administration and execution role permission model: https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/stacksets-prereqs-self-managed.html

Get the partition from the caller's ARN (field 2 of `aws sts get-caller-identity --query Arn --output text`, for example `aws` or `aws-cn`). Check `<account-id>` and `<partition>` against the SKILL.md Input allow-lists, and build each policy document with `jq` in the private directory (SKILL.md Shared safety envelope), so neither value is spliced into the JSON by hand.

## Role 1: AWS-QuickSetup-PatchPolicy-LocalAdministrationRole

```bash
jq -n --arg account '<account-id>' --arg partition '<partition>' '{
  Version: "2012-10-17",
  Statement: [{
    Effect: "Allow",
    Principal: {Service: "cloudformation.amazonaws.com"},
    Action: "sts:AssumeRole",
    Condition: {
      StringEquals: {"aws:SourceAccount": $account},
      ArnLike: {"aws:SourceArn": "arn:\($partition):cloudformation:*:\($account):stackset/AWS-QuickSetup-*"}
    }
  }]
}' > '<workdir>/admin-role-trust.json'
aws iam create-role \
  --role-name AWS-QuickSetup-PatchPolicy-LocalAdministrationRole \
  --description "Quick Setup Local Administration Role for patch policy deployments" \
  --tags Key=CreatedBy,Value=PatchManagerAgent \
  --assume-role-policy-document 'file://<workdir>/admin-role-trust.json'
```

> The `aws:SourceAccount` and `aws:SourceArn` conditions are confused-deputy protection. The `aws:SourceArn` value is the ARN of the StackSet that CloudFormation StackSets acts for, not the ARNs of the individual stacks it creates. Together with `aws:SourceAccount`, it limits assumption to Quick Setup StackSets in this account. Substitute `<account-id>` with the target account ID.

Then grant the administration role permission to assume the execution role, and nothing else. Substitute `<account-id>` with the caller's account ID (for example from `aws sts get-caller-identity --query Account --output text`):

```bash
jq -n --arg account '<account-id>' --arg partition '<partition>' '{
  Version: "2012-10-17",
  Statement: [{
    Effect: "Allow",
    Action: "sts:AssumeRole",
    Resource: "arn:\($partition):iam::\($account):role/AWS-QuickSetup-PatchPolicy-LocalExecutionRole"
  }]
}' > '<workdir>/assume-execution-role.json'
aws iam put-role-policy \
  --role-name AWS-QuickSetup-PatchPolicy-LocalAdministrationRole \
  --policy-name AssumeExecutionRole \
  --policy-document 'file://<workdir>/assume-execution-role.json'
```

## Role 2: AWS-QuickSetup-PatchPolicy-LocalExecutionRole

```bash
jq -n --arg account '<account-id>' --arg partition '<partition>' '{
  Version: "2012-10-17",
  Statement: [{
    Effect: "Allow",
    Principal: {AWS: "arn:\($partition):iam::\($account):role/AWS-QuickSetup-PatchPolicy-LocalAdministrationRole"},
    Action: "sts:AssumeRole"
  }]
}' > '<workdir>/execution-role-trust.json'
aws iam create-role \
  --role-name AWS-QuickSetup-PatchPolicy-LocalExecutionRole \
  --description "Quick Setup Local Execution Role for patch policy deployments" \
  --tags Key=CreatedBy,Value=PatchManagerAgent \
  --assume-role-policy-document 'file://<workdir>/execution-role-trust.json'
```

Then attach the AWS managed policy:

```bash
aws iam attach-role-policy \
  --role-name AWS-QuickSetup-PatchPolicy-LocalExecutionRole \
  --policy-arn 'arn:<partition>:iam::aws:policy/AWSQuickSetupPatchPolicyDeploymentRolePolicy'
```

## Return to the dispatcher

After both roles are created, return a structured outcome to the dispatcher so it resumes the create-patch-schedule workflow at its role-verification step:

```
next_route: create-patch-schedule
resume_at: Step 3, verify the created roles
roles_created: AWS-QuickSetup-PatchPolicy-LocalAdministrationRole, AWS-QuickSetup-PatchPolicy-LocalExecutionRole
account_id: <account-id>
region: <region>
```

## Security Considerations

- **Caller permissions:** `iam:CreateRole`, `iam:PutRolePolicy`, `iam:AttachRolePolicy` and `iam:GetRole` on `arn:<partition>:iam::<account>:role/AWS-QuickSetup-*` (Quick Setup getting started), plus `iam:TagRole`, because the commands above tag both roles.
- **What the roles grant:** the administration role can only `sts:AssumeRole` the execution role. The execution role holds `AWSQuickSetupPatchPolicyDeploymentRolePolicy`, which lets CloudFormation create Quick Setup resources and create `AWS-QuickSetup-*` roles only with the `AWSQuickSetupPatchPolicyPermissionsBoundary` boundary.
- **No boundary on these two roles:** see the bullets at the top of this file.
- **Pre-existing roles:** do not modify roles this session did not create (SKILL.md Shared safety envelope).
