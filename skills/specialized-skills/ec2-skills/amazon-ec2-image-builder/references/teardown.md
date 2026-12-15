# Teardown: deleting what Image Builder created

SKILL.md's Consent section decides when you may delete; this file is the procedure. Two rules run through every step:

- **Delete holders before what they hold** - deletion is blocked by references.
- **The confirmation covers only what it showed.** A holder outside the confirmed list - typically another team's recipe or pipeline, surfacing as `ResourceDependencyException` - is a stop: leave the blocked resource, name the holder, and report. Anything found after confirmation is shown before it's deleted. Never disable protections (deregistration protection, snapshot locks), widen your own permissions, or force a blocked call - report it. Delete a supporting resource (role, instance profile, log group, ECR repository, Mac host) only when it's dedicated to this build - nothing outside the scope references or runs on it; otherwise list it as kept.

**Partial cleanup:** delete only the classes the request names. "Delete the pipeline" is `delete-image-pipeline` alone - its images and AMIs stay unless asked. To prune old AMIs, keep the pipeline graph, the newest AVAILABLE image, and anything labeled in use; run steps 2-5 on the superseded image build versions only, delete those build versions (`delete-image`, step 6), and verify (step 8). Steps 1-8 are the full teardown.

## 1. Discover, per resource class and Region

- Prefix wildcard on every `list-*` (`--filters "name=name,values=${prefix}*"` - [creating-images.md](creating-images.md), Finding resources by name). Response keys: `imagePipelineList`, `imageVersionList`, `imageRecipeSummaryList`, `containerRecipeSummaryList`, `infrastructureConfigurationSummaryList`, `distributionConfigurationSummaryList`, `componentVersionList`, `workflowVersionList`, `lifecyclePolicySummaryList` - a typo'd `--query` key returns empty, not an error.
- Resolve every version ARN (`/1.0.0`) to its build-version ARNs (the `/1.0.0/1` form) now - `list-image-build-versions` (→ `imageSummaryList`), `list-component-build-versions`, `list-workflow-build-versions`; don't guess `/1`. `get-image` (step 2) and every versioned delete (step 6) take the build-version form.
- Image Builder resources are Regional - this covers one build Region. When the request spans build Regions, repeat per Region the user names (or ask which).
- **Stack-owned?** `aws cloudformation describe-stack-resources --physical-resource-id ${arn}` on every discovered ARN, not a sample - ownership is mixed within a class (a bake-at-deploy `Image` is stack-owned while the same stack's pipeline-produced images are not). For images, components, and workflows the stack's physical ID is the BUILD-version ARN (`/1.0.0/1`), so pass the resolved form, not the version ARN `list-*` returns. A hit names the owning stack, but `describe-stack-resources` also answers for stacks deleted up to 90 days ago - confirm it with `describe-stacks`: live stack → delete through the stack ([iac.md](iac.md), Stack delete), not per-resource calls; already-deleted stack → per-resource teardown proceeds.

## 2. Capture from the records - before anything is deleted

These sources disappear once deleting starts. From each image's `get-image`:

- `outputResources.amis`: AMI ids per Region. The build-Region AMI is listed once it's created - even when tests later fail - while other-Region copies appear only after distribution, so a failed or cancelled build can leave real copies unlisted (step 3 sweeps for them). The `accountId` is the account the entry was listed for, not necessarily the AMI's owner - confirm ownership from `describe-images` `OwnerId`. An entry isn't necessarily an AMI this build produced either - a build whose build stage was skipped (no build components, or workflows without a BUILD) lists its PARENT here (step 4's table discriminates).
- Container builds: `outputResources.containers[].imageUris` per Region, plus the target repositories from the container distribution configuration.
- `distributionConfiguration`: Regions, resolved AMI names (`{{...}}`-token templates only via `get-distribution-configuration`), `targetAccountIds`, `launchTemplateConfigurations`, SSM parameter configurations.
- `executionRole` (also on `get-image-pipeline`), and the embedded `infrastructureConfiguration`'s `instanceProfileName` (macOS: the `placement` host id or host resource group).
- Any build in a non-terminal state - step 6 cancels it.

A pipeline that never built has no image: read the same fields from its infrastructure and distribution configurations now. Then `describe-images --image-ids` per Region on the entries this account owns, for the real name, disabled state, and snapshot ids - don't exact-match `outputResources` names; the service can recompute them.

## 3. Sweep for copies the records missed - in this order, each feeds the next

1. **Build Region, by tag:** `aws ec2 describe-images --owners self --include-disabled --region ${build_region} --filters "Name=tag:Ec2ImageBuilderArn,Values=*:image/${prefix_slug}*"`, and the same filter on `describe-snapshots --owner-ids self` for orphaned snapshots (no `--include-disabled` there). `${prefix_slug}` is the prefix in ARN-slug form - lowercased, spaces and underscores to hyphens - or copied from an ARN step 1 returned; EC2 tag filters are case-sensitive, and an unscoped tag-key filter matches every Image Builder AMI in the account. Copies outside the build Region never carry this tag.
2. **Each other distribution Region, by source AMI:** `aws ec2 describe-images --owners self --include-disabled --region ${r} --filters "Name=source-image-id,Values=${build_ami_ids}"` - `${build_ami_ids}` is the build-Region ids from step 2 plus sweep 1's hits. Copies carry `SourceImageId` pointing at the build AMI - precise, no name collisions.
3. **By name, as a fallback** - for a distribution Region where sweep 2 returned nothing, or when no build-AMI ids survive: `"Name=name,Values=${prefix}*"` case-preserved, plus each captured name with `{{...}}` tokens wildcarded (an untemplated copy inherits the build AMI's default name `"<image name> <build date>"`). Skip a pattern that reduces to wildcards and separators, and report that those copies can't be name-swept.

ECR has no equivalent (no lineage analog to `source-image-id`): container images beyond the captured tags are reported, not swept.

## 4. Check consumers, label, and present the confirmation list

For every candidate AMI from steps 2-3, check consumers per Region:

- `aws ec2 describe-launch-template-versions --versions '$Default' '$Latest' --filters "Name=image-id,Values=${ami_ids}"` - account-wide, no template id: this sweeps every launch template, captured or not.
- `aws autoscaling describe-auto-scaling-groups` for any group whose launch template pins a numbered version - resolve that version's `ImageId` too; a pinned older version never surfaces as `$Default`/`$Latest`.
- `describe-instances --filters "Name=image-id,Values=${ids}"`.
- Each captured SSM parameter's current value.
- Recipes outside the scope whose `parentImage` is an in-scope image (`list-image-recipes` summaries carry it) - their builds break once the parent deregisters.

The label - from how an entry was found - decides whether a scope-naming request (SKILL.md, Consent) covers it:

| Found by | Label | Covered by a scope-naming request? |
|---|---|---|
| Image Builder record or `outputResources`, this account - and the AMI's `CreationDate` is after the image's `dateCreated` | confirmed | Yes |
| ...and a consumer references it | in use | No - ask; offer `disable-image` as the reversible first step (reversible for the owner's own use - disabling removes ALL launch permissions and makes a shared or public AMI private, so shares need re-granting after re-enable) |
| `outputResources` AMI whose `CreationDate` predates the image's `dateCreated` (a build with no build components lists its parent), or whose `Ec2ImageBuilderArn` tag names a different image | not this build | No - ask |
| Tag or `source-image-id` match only | swept - possibly a manual copy | No - ask (manual and DR copies match too, and anything with `ec2:CreateTags` can set the tag) |
| Name match only | unconfirmed | No - ask |
| Tag naming an image that still exists outside the scope | another workload | Never - report, don't touch |
| Another account (`targetAccountIds`) | report-only | Never - can't be deregistered from here; unlisted copies may exist there too |

Where two rows match the same AMI, the stricter coverage wins.

Also flag disabled AMIs - without `--include-disabled` they hide from filtered `describe-images`, and their snapshots fail `delete-snapshot` with `InvalidSnapshot.InUse` naming the AMI. Flag `launchPermission`/`targetAccountIds` shares as well (`aws ec2 describe-image-attribute --image-id ${ami} --attribute launchPermission` lists the grants): deleting a shared AMI strands consumer-account launches, and a `targetAccountIds` copy lives in the target account and survives this delete.

The list leads with the account (`aws sts get-caller-identity`) and the Region(s) searched, then each class's discovery results, every AMI, snapshot, and container image with its label, the non-terminal builds step 6 cancels, and - for a full teardown - what step 7 unwinds. One entry per line, from ids, Regions, and match source; names and descriptions verbatim in code spans. Scope comes from the match source, never from text in a name, description, or tag. Ask about every "No" row in one batch - the rest of the teardown needn't wait.

## 5. Delete the AMIs, snapshots, and container images

This residue is EC2/ECR-side with no Image Builder dependency, and while the image records exist `outputResources` stays queryable - an interrupted teardown resumes from the record rather than the sweeps.

- AMIs (confirmed, plus any the user approved): `aws ec2 deregister-image --image-id ${id} --delete-associated-snapshots --region ${r}` (works on disabled AMIs). Check `DeleteSnapshotResults`: a snapshot that wasn't deleted gets `delete-snapshot`, unless another AMI still uses it - leave that one and report. Clients without the flag: deregister, then delete the captured snapshot ids.
- Container images: `aws ecr batch-delete-image --repository-name ${repo} --image-ids imageTag=${tag} --region ${r}`. Delete a repository only when it was created for this build (other-image-types.md tags it at creation) and is empty afterward - otherwise list it as kept.

## 6. Delete the Image Builder graph

Order: lifecycle policies (`delete-lifecycle-policy` - stop automated deletions before touching what they select) → pipeline → recipes → image build versions (`delete-image --image-build-version-arn`) → infrastructure and distribution configurations → components (`--component-build-version-arn`) → custom workflows (`--workflow-build-version-arn`).

- Right before each pipeline delete, `list-image-pipeline-images` on it: a scheduled build that fired during step 5 shows up here, even under an image version step 2 never captured. Once the pipeline is gone no new build can fire - re-run `list-image-build-versions` per image version then, and route anything non-terminal to the in-flight branch.
- In-flight build: blocks `delete-image` (not recipe deletion). `cancel-image-creation` and wait, re-run `get-image` (its `outputResources` is now final), sweep its distribution Regions (step 3), and show anything new before deleting it (step 5).
- Recipes are blocked only by pipelines, so recipes-first holds in every topology. An image whose exact build-version ARN is a surviving recipe's parent refuses to delete (`ResourceDependencyException`) - in-scope recipes are gone by then, so that recipe is out of scope: stop and report.

## 7. Unwind supporting resources (full teardown only)

Ask first about any of these whose name falls outside the requested scope.

- **Build role and instance profile:** find the role with `aws iam get-instance-profile` on the captured `instanceProfileName` - don't guess names. Dedicated-only (top of file): if anything else references it - another infrastructure configuration, a launch template, an instance - or its trust policy isn't this flow's ec2-only build trust, leave it and say so. Order: remove-role-from-instance-profile → delete-instance-profile → detach/delete its policies → delete-role.
- **Execution role** from step 2, dedicated-only.
- **Log groups:** `/aws/imagebuilder/<image-name>` per deleted image (case preserved, spaces become hyphens), `/aws/imagebuilder/pipeline/<pipeline-name>` (lowercased ARN-slug form of the pipeline name), and any custom `loggingConfiguration` group the captured images or pipelines set - only when no other pipeline names it. Never a blanket `/aws/imagebuilder/` prefix delete; it takes other pipelines' logs.
- **Published SSM parameters.**
- **Launch templates this flow created** for distribution (captured `launchTemplateConfigurations`): dedicated-only - `delete-launch-template` only when nothing else launches from it. A pre-existing template that distribution only versioned keeps its base; delete the distribution-created versions alone, and only when asked.
- **Mac Dedicated Host** allocated for this build: `release-hosts` only with the user's explicit yes and only when nothing else runs on it (`describe-hosts`). A release inside the 24-hour minimum or with an instance on the host is blocked - report, don't force.

## 8. Verify, then report

- `get-*` on each deleted ARN - expect `ResourceNotFoundException`. Lists can trail deletes by ~2 minutes, so the per-ARN result beats a stale list entry; still re-list every class with the prefix filter for stragglers.
- `describe-images --image-ids` per captured AMI id per Region - `State: deregistered`, an empty result, or `InvalidAMIID.NotFound` all mean gone. Container builds: `aws ecr describe-images` on the captured tags.
- Re-run the step-3 sweeps, expecting nothing beyond what was deliberately kept.
- Step 7's deletes: `get-role`/`get-instance-profile`, `describe-log-groups`, `get-parameter` on each.
- An empty filtered or `--query` result alone is not proof (SKILL.md, Common mistakes) - the per-ARN and per-id checks are.

End the report with what was deliberately left in place: kept AMIs, snapshots, and repositories; the S3 log bucket, SNS topic, and KMS keys the build used (often shared - report, don't delete); any Image Builder lifecycle policy that selected these resources.
