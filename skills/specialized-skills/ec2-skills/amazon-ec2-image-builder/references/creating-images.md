# Creating images and pipelines

Contents: [Parameters](#1-gather-parameters-once) · [Base image](#2-resolve-the-base-image) · [Present the plan](#present-the-plan-before-step-3) · [Build role](#3-create-the-build-role) · [Components](#4-choose-components) · [Recipe](#5-create-the-image-recipe) · [Infrastructure](#6-create-the-infrastructure-configuration) · [Distribution](#6b-create-the-distribution-configuration-optional) · [Build options](#7-build-options-image-tests-and-scanning) · [One-off build](#7a-one-off-build) · [Pipeline](#7b-recurring-pipeline) · [Verify](#8-verify) · [Patterns](#9-patterns-golden-ami-patching-and-pipeline-chaining) · [Finding resources](#finding-resources-by-name)

## 1. Gather parameters once

Ask for everything you need in one message, and only for what the request doesn't answer and SKILL.md doesn't default. (Commands use `${var}` placeholders - substitute actual values, including inside quoted JSON; `${account_id}` comes from `aws sts get-caller-identity --query Account --output text`.)

When the plan depends on newer API fields (such as the scanning options) and runs a local CLI, pre-flight it: run `which -a aws` (several installs can coexist - the first on PATH wins) and confirm the operation's `help` shows the field. `--cli-input-json` is not a bypass (it validates against the same local model). If a newer install exists, name its path in the plan and call it by absolute path; otherwise tell the user - don't upgrade or re-order PATH unasked.

- **region** (required)
- **architecture**: x86_64 or arm64 (default x86_64) - drives the base image, component compatibility, and instance types together
- **software to install** (their own, plus anything an Amazon-managed component covers)
- **one-off or recurring** (SKILL.md decision table); if recurring, the rebuild cadence
- **distribution needs**: same Region only (default), other Regions, launch template to update, SSM parameter to publish ([distribution-options.md](distribution-options.md))
- Everything else (names, instance types, networking, log bucket) is overridable when the user asks - otherwise take the defaults below.

## 2. Resolve the base image

Default to Amazon Linux 2023 via the Amazon-managed Image Builder image, with the `x.x.x` wildcard so the recipe always tracks the latest version (this is also how scheduled rebuilds detect base-image updates - step 7b):

```
arn:aws:imagebuilder:${region}:aws:image/amazon-linux-2023-x86/x.x.x
arn:aws:imagebuilder:${region}:aws:image/amazon-linux-2023-arm64/x.x.x
```

Browse the Amazon-managed catalog with `aws imagebuilder list-images --owner Amazon --region ${region}`; if a create call rejects one of the AL2023 ARNs above, confirm the image name there. A public SSM parameter also works as the parent (e.g. `ssm:/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64`, resolved at build time) - it's the fallback when no Amazon-managed image covers the OS. A specific AMI ID is a last resort for one-off builds only - it never picks up new releases, so it's wrong for recurring pipelines.

Valid `--parent-image` forms (the API's term for the base image): an Image Builder image ARN, an `ssm:` parameter reference (name or ARN), an AMI ID, or a Marketplace product ID - an EC2-style `arn:aws:ec2:...:image/...` ARN is rejected.

Outside the commercial partition, substitute the partition in every example ARN (`aws-us-gov`, `aws-cn`).

## Present the plan (before step 3)

Step 3 is the first create call - stop here for the go-ahead (SKILL.md, Consent). The plan names:

- **Resources**, with names: build role and instance profile, components, recipe, infrastructure and distribution configurations, pipeline; ECR repository for container builds; for macOS, the Dedicated Host allocation (minimum-allocation billing).
- **Image**: base image and architecture, instance types, IMDSv2, root-volume encryption (default EBS key, or a customer-managed key - required for cross-account sharing, step 5).
- **Components**: managed ones used, custom ones written; on AL2023 no CLI or `update-linux` component (step 4).
- **Tests and scanning** (step 7): tests on, or which tests are skipped; scanning off by default - if on, the scan type and whether it's a blocking gate.
- **Schedule** (7b): cadence, start condition and the alternative, slot, time zone.
- **Distribution** (6b): Regions, launch templates and SSM parameters written - flag any that live consumers read - and cross-account grant targets (`launchPermission` account IDs/organization ARNs, `targetAccountIds`) - the one plan field class that grants outside-account access.
- **Offered, not created**: customer-managed KMS keys for log groups, buckets, and SNS topics.
- **Build now or not** (7b): pipelines default to not starting one; a started build is billed.
- **CLI**: the newer install's absolute path, if the step 1 pre-flight picked one.

## 3. Create the build role

The build role (the IAM role on the build instance's instance profile) needs exactly two managed policies for AMI builds. Don't confuse it with the optional `executionRole`, the role Image Builder itself assumes to run the build's workflows - needed only for custom workflows ([custom-workflows.md](custom-workflows.md)), SSM parameters outside `/imagebuilder/` ([distribution-options.md](distribution-options.md)), a CloudWatch log group outside `/aws/imagebuilder/`, or an `ssm:` parent the service can't read at schedule time (7b).

```bash
aws iam create-role --role-name ${name}-role --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole","Condition":{"StringEquals":{"aws:SourceAccount":"${account_id}"}}}]}'
aws iam attach-role-policy --role-name ${name}-role --policy-arn arn:aws:iam::aws:policy/EC2InstanceProfileForImageBuilder
aws iam attach-role-policy --role-name ${name}-role --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam create-instance-profile --instance-profile-name ${name}-role
aws iam add-role-to-instance-profile --instance-profile-name ${name}-role --role-name ${name}-role
# Only with S3 build logging (step 6) - without it the build fails AccessDenied at ApplyBuildComponents (AWSTOE errors creating the S3 log folder before any component runs):
aws iam put-role-policy --role-name ${name}-role --policy-name s3-build-logs \
  --policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"s3:PutObject","Resource":"arn:aws:s3:::${log_bucket}/imagebuilder/*"}]}'
```

- The `aws:SourceAccount` condition is confused-deputy protection - EC2 denies credential vending when it doesn't match.
- On `EntityAlreadyExists`, attach nothing to that role unless this session created it - pick another name.
- Substitute `${account_id}` in the text - single quotes block shell expansion, and a literal `${account_id}` in `aws:SourceAccount` still creates the role successfully; the build then hangs at the SSM-agent wait with nothing pointing back at the role.
- Do NOT attach `EC2InstanceProfileForImageBuilderECRContainerBuilds` - container builds only; unnecessary ECR access otherwise.
- Wait 10-15 seconds after creating the instance profile before using it (IAM is eventually consistent).
- If the log bucket uses SSE-KMS with a customer-managed key, the logging policy above also needs `kms:GenerateDataKey` and `kms:Decrypt` on the key (log files of 5 MiB or more upload multipart, which requires `kms:Decrypt`) - without them the S3 write is denied and the build fails the same way.

## 4. Choose components

**Check Amazon-managed components first**: `aws imagebuilder list-components --owner Amazon --region ${region}`. The registry covers common needs - `update-linux` (OS patching), `aws-cli-version-2-linux`, `amazon-cloudwatch-agent-linux`, `stig-build-linux` hardening, language runtimes, and more (confirm current names in the output). Reference them by ARN; the `x.x.x` wildcard version is valid in recipes and tracks the latest version. `update-linux` patches yum/apt/zypper distros (Ubuntu and SUSE covered - SUSE works even though the AWSTOE UpdateOS documentation lists only yum and apt-get) but not AL2023 - there it exits green without updating anything, so skip it; AL2023 patches via base-image refreshes (step 9) and ships AWS CLI v2 preinstalled, so skip a CLI component there too. Keep OS updates in that component, not in application components.

Write a custom component only for the user's own software:

```bash
aws imagebuilder create-component --name ${name} --semantic-version 1.0.0 --platform Linux --data '<yaml>' --region ${region}
```

- Pass the YAML via `--data` (inline or `file://`); `--uri` requires a prior S3 upload. `--dry-run` validates without creating (success = `DryRunOperationException` - SKILL.md, Common mistakes; an invalid document returns the real validation error). Minimal component document:

```yaml
name: ${component_name}
description: Installs ${software}
schemaVersion: 1.0
phases:
  - name: build
    steps:
      - name: Install
        action: ExecuteBash
        inputs:
          commands:
            - <install commands>
  - name: validate
    steps:
      - name: Verify
        action: ExecuteBash
        inputs:
          commands:
            - <a command that fails if the install is broken>
```

- Make download URLs and binaries match the target architecture.
- Never put secrets in component YAML or echo them in commands: documents are retrievable via `get-component`, and every command's output streams to the logs. Fetch secrets at run time from Secrets Manager or SSM Parameter Store (SecureString). (Plain-String parameters and SecureStrings under the default `aws/ssm` key are already readable under the step-3 policies - `AmazonSSMManagedInstanceCore` grants `ssm:GetParameter` on `*` and the `aws/ssm` key policy lets any principal in the account decrypt through SSM. Secrets Manager needs an inline grant on exactly that secret; a SecureString under a customer-managed key needs `kms:Decrypt` on that key.)
- To reboot mid-build, use the exit-194 protocol with a marker-file guard (SKILL.md guardrail), or AWSTOE's `Reboot` action, which resumes at the next step and needs no marker file. The Amazon-managed `update-linux` component does NOT reboot - if a later component needs the updated kernel running (kernel modules, DKMS, `uname -r` checks), add a `Reboot` step after it.
- Versioning: same name+version errors on identical content and silently mints a new build version (`/1.0.0/2`) on changed content. A recipe referencing `.../my-component/1.0.0` (no build suffix) resolves to the latest build version at each build; bump the semantic version for a new pinnable version. A same-version re-create also lands on every other recipe referencing that version line at its next build - shared consumers pick up the change silently. Never delete a component to "fix" this.
- Capture `latestVersionReferences` for the recipe and `componentBuildVersionArn` for teardown.
- Image tests (the component `test` phase) are a build option - step 7.
- For the full component document schema (action modules beyond ExecuteBash, step chaining, test phases), see the [AWSTOE component documentation](https://docs.aws.amazon.com/imagebuilder/latest/userguide/toe-use-documents.html).

## 5. Create the image recipe

```bash
aws imagebuilder create-image-recipe --name ${name}-recipe --semantic-version 1.0.0 \
  --parent-image "${parent_image}" \
  --components "componentArn=${component_arn_1}" "componentArn=${component_arn_2}" \
  --block-device-mappings '[{"deviceName":"/dev/xvda","ebs":{"encrypted":true,"deleteOnTermination":true}}]' \
  --region ${region}
```

- Reference the user's own components by their version ARN (`.../1.0.0`, or the wildcard from `latestVersionReferences`) so a fixed component's new build version flows into the next build - pinning the `/1.0.0/1` build-version ARN means a component fix needs a new recipe version too.
- Include at least one component with a `build` phase. A recipe whose components are test-only (e.g. just `simple-boot-test-linux`) is accepted, but the build phase is skipped: the image completes in minutes and its `outputResources` AMI is the parent AMI itself - nothing new is baked.
- The example encrypts the root volume with the account's default EBS key; add `"kmsKeyId":"${kms_key_arn}"` for a customer-managed key (required for cross-account sharing - the default EBS key can't be shared). Block device mappings also set root volume size and type.
- `/dev/xvda` is AL2023's root device name. For any other parent, use that image's actual root device (`aws ec2 describe-images --image-ids ${ami_id} --query "Images[0].RootDeviceName"`; Ubuntu and Windows use `/dev/sda1`) - a mapping naming a non-root device adds an extra volume instead of configuring the root, so the encryption and size settings silently don't apply.
- Recipes are immutable - to pick up changed components or settings, create a new recipe version: an explicit next version (`1.0.1`) or a wildcard patch (`1.0.x` auto-assigns the next patch). A pipeline referencing the recipe with the `x.x.x` wildcard builds from the latest recipe version automatically; one pinned to a specific version needs repointing (7b, Changing the pipeline later).

## 6. Create the infrastructure configuration

```bash
aws imagebuilder create-infrastructure-configuration --name ${name}-infra \
  --instance-profile-name ${name}-role \
  --instance-metadata-options httpTokens=required \
  --region ${region}
```

Add `--logging "s3Logs={s3BucketName=${log_bucket},s3KeyPrefix=imagebuilder}"` only when the user wants the on-instance AWSTOE logs in an S3 bucket they own - more granular than the CloudWatch stream (on by default regardless); useful for audits and deep debugging.

- Leave `--instance-types` off - Image Builder selects compatible types from the recipe's architecture (an arm64 recipe gets an arm64 type). When the build needs specific hardware or the user asks, pass **two or more** matching types (discover with `aws ec2 describe-instance-types --filters Name=current-generation,Values=true Name=processor-info.supported-architecture,Values=${architecture}`) so Image Builder can pick by availability.
- `httpTokens=required` enforces IMDSv2 on build instances (AWS security best practice).
- S3 logging requires the step-3 grants. Logs hold every command's full output - use Block Public Access, SSE-KMS, a TLS-only bucket policy (deny `aws:SecureTransport: false`), and server access logging where audits demand.
- For the CloudWatch log group, a customer-managed key is recommended for the same reason: pre-create the group (`/aws/imagebuilder/${name}-recipe`) and `aws logs associate-kms-key` before the first build. The key policy must grant `logs.${region}.amazonaws.com` use of the key, scoped with the `kms:EncryptionContext:aws:logs:arn` condition (exact statement in the CloudWatch Logs encryption documentation).
- The build instance must reach Systems Manager. A default VPC works out of the box; otherwise pass `--subnet-id`/`--security-group-ids` for a subnet with an SSM route. Preferred production setup: a private subnet with VPC endpoints (ssm, ssmmessages, ec2messages, imagebuilder, logs, plus S3) - no internet path needed for Image Builder itself (a NAT gateway or public IP also works); components that download from the internet still need a NAT or public path. No inbound security-group rules needed - outbound HTTPS (443) suffices.
- Optional `--sns-topic-arn` for build-completion notifications: encrypt the topic (customer-managed key preferred, `alias/aws/sns` minimum) with a restricted policy and verified subscribers (`aws sns list-subscriptions-by-topic`). With a customer-managed key, grant the role that publishes the notification - the service-linked role, or the workflow `executionRole` when one is set - `kms:Decrypt`, `kms:GenerateDataKey`, and `kms:GenerateDataKeyWithoutPlaintext` in the key policy, or publishes fail silently.
- `--terminate-instance-on-failure` defaults to true (see [troubleshooting.md](troubleshooting.md) for when to set false).

## 6b. Create the distribution configuration (optional)

Default: none - the AMI stays in the build Region. When the user needs launch template updates, an SSM parameter, or other Regions or accounts, create it per [distribution-options.md](distribution-options.md) and capture `${dist_arn}` for 7a/7b.

## 7. Build options: image tests and scanning

These apply to both 7a and 7b.

**Image tests.** Give a component a `test` phase: it runs in the TEST stage on a fresh instance from the new AMI, and the image only distributes if tests pass (managed test components exist, e.g. `reboot-test-linux`). Skip with `--image-tests-configuration imageTestsEnabled=false` when the user prioritizes speed - name the skipped tests in the plan.

**Vulnerability scanning** (optional): `--image-scanning-configuration` with `imageScanningEnabled=true` and one scan type in `imageScanningTypes` (newer fields - the step 1 pre-flight applies). Amazon Inspector (a paid service) does the scanning either way, and a scan covers only the build-Region image - distributed copies are never scanned. Scanning requires image tests enabled - combining it with `imageTestsEnabled=false` is rejected - and `ON_DEMAND_AMI_CVE` is AMI-only (container builds use `ecrConfiguration` instead).

- `ON_DEMAND_AMI_CVE` - **preferred for AMI builds**: Inspector scans the output AMI itself; no prior Inspector activation needed. Findings surface on the EC2 side - the EC2 console's scan results for the AMI, or `aws ec2 get-image-findings --image-id ${ami_id}` (paginated; newer field, step 1) - not the Inspector or Image Builder findings APIs. Add `scanResultCondition` inside `--image-scanning-configuration` to make the scan a gate (ON_DEMAND only): the test phase waits for the scan and fails the image when findings exceed `maximumSeverityLabel` (`INFORMATIONAL`/`LOW`/`MEDIUM`/`HIGH`). By default only findings with a fix available count (set `fixAvailable=false` to include findings without one), and a counted CRITICAL always fails. An image the gate fails never distributes. Only the gate fails on findings; a scan that can't start fails the image either way (`StartAmiScan`).
- `TEST_INSTANCE_CVE` (the default when `imageScanningTypes` is omitted) - Inspector scans the test instance; the scan never fails the build. Requires Inspector activated for EC2 in the build Region - a billed, Region-wide change covering every EC2 instance there (check `aws inspector2 batch-get-account-status --region ${region}`); that's the user's decision, not a setup step to auto-fulfill (prefer `ON_DEMAND_AMI_CVE`). Findings via `aws imagebuilder list-image-scan-findings` - always filter (`imageBuildVersionArn` or `imagePipelineArn`); unfiltered calls page through every finding in the account.

## 7a. One-off build

No pipeline needed:

```bash
aws imagebuilder create-image --image-recipe-arn ${recipe_arn} \
  --infrastructure-configuration-arn ${infra_arn} \
  --region ${region}
```

Add `--distribution-configuration-arn ${dist_arn}` if distribution was configured in 6b. This is `aws imagebuilder create-image`, not `aws ec2 create-image` (which snapshots a running instance). Capture `imageBuildVersionArn` from the response.

## 7b. Recurring pipeline

**Pick the start condition first.** Pipelines only run at their cron times - a dependency update never starts a build by itself. The start condition decides what happens at each tick:

- `EXPRESSION_MATCH_ONLY` - the default for a bare cadence from the user ("weekly", "nightly"): runs the build on every cron tick, a guaranteed cadence regardless of updates. Note the alternative in the plan.
- `EXPRESSION_MATCH_AND_DEPENDENCY_UPDATES_AVAILABLE` - the golden-AMI variant (and the API default when `pipelineExecutionStartCondition` is omitted), for tracking the user described in those terms ("when a new base image ships"): runs the scheduled build only if a dependency updated since the last scheduled build (manual runs don't count; before the first, since pipeline creation), and skips it otherwise.
  - Counts as an update: a new version behind an `x.x.x` wildcard reference (the default managed parent image and components), or a changed `ssm:` parent-image value - provided Image Builder can read the parameter at schedule time (public `/aws/service/*` parameters and the account's `/imagebuilder/` parameters by default; other names need an execution role on the pipeline that can read it).
  - Never counts: a recipe pinned to an AMI ID or to full component build versions, an `ssm:` parameter the pipeline can't read, or repo-side package updates - such references never register an update, and a pipeline whose references are all of these never runs under this condition.

**Pick the slot.** `${cron_expression}` is a 6-field EventBridge-style cron in a `cron(...)` wrapper, evaluated in UTC unless the schedule's `timezone` (an IANA name) is set - set it when the user gives a local time. Pick the slot per the schedule default in SKILL.md (a varied off-peak day and hour, not a common example slot).

```bash
aws imagebuilder create-image-pipeline --name ${name} \
  --image-recipe-arn ${recipe_arn} \
  --infrastructure-configuration-arn ${infra_arn} \
  --schedule 'scheduleExpression="${cron_expression}",pipelineExecutionStartCondition=${start_condition}' \
  --status ENABLED --region ${region}
```

Add `--distribution-configuration-arn ${dist_arn}` if distribution was configured in 6b - `start-image-pipeline-execution` below doesn't take the flag.

**Starting a build.** Default: don't start one - tell the user the command below and when the pipeline will first fire (step 8). Start one now only when the user asked for an image (not just a pipeline), or granted autonomy and you need a verified end-to-end result - and say a billed build is starting before you start it. The grant covers one verification build: if it fails, fix and rebuild at most twice, then stop and report. If the distribution writes to an existing launch template or SSM parameter, verify with a one-off `create-image` without `--distribution-configuration-arn` (or ask first) - a verification run never distributes to live consumers.

```bash
aws imagebuilder start-image-pipeline-execution --image-pipeline-arn ${pipeline_arn} --region ${region}
```

Capture `${pipeline_arn}` from the create response; `start-image-pipeline-execution` returns `imageBuildVersionArn` - the build ARN for step 8.

**Changing the pipeline later.** `update-image-pipeline` follows the update guardrail (SKILL.md): get, modify, re-send everything. Pipeline-specific stakes beyond the guardrail's two edges: omitting `--schedule` makes the pipeline manual, and omitting `--execution-role` reverts the pipeline to the service-linked role. (The call also re-requires the recipe and infrastructure-configuration ARNs - a schedule-only call fails validation - but don't lean on that as a safety net.) Scheduled pipelines auto-disable after consecutive failed scheduled builds (see [troubleshooting.md](troubleshooting.md)).

## 8. Verify

```bash
aws imagebuilder get-image --image-build-version-arn ${build_arn} --region ${region}
```

Pipeline only (no build started): `get-image-pipeline` - confirm `status: ENABLED` and report `dateNextRun` as the first fire time (under the dependency-updates condition, that tick builds only if something changed). For a started build: confirm `image.state.status` is an in-flight state: `PENDING`, `CREATING`, `BUILDING`, `TESTING`, `DISTRIBUTING`, or `INTEGRATING`. Do not wait for completion (builds typically take 15-45 minutes); give the user this command to check later - the output AMI appears under `image.outputResources.amis` at `AVAILABLE`. When you must wait (an end-to-end verification, or the user needs the AMI now), use `aws imagebuilder wait image-available` on the full build-version ARN (wildcard ARNs only resolve already-available images; exits non-zero on `FAILED`/`CANCELLED`). To narrate progress, or on a client without `wait`, poll this command and report each state change (BUILDING → TESTING → DISTRIBUTING → AVAILABLE) - don't sit silent through the bake. If `FAILED`, go to [troubleshooting.md](troubleshooting.md).

## 9. Patterns: golden-AMI patching and pipeline chaining

**Automatic OS patching.** Combine the 7b schedule with launch-template distribution ([distribution-options.md](distribution-options.md)) and patching runs itself: each new base-image release behind the wildcard parent is picked up at the next scheduled run, and new Auto Scaling launches come up on each new AMI; replacing instances already running takes an instance refresh (or natural churn) - the AMI swap alone doesn't touch them. That base-image refresh is the patching mechanism for AL2023 (step 4); for distros `update-linux` covers, add it to the recipe as well - on an `EXPRESSION_MATCH_ONLY` schedule (7b) - to pull security updates between base-image releases. Every scheduled rebuild leaves the previous AMI and snapshot behind - delete superseded ones when asked ([teardown.md](teardown.md), Partial cleanup); ongoing retention via Image Builder lifecycle policies isn't covered here (SKILL.md, Not covered).

**Pipeline chaining (golden-base → app image).** The downstream recipe uses the upstream pipeline's output image as its parent, with the `x.x.x` wildcard: copy the upstream image's `arn` from `get-image`/`list-images` and swap the version segment for `x.x.x` (the slug in it is the lowercased, hyphenated image name). Downstream pipelines with the dependency-updates start condition pick up each new upstream build at their next scheduled run. When consumers live outside Image Builder, publish to SSM instead - an `ssm:/imagebuilder/${name}/latest` parent also registers updates ([distribution-options.md](distribution-options.md)).

## Finding resources by name

Applies to every `list-*` call (images, components, recipes, pipelines, configurations):

- A `name` filter matches against the resource's **display name**, never the lowercased slug in its ARN. A non-wildcard value must match the full name exactly (a partial value is a silent empty list), and even exact display-name values are unreliable on Amazon-managed images - default to a wildcard, or skip the lookup with `get-image` (below).
- Wildcards: `values=value*` matches a prefix, `values=*value*` a substring (e.g. `--filters "name=name,values=*Linux 2023*"`). A bare `*` is rejected: `Unsupported wildcard form. Use 'value*' for prefix or '*value*' for substring matching.`
- To confirm one image exists, prefer `get-image` on its ARN over scanning list output - wildcard ARNs resolve: `aws imagebuilder get-image --image-build-version-arn arn:aws:imagebuilder:${region}:aws:image/amazon-linux-2023-x86/x.x.x`.
- Tag resources at create time for later discovery and cleanup: `--tags team=platform`. These tag only the Image Builder resource - the output AMIs and snapshots never inherit them (discovery lives in [teardown.md](teardown.md)); to tag the AMIs themselves, set `amiTags` on each Region entry when you configure distribution.
