# S3 source publishing contract

Read all of this before publishing. All S3 calls use the same AWS profile and region, `--expected-bucket-owner <caller-account>`, JSON output, and no pager. Bucket ownership mismatch is fatal.

## Layout

Each repository is one ZIP object directly under the code prefix: `<codePrefix><repository-name>.zip`. This is the layout in the public [AWS Continuum integrations guide](https://docs.aws.amazon.com/continuum/latest/userguide/integrations.html#integrations-s3): object key `code/my-app.zip` with source code base path `code/`. Write nothing else under the code prefix: no version folders, no bookkeeping files and no subfolders.

`<codePrefix>` is the stored code prefix with any run of trailing `/` reduced to one, so a stored `code//` is `code/`. Use that form in every list, key and prefix comparison.

This contract runs for a new environment (empty prefix, write step 1 only), for a reused flat-layout environment only when the developer asks to refresh its ZIPs (write steps 1 and 2), and for the [version-folder migration](#existing-version-folders) into a new prefix.

### Choosing a prefix

A new environment, or a migration target, uses an empty code prefix: it ends in `/`, does not start with `/`, and discovery step 1 finds nothing under it. It must not equal, sit inside or contain `continuum-patches/`, the environment's own context prefix, or any code or context prefix that an environment uses in the same bucket.

## Build the ZIPs

After the repository quota check below passes, build each ZIP with `git archive --format=zip --output <scratch>/<repository-name>.zip HEAD` from the repository root, where `<scratch>` is setup's private working directory. It omits `.git`, uncommitted and untracked files, and honours export-ignore; say so in the plan and report.

`<repository-name>` defaults to the last path segment of the repository's `origin` remote URL without `.git`, or the repository directory's basename if there is no `origin`, with each character outside `[A-Za-z0-9_-]` replaced by `_` and leading and trailing `_` removed. On a refresh or migration, keep the name of the existing ZIP that holds the same repository; if none matches the default, show the existing names in the plan so the developer can pick one. Show each name in the plan; the developer may accept or change it, and the service uses it as the repository name.

## Preflight scanner support before writing

Apply setup's repository quota ([safety-contract item 10](../../continuum-setup/SKILL.md#safety-contract)) before preparing any ZIP or write. For S3, count every direct-child ZIP the service will read after the upload: the planned ZIPs plus the existing ones (this workflow deletes nothing), counting a replaced ZIP once. For a prefix with a version folder, count the direct-child ZIPs of the highest-numbered version folder instead (see [Existing version folders](#existing-version-folders)).

After preparing the ZIPs and before any upload, measure every ZIP's exact byte size and the largest archive. If any ZIP is empty (0 bytes or no entries), upload nothing; ask the developer to fix or drop that repository, then re-plan. `put-object` and `copy-object` stop at 5 GB.

## What the service reads

Each `.zip` object DIRECTLY under `<codePrefix>` is one repository, named by its file name without `.zip`, as the guide's `code/my-app.zip` example shows. Setup writes only such keys, ending in lowercase `.zip`. The service derives the repository name from the file name: it replaces each character outside `[A-Za-z0-9_-]` with `_`, then removes leading and trailing `_`, and rejects a result that is empty or longer than 128 characters. Give every new ZIP a name of 1 to 128 letters, digits, `-` and `_` that neither starts nor ends with `_`, so it is already in that form; a refresh or migration keeps an existing name as it is. Derive the repository name of every planned and existing ZIP this way. Two ZIPs with the same derived name, such as `my.app`, `my_app` and `_my_app_`, are a collision, and a ZIP whose derived name is empty or too long, such as `_.zip`, is one the service rejects. Check every name before upload and re-plan if any breaks these rules.

S3 has no atomic switch between repository sets. A scan that starts while a multi-file update is in progress can read a mix of old and new ZIPs. For a refresh, explain this risk.

### Layout errors

If any create, update or scan error points at the source layout or a failed build, stop and report it; do not change the layout without a new approved plan.

## Discover the current repository set

1. `aws s3api list-objects-v2 --bucket <bucket> --prefix <codePrefix> --delimiter / --expected-bucket-owner <caller-account>`: collect EVERY page of CommonPrefixes and Contents. Standard S3 CLI auto-pagination is acceptable; do not truncate with max-items.
2. If any CommonPrefix is a version folder, as [Existing version folders](#existing-version-folders) defines, skip discovery steps 3 to 5 and follow [Existing version folders](#existing-version-folders).
3. The current set is the direct-child `.zip` objects. Record each key, repository name, size and ETag exactly as returned, double quotes included. Show other subfolders and objects separately, as not part of the repository set.
4. Match planned archives to the current set by repository name, using the collision rule in [What the service reads](#what-the-service-reads). A planned archive whose name matches an existing ZIP with a different key is a collision: stop and re-plan.
5. Name every environment from setup's discovery whose S3 source uses this bucket (from its integration) and this code prefix, both in the [Layout](#layout) form. Also name any environment whose code prefix is this prefix's parent, when this prefix's last segment is a version folder, or one of this prefix's version folders, because those read the same ZIPs. Every write here changes their next scans too, so show them in the plan.

This workflow never deletes objects. Removing a repository is outside this workflow.

## Required write order

Show every exact write, with its undo from [setup-details' rollback table](../../continuum-setup/references/setup-details.md#rollback), and obtain consent before the first one.

1. Upload each NEW repository ZIP without overwriting anything:

    ```bash
    aws s3api put-object --bucket <bucket> --key <codePrefix><repository-name>.zip --body <scratch>/<repository-name>.zip --if-none-match '*' --expected-bucket-owner <caller-account>
    ```

2. Replace an EXISTING repository ZIP only if it is still the object seen in discovery. Pass `<etag-from-discovery>` with its double quotes, inside single quotes, for example `--if-match '"9b2cf535f27731c974343645a3985328"'`:

    ```bash
    aws s3api put-object --bucket <bucket> --key <codePrefix><repository-name>.zip --body <scratch>/<repository-name>.zip --if-match '<etag-from-discovery>' --expected-bucket-owner <caller-account>
    ```

    In the plan, mark each replaced key as an overwrite. Save the ETag each put returns.

3. List the prefix again (every page) and `head-object` every expected key. Verify every expected repository is present, no unexpected direct-child ZIP or version folder appeared, each size matches the prepared archive or copy source, and each written key's ETag equals the `ETag` its put returned (`CopyObjectResult.ETag` for a copy). Do not report success on a missing, extra, changed, or unverifiable object. Do not start a scan.

## Failure rules

PreconditionFailed/412, ConditionalRequestConflict/409, or NoSuchKey/404 on a replace means another writer created, changed or removed that key since discovery. Stop, re-run discovery, and obtain consent for the changed plan; never retry without the condition. A 412 straight after fresh discovery can also mean the ETag lost its double quotes. Report the exact written and unwritten keys and propose finishing the update from fresh discovery.

Objects this run wrote are part of this publish, not another writer's: they do not make the prefix non-empty under [Choosing a prefix](#choosing-a-prefix), and the finishing plan keeps them. If a write's response was lost, `head-object` the key before retrying. If it is absent, or a replaced key still has the ETag recorded in discovery, retry the same command. If its size matches the local ZIP and its ETag is the local ZIP's MD5 in hex, in double quotes (for a copy, the recorded source size and ETag), this run wrote it: record that ETag as the write's result and continue. That ETag test does not hold for an object encrypted with KMS (SSE-KMS or DSSE-KMS), or for a copy whose source ETag ends in `-` and a part count (a multipart source; the copy gets a new ETag); treat such an object, and any other mismatch, as a changed key under the rule above.

## Existing version folders

Plugin versions 1.0.1 and earlier uploaded each publish into a `v<N>/` folder under the code prefix: a direct subfolder named `v` followed by decimal digits, such as `v3/`. The documented layout puts each ZIP directly under the prefix. The highest-numbered `v<N>/` folder holds the code those versions last published; compare the numbers numerically. Do not write flat ZIPs or a new version folder into that prefix; a request to refresh such an environment's ZIPs becomes the migration offer below. List `<codePrefix>v<highest>/`, the highest-numbered folder, as in discovery step 1, and record each direct-child ZIP's key, repository name, size and ETag as in discovery step 3. Report those ZIPs as the current set, labelled as the legacy version-folder layout. If that folder holds no ZIP, say that it holds no current code. Depending on a service setting that no public response shows, a scan reads either that folder or only the ZIPs directly under the prefix. If the prefix also holds direct-child ZIPs, report them as a second set, say that either set may be the one scanned, and have the developer choose which set a migration publishes. Name every other environment that reads this prefix, by the discovery step 5 rule: a migration moves only the reused environment, and they keep reading the old objects.

Offer this migration only when the developer reuses an existing environment whose code prefix holds a version folder, and wait for their answer. If they decline, setup continues as a zero-write reuse. Show the exact writes of migration steps 1 to 3 (S3 uploads or copies, any IAM grant and `update-environment`) in one plan. One approval covers them, and that plan is also the separate approved plan the setup skill's IAM rule requires.

Before showing the plan:

- Check that the highest-numbered folder holds the whole set: list the lower version folders, and read `<codePrefix>.continuum/uploads/v<highest>.json`, the upload record that plugin versions 1.0.1 and earlier wrote, if it exists. If that record's status is not `complete`, or a lower folder holds a repository the highest-numbered folder lacks, say so.
- The set to publish is the highest-numbered folder's ZIPs, or the direct-child ZIPs if the developer chose them above, plus any repository the developer chooses to add by repackaging it from source, such as one only a lower folder holds. Count the whole set for the quota. If it is empty, say there is nothing to migrate and stop the migration.
- Ask the developer, per repository in that set, whether to repackage it from current source (the next scan then reads changed code) or copy the legacy ZIP unchanged. Recommend repackaging where the check above failed, and copying otherwise. Either way, keep the legacy file name, `<legacy-name>.zip`, so repository names do not change.

1. Choose a new prefix by the [Choosing a prefix](#choosing-a-prefix) rule. Publish the set flat under it, applying the preflight, write and verification rules above: write step 1 with `<newCodePrefix>` and `<legacy-name>` for a repackaged repository, or this copy:

    ```bash
    aws s3api copy-object --bucket <bucket> --key <newCodePrefix><legacy-name>.zip --copy-source <bucket>/<encoded-source-key> --copy-source-if-match '<source-etag>' --if-none-match '*' --expected-bucket-owner <caller-account> --expected-source-bucket-owner <caller-account>
    ```

    `<source-etag>` is the ETag recorded above, quoted as in write step 2. URL-encode the copy-source key while preserving `/`.

2. Make sure the source role can list and read the new prefix. Evaluate the role as setup section 1 requires. The role needs:
    - `s3:ListBucket` on `arn:aws:s3:::<bucket>` for a request with prefix `<newCodePrefix>` and delimiter `/`. Evaluate any `s3:prefix` condition against the new prefix.
    - `s3:GetObject` and `s3:GetObjectVersion` on `arn:aws:s3:::<bucket>/<newCodePrefix>*`.
    - If the bucket's default encryption (`get-bucket-encryption`) is SSE-KMS or DSSE-KMS, `kms:Decrypt` on that key's ARN, resolved with `aws kms describe-key` as setup-details describes (no `KMSMasterKeyID` means `alias/aws/s3`), and a key policy that allows the role. New objects get this default; after migration step 1, check that each `head-object` `SSEKMSKeyId` equals that ARN, and stop if not.

    Never edit an existing statement. Add, as one new uniquely named inline policy under setup-details' IAM rule, only the statements below that the evaluation shows are missing, then read it back with `get-role-policy`. `ListSourceBucket` has no condition; `DecryptNewCodePrefix` applies only to a KMS-encrypted bucket:

    ```json
    {"Version":"2012-10-17","Statement":[{"Sid":"ListSourceBucket","Effect":"Allow","Action":"s3:ListBucket","Resource":"arn:aws:s3:::<bucket>"},{"Sid":"ReadNewCodePrefix","Effect":"Allow","Action":["s3:GetObject","s3:GetObjectVersion"],"Resource":"arn:aws:s3:::<bucket>/<newCodePrefix>*"},{"Sid":"DecryptNewCodePrefix","Effect":"Allow","Action":"kms:Decrypt","Resource":"<key-arn>"}]}
    ```

    A new Allow cannot override an explicit Deny, a permission boundary or a bucket policy that blocks either access; if one does, stop and report it.

3. Point the environment's S3 source at the new prefix. `s3Sources` replaces the environment's whole S3 source, so resend the current `integrationId` and `contextPrefix` from `get-environment`, and keep that response for the rollback. Omitted `repositorySources` and `environmentConfiguration` keep their stored values:

    ```bash
    aws continuum update-environment --environment-id <environment-id> --configuration file://<update.json>
    ```

    ```json
    {"codeConfiguration":{"sourceConfiguration":{"s3Sources":[{"integrationId":"<current-integration-id>","codePrefix":"<newCodePrefix>","contextPrefix":"<current-context-prefix>"}]}}}
    ```

    A successful `update-environment` does not prove Continuum can read the new prefix. Show in the plan any patch access check that [setup-details](../../continuum-setup/references/setup-details.md#minimum-source-role-permissions) describes. If an access check fails straight after a new grant, IAM may still be propagating: retry under setup's [write-retry rule](../../continuum-setup/SKILL.md#execution-contract).

4. Re-read the environment, verify its S3 source and record its `updatedAt`. Only a scan whose `createdAt` is later than that `updatedAt` reads the new prefix; setup reports this as its [section 3](../../continuum-setup/SKILL.md#3-plan-and-apply-setup) describes. A `SUCCEEDED` scan does not prove every ZIP was read; migration step 1's `head-object` checks are that proof. The old objects stay. If the developer asks about removing them, first name the environments that still read them, as found above; removing the objects leaves those environments' scans with no code.
