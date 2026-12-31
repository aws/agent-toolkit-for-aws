# IAM and resource creation reference

All angle-bracket values are placeholders. Build JSON files with validated values, not shell interpolation of service prose. These are templates, not executable helpers, except the external-ID generator under New role.

Keep every file setup prepares, such as ZIPs, trust and request JSON, client tokens and the request ledger, in one private working directory outside any repository, created with `umask 077`. Preparing these files before approval is plan preparation, not a write: nothing in them reaches AWS until the plan is approved.

## Minimum source-role permissions

- `s3:ListBucket` on `arn:aws:s3:::<bucket>`, without a condition; a prefix condition makes the integration's bucket access check fail.
- `s3:GetObject` and `s3:GetObjectVersion` on `arn:aws:s3:::<bucket>/<code-prefix>*` and `arn:aws:s3:::<bucket>/<context-prefix>*`.
- `s3:PutObject`, `s3:GetObject` and `s3:GetObjectVersion` on `arn:aws:s3:::<bucket>/continuum-patches/*` for patch delivery and reconciliation. Keep these together in the `DeliverContinuumPatches` statement described by the public [AWS Continuum integrations guide](https://docs.aws.amazon.com/continuum/latest/userguide/integrations.html#integrations-s3-role).
- **Source reads:** `kms:Decrypt` on the exact source key ARN if source is SSE-KMS, with the matching key-policy grant.
- **Patch destination:** separately inspect the patch bucket's default encryption. If `patchCreationPolicy` is `ENABLED` and the destination uses a customer-managed SSE-KMS key, grant `kms:GenerateDataKey` and `kms:Decrypt` on that destination key; Amazon S3 needs both to write an SSE-KMS object with a multipart upload ([SSE-KMS permissions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingKMSEncryption.html)). The destination key policy must also authorize the source role. Source decryption alone does not authorize patch encryption; source reads can succeed while patch uploads fail.

Resolve each key alias with `aws kms describe-key`; use the exact key ARN, not an alias ARN, in permission resources. Do not add KMS permissions for SSE-S3. See the [Amazon S3 SSE-KMS permissions guidance](https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingKMSEncryption.html).

**Patch grants and `patchCreationPolicy`.** Continuum uses the `DeliverContinuumPatches` statement and any patch-destination KMS grant only while `patchCreationPolicy` is `ENABLED`. With `DISABLED`, leave both out unless the developer asks for them when approving, and say in the plan that both must be added before `patchCreationPolicy` is set to `ENABLED`. With `ENABLED`, a `create-environment`, or an `update-environment` that changes the S3 source or enables patch creation, can add an object under `continuum-patches/` to check access, and may be rejected without these grants; show that possible write in the plan. If that check rejects the request straight after a new grant, IAM may still be propagating: retry under the execution contract's [write-retry rule](../SKILL.md#execution-contract).

For existing roles, evaluate every statement including Deny, NotAction, NotResource, conditions, and boundaries. If the result is ambiguous, report unknown. Do not grant redundant wildcard access to work around uncertainty. Permission gaps can ONLY be added using `aws iam put-role-policy --role-name <role-name> --policy-name <new-unused-name> --policy-document file://<gap-policy.json>`, after listing existing names and obtaining approval. Never overwrite a name, attach a policy, create a managed policy version, or edit an existing policy.

## New role

The public [AWS Continuum integrations guide](https://docs.aws.amazon.com/continuum/latest/userguide/integrations.html#integrations-s3-role) requires a same-account source role under `/continuum/integrations/` that trusts the AWS service principal `continuum.amazonaws.com`, with a caller-provided external ID. Generate the external ID and trust policy with this skill's checked-in script, never by composing an ID yourself from names, dates, or other guessable text:

```bash
node <skill-directory>/scripts/new-external-id.mjs <trust.json>
```

Resolve `<skill-directory>` from this skill's actual installed path. The script prints a 256-bit random external ID (64 hex characters) and writes `<trust.json>` owner-only, refusing an existing path; choose a new path rather than deleting anything. Write `<trust.json>` in the private working directory. The external ID is a confused-deputy guard, not a secret. Show it to the developer in the plan, in this session, because approval needs it, and use that same value in the `create-integration` request. Write it only to private working files: `<trust.json>`, `<provider.json>` and the request ledger. Never write it into reports, commits, pull or merge request text, or shared files. The same rule covers an existing role's external ID, which `get-role` shows in its trust policy; reusing that role for a new integration puts that ID in `<provider.json>`. The written trust policy has this shape:

```json
{"Version":"2012-10-17","Statement":[{"Sid":"ContinuumSourceAccess","Effect":"Allow","Principal":{"Service":"continuum.amazonaws.com"},"Action":"sts:AssumeRole","Condition":{"StringEquals":{"sts:ExternalId":"<generated-external-id>"}}}]}
```

Do not use the caller account root, an AWS account principal, or a guessed principal ARN. The public CLI model describes `externalId` as caller-provided and required by the role trust policy; it is not returned or generated by `create-integration`. After consent: `aws iam create-role --path /continuum/integrations/ --role-name <new-name> --assume-role-policy-document file://<trust.json>`. Add the required permissions as a new inline policy.

The caller creating an integration also needs `iam:PassRole` on that exact role, restricted with `iam:PassedToService` equal to `continuum.amazonaws.com`. Explain a missing caller grant; do not mutate caller IAM implicitly.

## S3 scanner-support preflight

Apply [safety-contract item 10](../SKILL.md#safety-contract).

Verify the bucket account and Region against the selected Continuum account and Region. The installed CLI input model caps `s3Sources` at one per environment. A successful upload, integration creation, or environment creation does not prove scanner support.

## New bucket

Prefer an existing bucket owned by the caller in the chosen region. If the user approves a new one, show bucket name, region, encryption, public-access-block, and lifecycle settings independently. Create it with `--object-ownership BucketOwnerEnforced` to disable ACLs; in regions other than us-east-1 also include `--create-bucket-configuration LocationConstraint=<region>`. Treat BucketAlreadyExists as fatal. Immediately verify with guarded head-bucket, then use `--expected-bucket-owner <caller-account>` for every subsequent bucket request, including encryption and public access block writes. Do not reapply settings to reused buckets. This workflow never deletes a bucket; the rollback table only shows the developer's undo.

## New integration

`aws continuum create-integration --client-token <token> --name <name> --provider-configuration file://<provider.json>`, where `<token>` is a fresh random value (for example from `uuidgen`) generated once per approved create, and `<provider.json>` is:

```json
{"s3":{"bucket":"<bucket>","roleArn":"<role-arn>","externalId":"<same-external-id-as-trust>"}}
```

The service treats a request with the same token and identical input as a replay of the first attempt, so reuse the token after an ambiguous response and use a new one for each retry after a definite rejection. If the token was lost, list integrations before sending anything.

The service assumes this role and checks bucket access. Read the returned integrationId and get-integration. If the access check fails straight after a new IAM grant, IAM may still be propagating: retry under the execution contract's [write-retry rule](../SKILL.md#execution-contract).

## New environment

`aws continuum create-environment --name <name> --configuration file://<configuration.json>`:

```json
{"codeConfiguration":{"sourceConfiguration":{"s3Sources":[{"integrationId":"<integration-id>","codePrefix":"<code-prefix>","contextPrefix":"<context-prefix>"}]},"environmentConfiguration":{"patchCreationPolicy":"<approved-patch-creation-policy>","scanFrequency":"<approved-ISO-8601-duration>"}}}
```

`create-environment` takes no client token, and environment names are unique in the account. After an ambiguous response or timeout, list environments and look for the name before anything else; if it exists, verify and use it. Only if it is absent may the same approved request be sent again; the service reserves each name atomically when it creates the environment, so a second environment with that name is rejected and this cannot create a duplicate. If the resend is rejected because the name is taken, list environments again, then verify and use the one with that name.

Each prefix is a non-empty string ending in `/`, outside `continuum-patches/`, never a zip object; the code prefix also follows the packaging contract's [Choosing a prefix](../../continuum-status/references/packaging.md#choosing-a-prefix) rule. The public integrations guide's example is `code/` for code and `context/` for context. The public API documents scan frequency as: **“P1D (1 day), P2D (2 days), or P7D (7 days). PT0H disables recurring scans. Defaults to P1D when creating an environment.”** Never accept an omitted cadence as consent to the `P1D` default.

The developer also chooses `patchCreationPolicy`, `ENABLED` or `DISABLED`; the public API documents **“Defaults to DISABLED.”** `ENABLED` lets Continuum deliver its patches: patch files under `continuum-patches/` for an S3 source, pull requests for GitHub, or merge requests for GitLab. `DISABLED` delivers nothing, though Continuum can still attach patch previews to issues.

## Rollback

The plan shows, in reverse write order, the undo for each write it contains, with the write's profile, Region and output flags; the workflow never runs these.

| Write | Undo shown in the plan |
|---|---|
| New S3 object | `aws s3api delete-object --bucket <bucket> --key <key> --if-match '<etag-the-write-returned>' --expected-bucket-owner <caller-account>`. On a versioned bucket this adds a delete marker, and the bytes stay as a noncurrent version. |
| Replaced S3 object | Restorable only if bucket versioning is on (`get-bucket-versioning`); say in the plan whether it is, or that the replace cannot be undone. |
| An access-check object Continuum adds under `continuum-patches/` (`ENABLED` only) | Continuum checks write access with a zero-byte object at `continuum-patches/.continuum-access-check/<integration-id>`, one per integration. `head-object` that key before the first write and after the `create-environment` or `update-environment`; only if it was absent before and exists after is it this setup's object. Undo it like a new S3 object, with the ETag that `head-object` shows. Any other new key under `continuum-patches/` is not setup's: never offer to delete it. |
| New inline policy | `aws iam delete-role-policy --role-name <role-name> --policy-name <new-policy-name>` |
| New role | `aws iam delete-role --role-name <role-name>`, after its inline policies are deleted |
| New bucket | `aws s3api delete-bucket --bucket <bucket> --expected-bucket-owner <caller-account>`, after every object in it is deleted; this also removes its encryption, public-access-block and lifecycle settings |
| New integration | `aws continuum delete-integration --integration-id <integration-id>`, after every environment that uses it is deleted |
| New environment | `aws continuum delete-environment --environment-id <environment-id>`. This stops future scans and removes the environment with its scans, findings and issues; it cannot be undone, and neither can scans already run or their cost. Patch files Continuum wrote under `continuum-patches/` stay in the bucket. |
| `update-environment` | Resend `update-environment` with the values `get-environment` showed before the update; for the migration, the previous `codePrefix` with the same `integrationId` and `contextPrefix`. |
| New collector | `aws continuum delete-collector --collector-id <collector-id>`, signed by the collector account, after `aws continuum list-associated-environments --collector-id <collector-id>` shows no environment that should keep it. The collector enters `PENDING_DELETION`, then the service removes its schedule, AWS Config service-linked recorder, versioned S3 bucket, KMS key and record. |
| New service-linked role `AWSServiceRoleForContinuumCollector`, absent before `create-collector` | `aws iam delete-service-linked-role --role-name AWSServiceRoleForContinuumCollector`, after the collector is deleted; deletion can fail while Continuum still uses the role. |
| New service-linked role `AWSServiceRoleForConfig`, absent before `create-collector` | `aws iam delete-service-linked-role --role-name AWSServiceRoleForConfig`, after the collector is deleted, and only if no other AWS Config recorder or feature in the account uses it; other AWS Config use in the account can depend on this role, so the developer decides. |
| Collector resource policy | `aws continuum put-resource-policy --arn <collector-arn> --policy file://<policy-before.json> --expected-revision-id <revision-id-the-write-returned>`, signed by the collector account, where `<policy-before.json>` holds the `policy` text `get-resource-policy` returned before the write. |
| Collector association | `aws continuum disassociate-collector --environment-id <environment-id> --collector-arn <collector-arn>`. When no association remains, the service clears the stored data-access role. |
| Association that replaced the stored data-access role | Resend `associate-collector` for one associated collector with the `collectorDataAccessRoleArn` that `get-environment` showed before the write. |
| Amazon EKS cluster authentication mode changed from `CONFIG_MAP` to `API_AND_CONFIG_MAP` | Cannot be undone: the mode changes in one direction only. |
| New Amazon EKS access entry | `aws eks delete-access-entry --cluster-name <cluster> --principal-arn <reader-role-arn>` |
| New Kubernetes RBAC object (the `continuum-reader` ClusterRole, its binding, or a ConfigMap Role or RoleBinding) | `AWS_IGNORE_CONFIGURED_ENDPOINT_URLS=true kubectl --kubeconfig <kubeconfig> --context <cluster-arn> delete <kind> <name>`, adding `--namespace <namespace>` for a Role or RoleBinding, for each object the plan created; bindings before roles. |
| New local file, such as `.continuum/deployment-profile.local.md` | Delete that file. |
| Line appended to `.git/info/exclude` | Remove that line; keep the rest of the file. |
| `setupCompletions` record | Not undone: the [local plan contract](../../continuum-fix/references/local-plan.md) keeps plan history append-only. |
