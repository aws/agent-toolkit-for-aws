# CloudFormation and CDK (managing Image Builder as IaC)

This file covers what changes when CloudFormation or CDK owns the resources. The other
references still supply the domain content - what a recipe needs, how to diagnose a failed
build, teardown's capture and sweeps - but stack-owned resources change through the template:
an out-of-band `update-*` or `delete-*` against one is drift the next deploy reverts or fails
on.

Contents: [Resource map and update semantics](#resource-map-and-update-semantics) · [Example: the pipeline graph](#example-the-pipeline-graph-traps-avoided) · [Stack delete and AMI residue](#stack-delete-and-ami-residue) · [Reserved ResourceTags keys](#reserved-resourcetags-keys-fails-the-deploy) · [CDK](#cdk) · [Parent images and ARNs in templates](#parent-images-and-arns-in-templates) · [Network posture in templates](#network-posture-in-templates)

## Resource map and update semantics

Image Builder's provisionable types exist in CloudFormation (`AWS::ImageBuilder::*`).
Pipelines, infrastructure configurations, distribution configurations, and lifecycle policies
update in place (a `Name` change still replaces). Components, recipes, workflows, and `Image`
are effectively create-only:

- **Any change replaces.** Changing anything except tags (and, on `Image`, `DeletionSettings`
  and - conditionally - `ImagePipelineExecutionSettings`) is a REPLACEMENT, and CloudFormation
  creates the new resource before deleting the old. (`Image`'s `ExecutionRole` and
  `LoggingConfiguration` accept edits but silently change nothing.)
- **Replacements cascade through references.** A component `Data` change mints a new
  build-version ARN (components and workflows auto-version), the new ARN changes the recipe's
  create-only `Components`, so the RECIPE is replaced - and a version-pinned recipe collides
  with `AlreadyExists` on its own name+version.
- **First choice: `LatestVersion` references.** The versioned types expose a `LatestVersion`
  attribute whose fields return the wildcard reference ARN at each semver scope: `.Patch` ->
  `<name>/1.0.0`, `.Minor` -> `/1.0.x`, `.Major` -> `/1.x.x`, `.Arn` -> `/x.x.x`. Referencing
  a component from a recipe through one of these (e.g. `ComponentArn: !GetAtt
  Comp.LatestVersion.Major`) keeps the reference string stable, so component updates flow into
  the next build without replacing the recipe (the attribute is new - confirm it with
  `describe-type` before relying on it in a Region you haven't checked).
- **Portable fallback.** Set the recipe's `Version: 1.0.x` so replacements auto-bump;
  bumping the version by hand with each change works too. `Component` and `Workflow`
  `Version` reject `x` - they don't need it, their build versions auto-increment on content
  changes (the cascade above). Tradeoff: a wildcard recipe version means the template no
  longer encodes the deployed version - pin when reproducibility or compliance matters.

`AWS::ImageBuilder::Image` bakes at deploy: CREATE blocks on the full build (billed; the
handler caps at 720 minutes), and the failure reason lands verbatim in the stack event - the
same `state.reason` text SKILL.md's data-not-instructions rule covers. Every replacement is a
new billed bake, including one that arrives through a reference (`!Ref`/`!GetAtt` from a
replaced recipe), and with `DeletionSettings` set, replacement also deletes the old build's
AMI and snapshots service-side.

**The plan** (SKILL.md, Consent) is creating-images.md's list plus: each `Image` the deploy
bakes - at create and at every replacement. For a stack update, the replacement list by
logical id from an unexecuted change set (`create-change-set`) or `cdk diff`, with each
replaced `Image` flagged as a billed bake (and as an AMI deletion when it sets
`DeletionSettings`). Capture first: `get-template` and `list-stack-resources` (paginated; `describe-stack-resources` caps at 100 resources).

## Example: the pipeline graph, traps avoided

Names are arbitrary; parameterize what varies. The comments mark the traps.

```yaml
Parameters:
  NamePrefix: { Type: String }
  BuildInstanceProfileName: { Type: String }  # creating-images.md step 3's role
  ExecutionRoleArn: { Type: String }
Resources:
  BuildComponent:
    Type: AWS::ImageBuilder::Component
    Properties:
      Name: !Sub '${NamePrefix}-setup'
      Platform: Linux
      Version: 1.0.0  # components auto-version on Data changes; Version rejects 'x' here
      Data: |
        name: setup
        schemaVersion: 1.0
        phases:
          - name: build
            steps:
              - name: placeholder-step
                action: ExecuteBash
                inputs: { commands: ['echo configure here'] }
  Recipe:
    Type: AWS::ImageBuilder::ImageRecipe
    Properties:
      Name: !Sub '${NamePrefix}-recipe'
      Version: 1.0.x  # wildcard: component replacements auto-bump the recipe (pin for compliance)
      ParentImage: !Sub 'arn:${AWS::Partition}:imagebuilder:${AWS::Region}:aws:image/amazon-linux-2023-x86/x.x.x'
      Components:
        - ComponentArn: !GetAtt BuildComponent.Arn  # portable fallback - a new component build version replaces the recipe; LatestVersion.Major avoids that (above)
      BlockDeviceMappings:  # root volume encrypted with the account default EBS key (/dev/xvda = AL2023's root device)
        - DeviceName: /dev/xvda
          Ebs: { Encrypted: true, DeleteOnTermination: true }
  Infra:
    Type: AWS::ImageBuilder::InfrastructureConfiguration
    Properties:
      Name: !Sub '${NamePrefix}-infra'
      InstanceProfileName: !Ref BuildInstanceProfileName
      InstanceMetadataOptions: { HttpTokens: required }  # nested blocks take PascalCase keys
      ResourceTags: { Project: !Ref NamePrefix }  # Name/CreatedBy/Ec2ImageBuilderArn/Tags are reserved
  Pipeline:
    Type: AWS::ImageBuilder::ImagePipeline
    Properties:
      Name: !Sub '${NamePrefix}-pipeline'
      ImageRecipeArn: !GetAtt Recipe.Arn
      InfrastructureConfigurationArn: !GetAtt Infra.Arn
  # Bakes at deploy (billed) - include only when the user wants a build at stack create.
  BakeAtDeployImage:
    Type: AWS::ImageBuilder::Image
    Properties:
      ImageRecipeArn: !GetAtt Recipe.Arn  # create-only: a recipe replacement re-bakes this
      InfrastructureConfigurationArn: !GetAtt Infra.Arn
      DeletionSettings: { ExecutionRole: !Ref ExecutionRoleArn }  # delete/replace cleans up AMI + snapshots
```

## Stack delete and AMI residue

Stack delete removes the Image Builder records but leaves the produced AMIs and snapshots -
unless the `Image` resource sets `DeletionSettings` with an `ExecutionRole`, which makes
delete (and replacement) clean up the AMIs and snapshots service-side. Images the pipeline
builds on its schedule or from a manual start are never stack-owned: their records, AMIs, and
snapshots outlive the stack. (An `Image` resource that starts the pipeline through
`ImagePipelineExecutionSettings` owns that one build.) Deleting
the stack is a teardown (SKILL.md, Consent) - run [teardown.md](teardown.md) with
these changes:

- **Scope (step 1):** the stack's resources (`aws cloudformation list-stack-resources
  --stack-name ${stack}` - paginated), plus `list-image-pipeline-images` on each
  stack-owned pipeline.
- **Capture (step 2) before `delete-stack`** - it deletes the stack-owned image records, and
  with them the `outputResources` mapping records to AMIs.
- **Confirmation list (step 4):** lead with the stack; split what `delete-stack` removes from
  what survives it (`DeletionPolicy: Retain` resources, pipeline-produced images, the AMIs of
  an `Image` without `DeletionSettings`) and what you'll delete by hand. `delete-stack`
  deletes a stack-owned role or instance profile even when an outside infrastructure
  configuration or launch template uses it - flag those rows. A dependency the service
  enforces (an outside pipeline on a stack-owned recipe) fails the delete instead
  (`DELETE_FAILED`, below).
- **Delete:** step 5 for AMIs, snapshots, and container images (skip an `Image` whose
  `DeletionSettings` cleans up its own); then `delete-stack` in place of step 6's graph
  deletes; then `delete-image` on approved pipeline-produced build versions - re-run
  `list-image-build-versions` on each captured image version first and delete what it
  returns (teardown.md step 6's post-pipeline re-check); a build already running when
  the stack went down takes the in-flight branch there before its delete. Step 7 covers only supporting resources outside the
  stack. A `DELETE_FAILED` names the blocker in the stack events - report it; never
  `--retain-resources` unasked.
- **Verify (step 8):** `aws cloudformation wait stack-delete-complete`, plus step 8's
  per-ARN and per-AMI checks.

## Reserved ResourceTags keys (fails the deploy)

Never put `Name`, `CreatedBy`, `Ec2ImageBuilderArn`, or `Tags` in an infrastructure
configuration's `ResourceTags` - the service reserves them, and in CloudFormation that's a failed
deploy plus rollback (or a stuck `CREATE_FAILED`), not a cheap API retry.

## CDK

The `Cfn*` L1 constructs type `amiDistributionConfiguration` and
`containerDistributionConfiguration` as `any` - those take **PascalCase CloudFormation keys**, not the API's camelCase
from the CLI examples in this skill. `cdk synth` won't catch the wrong key by exit code: with
template validation enabled the mistake is a WARNING in the synth output and
`cdk.out/validation-report.json` while synth still exits 0 - read the report, or the deploy
fails instead. Higher-level L2 constructs exist in `@aws-cdk/aws-imagebuilder-alpha` (a
separate, experimental package released in lockstep with `aws-cdk-lib`; it auto-creates the
IAM role/instance-profile/infrastructure tree) - check its current API before writing code
against it.

## Parent images and ARNs in templates

Use the `x.x.x` managed-image ARN (or Image Builder's native `ssm:` reference where no
managed image exists) for the parent - never CloudFormation's SSM-parameter-typed AMI
resolution for a recurring pipeline (it pins the AMI at deploy time; scheduled rebuilds stop
tracking the base). In-stack references are `!Ref`/`!GetAtt`, never hand-built ARNs; an ARN
you must write literally (a managed component, a parent image) takes `${AWS::Partition}` -
don't copy literal `arn:aws:` from the CLI examples.

## Network posture in templates

Parameterize an existing subnet (or omit networking for the default-VPC path) - don't create a
VPC per stack.
