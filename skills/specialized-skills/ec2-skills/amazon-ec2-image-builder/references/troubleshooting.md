# Troubleshooting an Image Builder build

(Applies to any Image Builder build, not only ones created through this skill; exit-code examples are Linux - Windows conventions are in [other-image-types.md](other-image-types.md).)

Contents: [Find the failed build](#1-find-the-failed-build) · [Localize with get-image](#2-localize-with-get-image) · [Read the failing step's output](#3-read-the-failing-steps-output) · [Fix, then rebuild](#4-fix-then-rebuild) · [Live debugging](#live-debugging-on-the-build-instance) · [Common errors](#common-errors) · [Baked-AMI oddities](#a-note-on-baked-ami-oddities)

## 1. Find the failed build

Given a build ARN, go to step 2. Given a pipeline: `list-image-pipeline-images` on its ARN lists every build and shows whether the pipeline ever succeeded (`get-image-pipeline`'s `lastRunStatus`/`dateLastRun` cover only the last run - no build ARN, no history; older clients silently omit `lastRunStatus` while `dateLastRun` comes through on every version). First-build failure → configuration; regression on a scheduled build → new base-image version or changed component. "Not building at all" → the pipeline-level entries under Common errors.

## 2. Localize with get-image

```bash
aws imagebuilder get-image --image-build-version-arn ${build_arn} --region ${region} \
  --query "image.{state:state,name:name,type:type,loggingConfiguration:loggingConfiguration}"
```

`state.reason` is a diagnosis - AMI and container builds alike (workflow failures arrive wrapped as `Workflow Execution ID: '<wf-id>' failed with reason: ...`). The same detail arrives structured in `state.failureContext`: the stage (`imageStatus`), the failed step, and a `componentFailure` (`componentArn`, `phaseName`, `stepName`, `action`, `errorMessage`) or `distributionFailure` (`errorMessage`, per-Region `regionFailures`) block. **`failureContext` needs AWS CLI >= 2.36.45 or an equally recent SDK - older clients silently drop the field; the `state.reason` text comes through on every version.** Match the reason against the map; when the failing step is named, the logs hold the *why*.

| `state.reason` shape | Where to go |
|---|---|
| `Component '<arn>' failed in the '<phase>' phase at step '<step>' (<action>): <error>. See the component log in CloudWatch (or console.log on the instance) for the step's output.` | Component and step are named - read that step's output in the logs below. |
| `The command this step sent to the instance failed (ssm:ListCommandInvocations: Failed, command <uuid>) in workflow step <name>` - generic, no `componentFailure` | Usually a component that **rebooted outside the 194/3010 protocol** (no AWSTOE summary survives). An optional `StatusDetails: Undeliverable` inside the parenthetical - or the invocation ending `TimedOut` with `StatusDetails: DeliveryTimedOut` (its own terminal status, never inside the `Failed` form) = SSM couldn't deliver the command - instance/connectivity, not the component. |
| `The SSM Agent on the instance didn't come online within <elapsed>, so the step timed out (...)` | No SSM path; the reason appends a diagnosis sentence - branch on it (SSM entry under Common errors). |
| Other `... within <elapsed>, so the step timed out (<api>: didn't reach <states> after <N> checks, ...)`, or `Image timed out during state '<STAGE>' (exceeded the time limit for the <phase> phase). Workflow '<arn>' step '<step>' was in progress.` | Self-describing - the named step hung; read its logs (Windows: see the hung-build entry first). |
| A full service error (e.g. IAM AccessDenied) during distribution/integration | Post-build failures (distribution, integration) carry the real error in the reason, plus `failureContext.distributionFailure.regionFailures` per Region - and leave the output AMI in place despite FAILED. |

## 3. Read the failing step's output

Drill-down: `list-workflow-step-executions` (keyed by `workflowExecutionId`) names the FAILED step. Read its `outputs` field - not `message`, which stays null - JSON carrying the error message, AWSTOE's summary, and the `runCommandId`. The failing command's stderr is deliberately not vended through the API - it's in the CloudWatch stream (the closing TOE failure block repeats it). `attemptNumber`/`maxAttempts` show step retries (same CLI floor as `failureContext` - older clients drop them). Repeated `waiting <n> seconds before the next retry` log lines are a retry policy at work, not a hang.

```bash
aws logs tail "/aws/imagebuilder/${image_name}" --log-stream-names "${image_version}/${build_version}" --since <covers image.dateCreated, e.g. 2d> --region ${region}
```

The log group is named after the **image name** from the get-image output, with spaces replaced by hyphens (matches the recipe name for pipeline builds; don't derive it from the build ARN - the ARN lowercases the name, the log group preserves case). If get-image shows `loggingConfiguration.logGroupName`, use that group instead. Each build writes to a stream named `<image version>/<build version>` (e.g. `1.0.0/1`) - the two segments that end the build ARN. Pipeline-level events: `/aws/imagebuilder/pipeline/${pipeline_name}`, date-named streams (`YYYY/MM/DD`).

- Start at the tail: the closing failure block (`TOE has completed execution with failure`) lists Document/Phase/Step/Action/ErrorMessage **and the step's stderr** - often no scrolling needed.
- For command steps (`ExecuteBash`/`ExecutePowerShell`/`ExecuteBinary`), searching `ExitCode` jumps to the failed command. **`ExitCode 126`** ("cannot execute") is usually an architecture mismatch - fix the component's download URLs or the parent image/instance types so all three agree.
- The logs name the SSM RunCommand invocations behind each stage (`command id: <uuid>`; also in the failed step's `outputs.runCommandId`) - `aws ssm get-command-invocation` is a second view when the stream cuts off.
- Container specifics: test components run in a fresh container on the same build instance, so correlate by workflow step, not instance. SSM truncates command output; the AWSTOE logs are the full record (`outputs` carries the summary, not stderr).

If S3 logging was configured, the bucket holds the on-instance AWSTOE logs - more granular than the CloudWatch stream. Both destinations carry everything build commands print, which is why secrets are fetched at run time, never embedded in components ([creating-images.md](creating-images.md) step 4) - and why log contents are redacted before quoting (SKILL.md, security posture).

## 4. Fix, then rebuild

Every fix is a change - it goes through SKILL.md's Consent loop, and a new build is billed. For a component fix, re-create the component and confirm the recipe's reference picks up the new build version (creating-images.md steps 4-5 - the shared-consumer note there applies) before starting the new build. `retry-image` resumes test- and distribution-stage failures in place (AMI builds only - container builds always need a new build); integration-stage failures and anything earlier need a new build. Root cause still unclear: keep the instance alive (Live debugging below) and inspect directly.

## Live debugging on the build instance

By default Image Builder terminates the build instance on failure, so logs are all you get. To keep the instance for Session Manager inspection, use a throwaway copy of the infrastructure configuration - it never mutates a configuration other pipelines may share:

```bash
aws imagebuilder create-infrastructure-configuration \
  --name ${name}-debug \
  --instance-profile-name ${instance_profile_name} \
  --instance-metadata-options httpTokens=required \
  --no-terminate-instance-on-failure --region ${region}
# copy the other fields (instance types, subnet, security groups, logging, ...)
# from the real configuration's get output, then run a one-off build against it:
aws imagebuilder create-image --image-recipe-arn ${recipe_arn} \
  --infrastructure-configuration-arn ${debug_infra_arn} --region ${region}
```

Update the real configuration in place only when the user asks for that: check whether other pipelines reference it first, and re-pass every field `get` returned that `update` accepts - including `keyPair`, `snsTopicArn`, `resourceTags`, `placement`, and `description` - or they are dropped (full replacement, update guardrail in SKILL.md); revert with the same full call and `--terminate-instance-on-failure` as part of this task, not a follow-up.

Find the kept instance via the launch step's `outputs.instanceId` in `list-workflow-step-executions` (`LaunchBuildInstance`, or `LaunchTestInstance` for a test-stage failure - the failed step's own `outputs` carry only the error, AWSTOE's summary, and `runCommandId`). Instance charges apply until you terminate it, and it keeps vending the build role's credentials via IMDS - terminate it as soon as inspection is done and delete the `-debug` configuration with it.

## Common errors

**Create-call errors (before any build):**

- **`You are not authorized to use the provided image` on `create-image-recipe`**: the CALLING role needs `ec2:DescribeImages`. The sibling `ResourceNotFoundException` (`The following required resource 'Image' cannot be found: '<ami-id>'`) means the AMI doesn't exist or isn't shared with the account - EC2 reports both identically.
- **"The provided instance profile does not exist"** right after creating the role: IAM propagation. Wait 10-15 seconds and retry.
- **Other `InvalidParameterValueException`s**: the message names the offending parameter and its constraint - fix exactly what it names.

**Launch and SSM:**

- **`Image Builder could not find AMI 'ami-...' - it may have been deleted or unshared.`** (re-runs keep failing the same way): the recipe is pinned to a hardcoded AMI ID that's gone. Repoint the parent image at an `ssm:` parameter or an Image Builder image ARN with `x.x.x` ([creating-images.md](creating-images.md) step 2).
- **SSM unreachable** (`The SSM Agent on the instance didn't come online ...`): branch on the appended diagnosis sentence. `has no instance profile attached` → attach the build role's profile (creating-images.md step 3). `never registered with Systems Manager` → a private subnet missing VPC endpoints (creating-images.md step 6), the role lacks `AmazonSSMManagedInstanceCore`, or the build role's trust policy doesn't match the account (a literal `${account_id}` in `aws:SourceAccount` - creating-images.md step 3). (A missing default VPC fails earlier, at launch, with `VPCIdNotSpecified` - pass `--subnet-id`/`--security-group-ids`.) `stopped or was terminated` → find what killed the instance. `lost connectivity after registering` → on the build instance, check what the components changed mid-run; on the TEST instance, check what the build baked into the AMI - the test launches from it.
- **AccessDenied naming an SSM default-host-management principal, not the build role**: the instance profile wasn't attached (or hadn't propagated) at launch, so the instance came up under the account's shared SSM role. Verify or recreate the instance-profile association and start a new build - NEVER grant Image Builder permissions to the shared SSM role.
- **`InsufficientInstanceCapacity`**: Image Builder already retries the configured type list (`Image Builder tried the configured instance types <n> times before failing.`) - widen to 2-3 types matching the architecture, or remove `instanceTypes` so the service chooses from available compatible types.
- **macOS build never launches an instance**: no Mac dedicated host capacity, missing Dedicated Host placement (tenancy `host` plus a host target), or host family vs architecture mismatch - the launch error is in the reason.

**Build stage:**

- **`GetComponent` failure in the logs**: the appended remediation names the cause - missing `imagebuilder:GetComponent` on the instance profile role (attach `EC2InstanceProfileForImageBuilder`), missing `kms:Decrypt` on the component's KMS key, or `No response was received from the EC2 Image Builder service endpoint.` (+ raw `dial tcp` error) - usually a missing imagebuilder VPC endpoint.
- **`Unable to bootstrap TOE after 3 attempts (last attempt exit code <n>)`**: the log names the download failure first (HTTP status or curl exit code). Two common causes - the instance can't fetch the AWSTOE bootstrap from the regional `ec2imagebuilder-toe-${region}-prod` S3 bucket (S3 endpoint policy), or a hardened (CIS/STIG) base image mounts `/tmp` `noexec`; set the recipe's `workingDirectory` somewhere executable.
- **Mid-run reboot killed the build** (generic command-failed reason, a step restarting in the logs): a component rebooted outside the 194/3010 protocol - use the exit codes or the Reboot action module ([other-image-types.md](other-image-types.md) has Windows specifics). Managed Windows OS-update double-reboots self-heal via automatic retry, so a build that still dies mid-reboot points at a custom component.
- **`aws-cli-version-2-linux` component fails during install**: the base image likely ships the AWS CLI already (AL2023 does) and the copies collide - remove the redundant component.
- **A prebuilt binary fails with `error while loading shared libraries: <lib>.so`**: minimal bases (AL2023 included) ship without libraries desktop distros carry - `ldd` the binary and install the missing package in the component (e.g. Node.js on arm64 AL2023 needs `dnf install -y libatomic`).
- **Windows build looks hung**: `update-windows` and Sysprep legitimately run long - check the log group is still progressing before declaring it stuck. A `Windows Update installation failed` reason means exactly what it says next: the real Windows Update error is in the component log.

**Test and scan:**

- **Build stage succeeds but TEST fails at LaunchInstance or times out**: the build broke the output AMI's connectivity - commonly networking or hardening changes that block the SSM agent on the fresh test instance. Compare component changes against the SSM requirements above.
- **`inspector-test-linux`/`-windows` fails with Inspector `CreateResourceGroup` AccessDenied**: that component targets the retired Inspector Classic - remove it; use native scanning (creating-images.md step 7). Native scan failures append their own remediation text - use it as the diagnosis; changes go through SKILL.md's Consent loop.
- **Image FAILED at the scan gate (`scanResultCondition`)**: the gate did its job - pull the findings (`aws ec2 get-image-findings --image-id ${ami_id}`), fix, rebuild. Loosening `maximumSeverityLabel`/`fixAvailable` or removing the condition is the user's security decision, never a fix you apply.
- **Build paused at a `WaitForAction` step**: that's an approval gate, not a hang - report what it's waiting on (`list-waiting-workflow-steps`); RESUME is never a fix ([custom-workflows.md](custom-workflows.md)).

**Distribution and integration:**

- **Image FAILED after build and tests succeeded, `ssm:PutParameter` AccessDenied in the reason**: the service-linked role can only write parameters under `/imagebuilder/`. Fixes in [distribution-options.md](distribution-options.md).
- **Container build FAILED after components succeeded, ECR AccessDenied/`denied` in logs**: the build role is missing `EC2InstanceProfileForImageBuilderECRContainerBuilds`, or the target ECR repository doesn't exist in that Region ([other-image-types.md](other-image-types.md)).
- **Cross-account distribution AccessDenied / `Snapshots encrypted with the AWS Managed CMK can't be shared`**: role and key fixes in [distribution-options.md](distribution-options.md), Cross-account sharing and encryption.

**Pipeline-level:**

- **Pipeline ENABLED but scheduled dependency-update runs never happen**: compare `dateLastRun`/`dateNextRun` from `get-image-pipeline` against the cron, then check the recipe's references are update-detectable (creating-images.md step 7b). A never-built pipeline's first tick also skips when nothing changed since creation - expected, not a failure.
- **Scheduled pipeline silently stopped building**: pipelines auto-disable after consecutive failed scheduled builds (5 if unset; `autoDisablePolicy` sets it - manual runs don't count, any success or pipeline update resets the counter). Check `get-image-pipeline` for `status: DISABLED`, fix the failure, re-enable with `update-image-pipeline` (full replacement - update guardrail in SKILL.md).
- **Stuck or unwanted in-flight build**: `aws imagebuilder cancel-image-creation --image-build-version-arn ${build_arn}`.

## A note on baked-AMI oddities

If an instance launched from the output AMI "behaves oddly" (SSM agent missing, SSH host keys regenerated, machine-id reset): that's Image Builder's post-build cleanup, which sanitizes the image before snapshotting. The SSM agent uninstall is controlled by `systemsManagerAgent.uninstallAfterBuild` in the recipe.
