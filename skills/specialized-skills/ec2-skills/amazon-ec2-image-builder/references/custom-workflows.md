# Advanced builds: custom image workflows and execution roles

Image Builder's build and test stages are themselves workflows. Unless custom workflows are attached, every AMI build uses the Amazon-managed defaults - `build-image` (BUILD) and `test-image` (TEST); container builds use `build-container`/`test-container`. Most users never need to change them: customize only when the default stages can't express the build.

## The execution role comes first

Custom workflows always require an execution role - the role Image Builder itself assumes to run the workflows. Without one, `create-image`/`create-image-pipeline` rejects the request: `An execution role is required to provide workflows`. `EC2ImageBuilderExecutionPolicy` covers the baseline permissions:

```bash
execution_role_arn=$(aws iam create-role --role-name ${name}-execution \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"imagebuilder.amazonaws.com"},"Action":"sts:AssumeRole","Condition":{"StringEquals":{"aws:SourceAccount":"${account_id}"}}}]}' \
  --query Role.Arn --output text)
aws iam attach-role-policy --role-name ${name}-execution --policy-arn arn:aws:iam::aws:policy/EC2ImageBuilderExecutionPolicy
```

This is not the build role from creating-images.md step 3 (that one lives on the build instance) - the execution role is assumed by the service.

## Define and attach workflows

ALWAYS start from the current Amazon-managed workflow document and modify it - `aws imagebuilder get-workflow --workflow-build-version-arn arn:aws:imagebuilder:${region}:aws:workflow/build/build-image/x.x.x` returns the YAML in `data`. It carries steps a from-scratch document omits (sanitization, metadata collection, conditional guards). The shape below is a trimmed illustration - not a complete build workflow:

```yaml
name: ${workflow_name}
description: Custom build workflow
schemaVersion: 1.0
steps:
  - name: LaunchBuildInstance
    action: LaunchInstance
    onFailure: Abort
    inputs:
      waitFor: "ssmAgent"
  - name: ApplyBuildComponents
    action: ExecuteComponents
    onFailure: Abort
    inputs:
      instanceId.$: "$.stepOutputs.LaunchBuildInstance.instanceId"
  - name: SanitizeInstance
    action: SanitizeInstance
    onFailure: Abort
    inputs:
      instanceId.$: "$.stepOutputs.LaunchBuildInstance.instanceId"
  - name: CreateOutputAMI
    action: CreateImage
    onFailure: Abort
    inputs:
      instanceId.$: "$.stepOutputs.LaunchBuildInstance.instanceId"
  - name: TerminateBuildInstance
    action: TerminateInstance
    onFailure: Continue
    inputs:
      instanceId.$: "$.stepOutputs.LaunchBuildInstance.instanceId"
outputs:
  - name: ImageId
    value: "$.stepOutputs.CreateOutputAMI.imageId"
```

A build workflow without `SanitizeInstance` (Linux; Windows: `RunSysPrep`) ships an AMI with baked-in SSH host keys and machine-id.

Like components, `create-workflow` accepts `--dry-run` to validate the document without creating anything (success = `DryRunOperationException` - see SKILL.md, Common mistakes). Create your version, then attach it along with the execution role:

```bash
custom_workflow_arn=$(aws imagebuilder create-workflow --name ${name}-build --semantic-version 1.0.0 --type BUILD \
  --data file://workflow.yaml --region ${region} \
  --query workflowBuildVersionArn --output text)
aws imagebuilder create-image --image-recipe-arn ${recipe_arn} \
  --infrastructure-configuration-arn ${infra_arn} \
  --workflows "workflowArn=${custom_workflow_arn}" "workflowArn=arn:aws:imagebuilder:${region}:aws:workflow/test/test-image/x.x.x" \
  --execution-role ${execution_role_arn} --region ${region}
```

- The `--workflows` list replaces the managed BUILD and TEST defaults (distribution still runs, and an `ON_DEMAND_AMI_CVE` scan still runs - the managed `test-ami-scan` workflow is auto-inserted after build; a `TEST_INSTANCE_CVE` scan's findings collection is a step of the managed TEST workflow, so a custom TEST workflow without that step loses it) - which is why the example re-attaches the managed test workflow; a list without one drops the TEST stage entirely (`imageTestsEnabled` doesn't restore it). The same `--workflows` + `--execution-role` pair works on `create-image-pipeline`, and on `update-image-pipeline` to attach to an existing pipeline (an update replaces the pipeline's configuration - resend every field being kept).
- Workflow types: `BUILD`, `TEST`, `DISTRIBUTION`. A distribution workflow is an optional override - without one, the attached distribution configuration still runs (`distribute-image`/`distribute-container` are the managed starting points). Managed defaults: `arn:aws:imagebuilder:${region}:aws:workflow/build/build-image/x.x.x` and `.../workflow/test/test-image/x.x.x`; variants exist (e.g. `express-build-image`, which trades full EC2 status checks for speed, and `build-image-with-update-ssm-agent`) - browse with `aws imagebuilder list-workflows --owner Amazon`.
- Workflows can pause for approval or external automation with a `WaitForAction` step: it publishes an `EC2 Image Builder Workflow Step Waiting` EventBridge event and can invoke a Lambda asynchronously (`lambdaFunctionName`, optional `payload`; needs scoped `lambda:InvokeFunction` on the execution role). Whatever responds resumes or stops the build via `send-workflow-step-action --action RESUME|STOP` (pause default 3 days, max 7). A waiting step is someone's approval gate: report what it's waiting on (`list-waiting-workflow-steps`) and never send RESUME or STOP without the user's explicit decision for that build.
- For approval before distribution without writing a workflow, attach the Amazon-managed `test-image-with-wait-for-action` TEST workflow (alongside the managed build workflow, with an execution role): the build pauses at the end of the TEST stage - the image stays TESTING while `list-waiting-workflow-steps` shows the step (name `WaitForActionAtEnd`). On the user's decision: `aws imagebuilder send-workflow-step-action --step-execution-id ${step_id} --image-build-version-arn ${build_arn} --action RESUME --reason "${why}"` to approve (distribution then proceeds), `--action STOP` to reject. That user direction is the explicit decision the rule above requires.
- An `ExecuteStateMachine` step starts a Step Functions state machine (`stateMachineArn`, optional JSON `input`) and waits for completion - the hook for compliance or certification flows. The execution role needs `states:StartExecution` and `states:DescribeExecution`, scoped to the state machine and its executions.
- A `RunCommand` step runs an SSM command document against the build instance - the hook for hardening, scanning, or setup logic that lives in SSM documents rather than components. `EC2ImageBuilderExecutionPolicy` grants `ssm:SendCommand` only on the AWS-managed run-script documents; a custom document needs the execution role granted `ssm:SendCommand` on `arn:${partition}:ssm:${region}:${account_id}:document/${document_name}` as well:

```yaml
  - name: RunHardeningDoc
    action: RunCommand
    onFailure: Abort
    inputs:
      documentName: ${ssm_document_name}
      parameters:
        osPlatform:
          - "linux"
      instanceId.$: "$.stepOutputs.LaunchBuildInstance.instanceId"
```

- **System variables** (`$.imagebuilder.<name>`, read-only; inside strings use `{{ $.imagebuilder.<name> }}`): `cloudWatchLogGroup`, `cloudWatchLogStream`, `collectImageMetadata`, `collectImageScanFindings`, `distributionConfigurationArn`, `imageArn`, `imageBuildNumber`, `imageId`, `imageName`, `imageType`, `imageVersionNumber`, `platform`, `s3Logs`, `subnetId`, `terminateInstanceOnCompletion`, `terminateInstanceOnFailure`, `workflowPhase`, `workingDirectory`, plus `sourceImageARN`, `securityGroups`, `instanceProfileName`, `hasBuildComponents`, `hasComponents` - keep every guard and reference the cloned managed document carries (e.g. the `hasBuildComponents` `if` guard on ExecuteComponents). Step outputs chain only through `$.stepOutputs.<StepName>.<output>`, and each action defines its outputs (`LaunchInstance` outputs only `instanceId`). A workflow's declared `outputs` reach later workflows as `$.workflowOutputs.<name>` (the managed test-container document reads `$.workflowOutputs.InstanceId`).
- If a custom-workflow build finishes AVAILABLE but the "output" AMI is just the parent AMI (possibly owned by another account): the build likely attached only a TEST workflow - without a BUILD workflow, no new AMI is created.
- Per-action inputs, outputs, timeouts, and IAM requirements: the [supported step actions documentation](https://docs.aws.amazon.com/imagebuilder/latest/userguide/wfdoc-step-actions.html); document schema and management: the [image workflows documentation](https://docs.aws.amazon.com/imagebuilder/latest/userguide/manage-image-workflows.html).
