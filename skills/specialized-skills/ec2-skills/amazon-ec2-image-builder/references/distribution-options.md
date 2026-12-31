# Distribution options

How the output AMI gets where it's needed. All of these live in a distribution configuration attached to the pipeline or one-off build. Default with no distribution configuration: the AMI lands in the build Region only - right for most users; treat everything below as opt-in.

## Launch templates (new Auto Scaling launches use each new AMI)

The default recommendation for Auto Scaling groups: put the launch template in the distribution configuration - never create launch template versions manually after each build:

```bash
aws imagebuilder create-distribution-configuration --name ${name}-dist \
  --distributions '[{"region":"${region}","amiDistributionConfiguration":{"name":"${name}-{{imagebuilder:buildDate}}"},"launchTemplateConfigurations":[{"launchTemplateId":"${lt_id}","setDefaultVersion":true}]}]' \
  --region ${region}
```

After each successful build, the service-linked role creates a new launch template version pointing at the new AMI and sets it as the default; an ASG referencing `$Default` (or `$Latest`) picks it up with no manual steps - for new launches; instances already running keep the old AMI until an instance refresh or natural churn (creating-images.md step 9).

- Verify which version the ASG uses (`aws autoscaling describe-auto-scaling-groups ... --query "AutoScalingGroups[0].[LaunchTemplate, MixedInstancesPolicy.LaunchTemplate.LaunchTemplateSpecification]"` - a mixed-instances group keeps its launch template under `MixedInstancesPolicy`, so whichever is non-null holds the version). If it pins a numbered version, ask before switching it to `Version=\$Default` - a pinned version is often deliberate change control, and the switch is what opts the ASG into automatic rollout: each new AMI then reaches whatever uses that launch template with no approval step. Point at a staging launch template if that's not wanted.
- Alternative: `resolve:ssm` in the template's ImageId pointing at a parameter this pipeline publishes - use it when the launch template is managed through IaC.

## SSM parameters (publish the AMI ID for downstream automation)

```json
"ssmParameterConfigurations": [{"parameterName": "/imagebuilder/${name}/latest", "dataType": "aws:ec2:image"}]
```

- `dataType: aws:ec2:image` is recommended - SSM validates the value is a real AMI ID.
- **Permissions gotcha (fails after a successful build):** Image Builder's service-linked role can only write parameters under the `/imagebuilder/` prefix.
  - Simplest fix: name the parameter under `/imagebuilder/` (zero IAM changes). For any other name, create an execution role with `EC2ImageBuilderExecutionPolicy` plus `ssm:PutParameter` scoped to the parameter's ARN (and `ec2:DescribeImages` for the `aws:ec2:image` data type), and pass it on the build ([custom-workflows.md](custom-workflows.md) has the create-role command and trust policy).
  - If the permission is missing, the build and tests succeed and the image then goes `FAILED` at the integration stage with an `ssm:PutParameter` AccessDenied in `image.state.reason`. The message may not name every failed parameter - fix the full set from the distribution configuration. The AMI already exists: with the user's go-ahead, publish the parameter yourself - `aws ssm put-parameter --name ${param} --type String --data-type aws:ec2:image --value ${ami_id} --overwrite` - which rolls the AMI out to every consumer of the parameter; or start a new build (`retry-image` doesn't cover this stage - troubleshooting.md step 4).
- The `/imagebuilder/` prefix matters twice: it's what the service-linked role can publish to AND read at schedule time - so a published parameter can also feed a downstream pipeline's parent image (pipeline chaining - creating-images.md, Patterns).

## Other Regions

Add more entries to `distributions`, one per Region, each with its own `amiDistributionConfiguration`; keep an entry for the build Region itself (the example above) - the output AMI is created in the build Region either way, and the build-Region entry is how you customize its name/tags/permissions. Note the cost: every Region stores its own snapshot copy. Only add Regions the user actually launches in. Tag output AMIs for governance/cost allocation with `"amiTags": {"team": "${team}"}` inside `amiDistributionConfiguration`.

For an "all Regions" request: pipelines and distribution configurations operate within one partition - for GovCloud or China Regions, run a pipeline in that partition. Opt-in Regions must already be enabled in the account, and vulnerability scans don't follow copies - Inspector coverage stays on the build-Region image (creating-images.md step 7).

## Copy an existing AMI without a rebuild (distribute-image)

`aws imagebuilder distribute-image --source-image ${ami_id} --distribution-configuration-arn ${dist_arn} --execution-role ${role_arn}` pushes an AMI that already exists through a distribution configuration - new Regions or accounts, no rebuild.

- The execution role is required (imagebuilder-trust). `EC2ImageBuilderExecutionPolicy` suffices when the source AMI is one Image Builder built - its image- and snapshot-attribute actions (`ec2:ModifyImageAttribute`, `ec2:ModifySnapshotAttribute`) are scoped to the `CreatedBy: EC2 Image Builder` tag (the copy itself is unconditioned), so distributing an AMI from anywhere else (instance-baked, public) fails at the `ModifyImageAttributes` step against the untagged source; for those, grant the role `ec2:ModifyImageAttribute` without the tag condition, scoped to the source image: `arn:${partition}:ec2:${region}::image/${ami_id}` (image ARNs have an empty account field).
- The call creates a new image resource named after the source AMI's EC2 name (characters outside letters, digits, `-`, `_`, and spaces become `-`), version `1.0.0`, that runs `DISTRIBUTING` like any build, plus a `/aws/imagebuilder/` log group under that generated name. Prefix-based teardown discovery misses both unless the source AMI's name carries the prefix - record the generated name for teardown.
- A FAILED distribution can still have produced real copies - check `outputResources.amis` either way.

## Cross-account sharing and encryption

Cross-account distribution of an encrypted AMI requires a customer-managed key in the recipe's block device mappings, planned before the first build - the default AWS-managed EBS key can't be shared ([creating-images.md](creating-images.md) step 5). The key itself must also be granted: its key policy must let each consuming account use it (`kms:DescribeKey`, `kms:ReEncrypt*`, `kms:CreateGrant`, `kms:Decrypt` per the EC2 shared-AMI documentation; for `targetAccountIds` copies the grantee is each target account's `EC2ImageBuilderDistributionCrossAccountRole`). Without that, the share succeeds and every launch in the consumer account fails - failures this account can't see. Two forms, both in `amiDistributionConfiguration`:

- `launchPermission` shares the AMI in place. Always list explicit targets - account IDs (`"launchPermission": {"userIds": ["${consumer_account_id}"]}`) or organization/OU ARNs (`organizationArns`/`organizationalUnitArns`). A launch permission opened to all accounts makes the AMI public - Image Builder never does that unless told to.
- `targetAccountIds` copies the AMI into each target account. The copy requires the `EC2ImageBuilderDistributionCrossAccountRole` role (with `Ec2ImageBuilderCrossAccountDistributionAccess`) to exist in every target account first, created per the AWS cross-account distribution documentation, with its trust policy scoped to the source account. Without it the build succeeds and distribution then fails with AccessDenied in `image.state.reason` - fix the role, then `retry-image`.

`kmsKeyId` in this file only encrypts copies made to other Regions or accounts - the output AMI's own encryption comes from the recipe, per the requirement above. A distribution failure quoting `Snapshots encrypted with the AWS Managed CMK can't be shared` has two fixes - follow the remediation sentence the service appends: the SOURCE AMI's snapshots on the default key → re-bake with a customer-managed key in the recipe; a COPY's snapshots → set a customer-managed `kmsKeyId` on this distribution so the copy is re-encrypted before sharing.
