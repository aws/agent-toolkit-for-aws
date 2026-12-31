# Install Patches

## Overview

Once a remediation plan has identified specific patches to install (typically from the `propose-patch-action` output), this skill installs them on a managed node. The target patches are written to a YAML install override list, uploaded to an S3 location the instance can read, and applied with `SendCommand` using the `AWS-RunPatchBaseline` document with `Operation: Install`. The command is submitted and its command ID reported; the result is checked later, when the customer asks, with `GetCommandInvocation`.

## Usage

Use this skill when:

- The customer has reviewed the remediation steps and decides to install patches that failed
- The customer wants to retry installation of specific failed patches

## Instructions

### Prerequisites

Before executing this skill, confirm the following with the customer:

- **Instance ID** — The target instance ID (e.g., `i-0a1b2c3d4e5f67890`, `mi-0123456789abcdef0`)
- **Region** — The region the instance lives in
- **Patches to install** — The list of patches to attempt installation (from `propose-patch-action` output)
- **S3 bucket** — An S3 bucket in this account that the instance can access, for storing the install override list. Check the instance ID and bucket name against the SKILL.md Input allow-lists. Recommend that the bucket has versioning on and that write access is limited to the operator role, because the node installs whatever the override list names
- **Confirmation** — Installation is a mutating operation; per the explicit-authorization rule in the SKILL.md Shared safety envelope, do not proceed until the customer has explicitly confirmed they want to install.

### Step 1: Generate the Install Override List

Create a YAML file listing the patches to install, at `<workdir>/install-override.yaml` in the private directory (SKILL.md Shared safety envelope, Local files). Check each `id` against the patch ID allow-list, and double-quote each value; include `title` only when it also matches that allow-list, because the field is optional. The `InstallOverrideList` format is a `patches:` list in which each entry has a required `id` field and an optional `title` field; although you can include additional fields, they are ignored during patch operations.

```yaml
patches:
  - id: "<patch-id-1>"
    title: "<patch-title-1>"
  - id: "<patch-id-2>"
    title: "<patch-title-2>"
```

For example, based on failed patches from the remediation plan (Linux `id` is `{name}.{architecture}`):

```yaml
patches:
  - id: "bash.x86_64"
    title: "bash.x86_64:0:4.4.19-14.el8"
  - id: "mock-pkg-disk-fail.noarch"
    title: "mock-pkg-disk-fail-0:0.2.0-1.distro.noarch"
```

### Step 2: Upload the Override List to S3

Upload the YAML file to a bucket the instance can read. In `SendCommand`, reference a file in a private bucket as `s3://<bucket>/<key>`, which the AWS-RunPatchBaseline documentation calls the Amazon S3 path-style URL. The node downloads an `s3://` URI with its instance role, so the role needs `s3:GetObject` on the key. The node fetches an `https://` URL without credentials, so use `https://` only for a publicly readable object.

Before the upload, confirm the bucket is in this account. Get the account ID, then check the bucket owner; `AccessDenied` here means the bucket is in another account or is not readable, so stop and tell the customer:

```bash
aws sts get-caller-identity --query Account --output text
```

```bash
aws s3api get-bucket-location \
  --bucket '<customer-provided-s3-bucket>' \
  --expected-bucket-owner '<account-id>'
```

Use a key that is unique to this run, with the UTC time, for example `patch-override-lists/<instance-id>-<YYYYMMDDTHHMMSSZ>-install-override.yaml`, and refuse to overwrite an existing object. Check that the key is free; only a `404` (Not Found) means it is free. If the object exists, pick a new timestamp. If the check returns anything else, such as `403`, stop and report it:

```bash
aws s3api head-object \
  --bucket '<customer-provided-s3-bucket>' \
  --key '<override-key>' \
  --expected-bucket-owner '<account-id>' \
  --region '<region>'
```

The owner check and the `head-object` key check are read-only and need no confirmation. The upload is an `s3:PutObject` call, so it is mutating: the customer's approval must cover the bucket, the target instances, the operation and the reboot option. A key you generate under the bucket and prefix the customer already approved needs no fresh approval; show the final key in your result. Otherwise show the customer the bucket and key and wait for an explicit yes before uploading. Upload the local file from Step 1 (`--body` takes a file path). `--if-none-match '*'` makes S3 reject the upload with `PreconditionFailed` if the key was created after the check; if an older AWS CLI rejects the option, rely on the `head-object` check:

```bash
aws s3api put-object \
  --bucket '<customer-provided-s3-bucket>' \
  --key '<override-key>' \
  --body '<workdir>/install-override.yaml' \
  --if-none-match '*' \
  --expected-bucket-owner '<account-id>' \
  --region '<region>'
```

S3 encrypts the object with the bucket's default encryption (SSE-S3 unless the bucket is set to SSE-KMS). Use SSE-KMS only when the customer provides a KMS key: add `--server-side-encryption aws:kms --ssekms-key-id '<customer-kms-key-arn>'`. The uploading caller then needs `kms:GenerateDataKey`, and the instance role `kms:Decrypt`, on that key.

### Step 3: Execute the Patch Installation

Run `SendCommand` with the `AWS-RunPatchBaseline` document and `Operation: Install`; with `InstallOverrideList` set, `AWS-RunPatchBaseline` attempts to install the approved and applicable updates that are missing from the managed node, restricted to the patches on the override list.

**Note:** after an Install, compliance shows no *Missing* updates, but individual patches can still be reported *Failed*.

Build the parameters with `jq` in the private directory, with the key used in Step 2 and the customer's reboot choice:

```bash
jq -n \
  --arg overrideList 's3://<customer-provided-s3-bucket>/<override-key>' \
  --arg rebootOption '<NoReboot or RebootIfNeeded, the customer choice>' \
  '{Operation: ["Install"], InstallOverrideList: [$overrideList], RebootOption: [$rebootOption]}' \
  > '<workdir>/install-parameters.json'
```

```bash
aws ssm send-command \
  --instance-ids '<customer-provided-instance-id>' \
  --document-name AWS-RunPatchBaseline \
  --parameters 'file://<workdir>/install-parameters.json' \
  --timeout-seconds 600 \
  --output-s3-bucket-name '<customer-provided-s3-bucket>' \
  --output-s3-key-prefix patch-install-results \
  --region '<region>'
```

The output bucket is the one checked in Step 2. To send the output to a different bucket, run the same owner check on it first. After the command is submitted, delete the private directory (`rm -rf '<workdir>'`).

SSM Agent writes the command output to the output bucket with the node's instance role, so the role needs `s3:PutObject` on `arn:<partition>:s3:::<customer-provided-s3-bucket>/patch-install-results/*`, `s3:GetEncryptionConfiguration` on `arn:<partition>:s3:::<customer-provided-s3-bucket>` ([instance permissions](https://docs.aws.amazon.com/systems-manager/latest/userguide/setup-instance-permissions.html)), and `kms:GenerateDataKey` on the bucket's KMS key if the bucket uses SSE-KMS. Without them the install still runs, but no output reaches S3.

**Reboot option.** `RebootOption` accepts `RebootIfNeeded` or `NoReboot`, and the AWS platform default is `RebootIfNeeded`. This skill defaults to `NoReboot` for safety; state explicitly that `NoReboot` differs from the AWS platform default (`RebootIfNeeded`) rather than presenting it as the AWS default. Ask the customer which option they prefer and use their choice in the `RebootOption` parameter above; if they state no preference, use `NoReboot`.

- **NoReboot** — Patches are installed but the node is not rebooted. Each installed patch is assigned the status `InstalledPendingReboot` and the managed node itself is marked Non-Compliant until a reboot occurs and a `Scan` is run (apply the "Patch compliance states" rule in SKILL.md). `NoReboot` only prevents OS-level restarts; service-level restarts can still occur.
- **RebootIfNeeded** — the node is rebooted whenever Patch Manager installed one or more patches (or finds a patch already in `InstalledPendingReboot`). Patch Manager does not evaluate whether a reboot is required by the patch; the system is rebooted even if the patch does not require one.

On Linux and macOS, the payload exits `194` to ask SSM Agent for a reboot ([Handling reboots when running commands](https://docs.aws.amazon.com/systems-manager/latest/userguide/send-commands-reboot.html)). The agent reboots the node and runs the step again, so `194` can appear on an interim attempt but is never the final code. After the reboot the step reports `0`, `1` if some packages failed, or `2` if the dependency check failed, and if the reboot keeps not happening it exits `3` after five attempts. Under `NoReboot` the payload requests no reboot, so a successful install returns `0`, a failed install returns `1`, the generic failure code, whatever the cause, and a pending reboot shows as patches in `InstalledPendingReboot`. The Windows step returns `3010` when a reboot is required to finish installing updates. Do not attribute a reboot to any other exit code.

### Step 4: Report Command Submission and Complete

After submitting the command, immediately report the following to the customer and **end the skill execution**:

- **Command ID** — from the `SendCommand` response
- **Status** — "Submitted / In Progress"
- **Expected duration** — Patch installation typically takes 2–10 minutes depending on the number of patches
- **How to check** — Inform the customer they can ask to check the result at any time, or check in the console at:
  `https://<region>.console.aws.amazon.com/systems-manager/run-command/<command-id>`

  S3 logs will be available at: `s3://<OutputS3BucketName>/<OutputS3KeyPrefix>/<command-id>/<instance-id>/`

**Installs are asynchronous.** After SendCommand, report the command ID and hand back to the customer to read results by whichever method they choose — GetCommandInvocation with the command ID, the command's S3 output (if an output bucket was set), or a later patch-compliance / DescribeInstancePatchStates check. Ask which they'd like (or let them specify) rather than polling in the same turn.

### Step 5: Check Results (when the customer asks)

When the customer asks for the installation result, call `GetCommandInvocation`:

```bash
aws ssm get-command-invocation \
  --command-id '<command-id-from-step-3>' \
  --instance-id '<customer-provided-instance-id>' \
  --region '<region>'
```

The `Status` field is one of exactly `Pending | InProgress | Delayed | Success | Cancelled | TimedOut | Failed | Cancelling`. Act on it as follows:

- **If `Pending`:** the command has not yet been sent to the node; wait and check again shortly, and do not resubmit.
- **If `InProgress`:** the command was sent to the node but has not reached a terminal state; the installation is still running. Suggest checking again in a few minutes.
- **If `Delayed`:** the system attempted to send the command but the target was not available (for example, a network issue or a stopped node); Systems Manager will retry, so verify node availability rather than resubmitting.
- **If `Success`:** this is a terminal state and the command ran successfully. Report that patch installation completed, list which patches were installed, and if `RebootOption` was `NoReboot` note that a reboot is still pending.
- **If `TimedOut`:** distinguish Delivery Timed Out (the command was not delivered to the node before the delivery timeout expired — check SSM connectivity and agent reachability) from Execution Timed Out (the command started but did not complete before the timeout expired). For Execution Timed Out, increase the `StepTimeoutSeconds` document parameter (1-36000 seconds; current document default 10800). `--timeout-seconds` only bounds how long Run Command waits for the command to start.
- **If `Cancelled`:** this is a terminal state; the command was terminated before it completed (this is not a timeout). Confirm whether the cancellation was intended before resubmitting.
- **If `Cancelling`:** this is a distinct status from the terminal `Cancelled`, indicating a cancellation is being processed; wait for it to settle to `Cancelled`, then act on that terminal status.
- **If `Failed`:** this is a terminal state; the command did not run successfully. This call omits `PluginName`, so its `ResponseCode` is the document-level value and can be `0` even though the command failed; do not report it as the exit code. The real exit code is on the failed step (`PatchLinux`, `PatchWindows` or `PatchMacOS`), and `get-patch-failures` reads it. Offer to retrieve the specific error logs for the failure rather than guessing the cause; if the customer accepts, return `next_route: get-patch-failures` (with the command ID and instance ID) to the dispatcher.

## Error Handling

| Scenario | Action |
|----------|--------|
| S3 upload fails (access denied) | Ask the customer to verify the S3 bucket permissions and the instance IAM role; see https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-policy-language-overview.html |
| Instance not reachable by SSM | Ask the customer to verify the SSM Agent is running and the instance has a proper IAM role; see https://docs.aws.amazon.com/systems-manager/latest/userguide/patch-manager-troubleshooting.html |
| Partial success (some patches installed, some failed) | Report which patches succeeded and which failed separately rather than reporting a blanket failure |
| Step error `Access denied to provided InstallOverrideList: <url>` | With an `https://` URL, the node fetched the file without credentials, so a private object returns access denied. Resend with `s3://<bucket>/<key>`. With an `s3://` URI, check that the instance role has `s3:GetObject` on the key, and `kms:Decrypt` if the object uses SSE-KMS |
| `InstallOverrideList` format error | Verify the YAML matches the `patches:` schema (required `id`, optional `title`) |
| Customer declines a reboot | Note that under `NoReboot` the installed patches are `InstalledPendingReboot` and the node stays Non-Compliant until a reboot and re-scan |

## Common Patterns

**Single patch retry:**

1. Generate an override list with the one patch
2. Confirm the bucket owner and upload it to a new, unique key
3. Execute with `Operation: Install` and the customer's chosen `RebootOption`
4. Report the command ID and stop; report success/failure later when asked

**Multiple patches from a remediation plan:**

1. Generate an override list with all patches from `propose-patch-action`
2. Upload it to S3
3. Execute the install
4. Report per-patch results when the customer asks, and suggest a reboot if patches are `InstalledPendingReboot`

## Common Mistakes

**Mistake 1**: Installing patches without customer confirmation.
**Fix**: Always get explicit confirmation before executing `SendCommand` with `Operation: Install`.

**Mistake 2**: Misstating the reboot behavior — presenting `NoReboot` as the AWS default, or claiming `RebootIfNeeded` reboots "only if a patch requires it."
**Fix**: The AWS platform default is `RebootIfNeeded`; label the skill's `NoReboot` default as diverging from it. `RebootIfNeeded` reboots whenever any patch was installed, regardless of whether the patch requires a reboot.

**Mistake 3**: Polling for the result in the same turn as the submission.
**Fix**: After submitting, report the command ID and end the skill. Do not sleep, wait, or call `GetCommandInvocation` until the customer asks.

**Mistake 4**: Collapsing `TimedOut` and `Cancelled` into one outcome.
**Fix**: `TimedOut` is a delivery or execution timeout (connectivity or a too-short timeout); `Cancelled` is a deliberate termination. They have different root causes and remediations.

**Mistake 5**: Attributing a pending reboot to an exit code.
**Fix**: On Linux and macOS, report a pending reboot from the `InstalledPendingReboot` patch state and the `RebootOption` used, because no final Linux or macOS exit code means "reboot pending". `194` is only an interim request that SSM Agent acts on, and on Windows `3010` means a reboot is required. Do not invent others.

## Security Considerations

Defer to the Shared safety envelope in SKILL.md for the generic IAM, least-privilege, encryption, and data-sensitivity guidance — do not restate it here. Operation-specific details:

- **IAM.** Minimum required permissions: `sts:GetCallerIdentity`, `s3:GetBucketLocation` (owner check), `s3:GetObject` and `s3:ListBucket` (so a free key returns `404` to `head-object`), `s3:PutObject` (to upload the override list), `ssm:SendCommand`, and `ssm:GetCommandInvocation` for API callers; the instance role needs `s3:GetObject` to read the override list and `kms:Decrypt` on the relevant KMS key if SSE-KMS is used, plus `s3:PutObject` on the output bucket prefix (`patch-install-results/*`) and `s3:GetEncryptionConfiguration` on the output bucket to write the command output, and `kms:GenerateDataKey` on the output bucket's KMS key if that bucket uses SSE-KMS.
- **Least privilege.** Scope to the specific S3 bucket ARN for the override list and specific instance IDs for `SendCommand`.
- **Data sensitivity.** Install override lists and command results reveal package names, versions, and patching strategy.
- **Encryption.** Use server-side encryption (SSE-KMS or SSE-S3) when uploading override lists to S3. For the bucket that holds the override list and the command output, S3 encrypts every bucket with SSE-S3 by default, and this cannot be turned off. Recommend, per the Amazon S3 security best practices, that the bucket has all four Block Public Access settings on and a bucket policy that denies requests where `aws:SecureTransport` is `false`. SSE-KMS is optional if the customer wants control of the key. These are AWS recommendations, not Patch Manager requirements.
