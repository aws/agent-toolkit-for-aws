# Remove an Unused Criteria Version

Only when the user explicitly asks to remove a version, read its exact ARN through [registered-criteria-route.md](registered-criteria-route.md). Use that route's verified environment for every command.

## Check ownership and references

Use that route's § Settle ownership and the change for the exact version's authorship evidence. ⏸ If authorship is unsettled, report it and ask the user to confirm that this version is theirs to remove.

For the reference scan, read this project's run log and root criteria files. A training run's `register-evaluation-criteria` entry is a reference while its run has no final decision. Show any current project evaluation bar file or registration that the removal would invalidate. Do not treat archiving a file as clearing an active training reference. A denied, failed or incomplete read leaves the scan incomplete.

The reference scan also covers the monitoring configurations of the whole verified account and region. Follow `../../model-deployment/references/model-monitoring/status-workflow.md` Step 2 to list **all endpoints**, without a status or project filter; then list every endpoint's configurations and run Step 3 for every configuration, including every page. List configurations naming this fully versioned ARN, its versionless ARN plus this version field, or the same name without a version. Include `Inactive` and failed configurations: either can remain a reference. A denied, failed or incomplete read of them leaves the scan incomplete as well. Two results of the check that Step 2 runs on a rejected command complete this part of the scan instead, here and in the repeat after approval. A region that does not serve the monitoring operations has no configuration to read. An installed AWS CLI that lacks the operations, once the user has declined the upgrade Step 2 offers, leaves the configurations among the consumers the user confirms in the summary below.

This procedure covers an unreferenced version after a complete scan. Other removal requests follow the overview's Out of Scope guidance: show the known consumers or unread targets and explain the risk before helping inspect or migrate them.

## Confirm the complete impact

Show the exact versioned ARN, account, region, ownership evidence and scan result. Explain that deletion is permanent and submits no evaluation. The scan cannot establish references in other projects, evaluations, deleted endpoints, Bedrock targets or other regions, or in monitoring configurations it could not read for lack of the operations; ask the user to confirm those consumers do not need the version.

Show its criteria file path. Recommend moving it to `specs/archived-criteria/<content-name>/archived_criteria_v<version>.json` and confirm. Keeping an active criteria file can offer it for re-import; moving a current project evaluation bar's file changes future local selection to the remaining root bar, or leaves none. Keep the immutable registration entry.

⏸ Finish the turn with this summary and wait for an explicit yes to the exact removal and criteria-file choice.

## Delete and report

After approval:

1. Repeat the reference scan, since consumers may have changed while waiting. A new reference or incomplete read returns to the Out of Scope guidance instead of this procedure's delete step.
2. Use [criteria-permissions.md](criteria-permissions.md)'s removal grants. If `DeleteHubContent` is unavailable, report the missing permission and stop before moving the file; changing access needs separate approval.
3. Make the agreed criteria-file move before the delete to keep the file from being offered for re-import while deletion is pending. Require the archive destination to be unused, and keep its source path and content hash for a possible restore. If the move fails, report it and do not delete Hub content.

Run `aws sagemaker delete-hub-content --region <region> --hub-name <hub> --hub-content-type JsonDoc --hub-content-name <name> --hub-content-version <version>`.

After an accepted delete, record status `deleting` as below. Report a delete error verbatim. A not-found from delete alone is not proof of removal.

For read-back, use `registration.md` Step 6c's describe command with this exact hub, name and version, retaining the same region. If a failure status is returned, drop `--query` to read its failure reason.

| Delete and read-back result                                                                         | Record and response                                                                                                                             |
| --------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| Accepted delete, then verified `ResourceNotFound`                                                   | Record `deleted` and report confirmed absence                                                                                                   |
| Any rejected delete, then the same verified describe returns `ResourceNotFound`                     | Record `deleted` with `service_outcome=already-absent`; report confirmed absence without attributing it to this attempt                         |
| Describe reports `Deleting` or `PendingDelete`                                                      | Keep status `deleting`, offer a later read and end the turn                                                                                     |
| Describe reports `DeleteFailed`                                                                     | Record `failed` with the status and failure reason; offer the criteria-file restore below                                                       |
| Delete failed, including `ResourceNotFound`, and describe confirms a surviving non-deleting version | Record `failed`, report both responses and offer the file restore                                                                               |
| Accepted delete, then `Available`, `Importing`, `PendingImport` or `ImportFailed`                   | Record `unknown` with the actual status: the accepted request has not proved removal. Offer a later read and the file-only restore choice below |
| Another failed or incomplete read, or an unknown status                                             | Record `unknown` with the error/status; report that removal could not be confirmed and offer the same choices                                   |

Write each outcome with `python3 <skill-root>/references/directory-management/scripts/run_log.py write --project-dir <project-dir> --kind artifact --step remove-evaluation-criteria --iteration 0 --status <status> --arn <exact-versioned-arn> --field local_file_outcome=<outcome> --field service_outcome=<outcome>`. Use the table's status and the actual service and file outcomes (`archived`, `restored`, `retained` or `no-local-file`). Keep the source/archive paths and content hash as additional fields when a file was moved, and record `service_status` from a successful describe.

⏸ After a failed or unconfirmed removal, offer to restore the archived file and wait for approval. For an unconfirmed service outcome, explain that the version may still disappear; restoring the criteria file neither recreates Hub content nor makes it eligible for selection. Restore only if the original path is unused and the archive still matches the recorded hash; never overwrite either path. Append the updated file outcome through the same writer, retaining the unconfirmed service status.

For a later read, resume the exact target and apply the table again. After a confirmed `DeleteFailed` or rejected delete, a later verified `Available` read records a new `failed` outcome with `service_status=Available`: the surviving version may be selected under the registered route. `Available` after an accepted, still-unresolved delete is only `unknown`; it does not cancel that request. A file-only restore keeps the latest service outcome and never makes a pending or deleted version eligible.

Never retry the delete, widen the target or change permissions silently. Report both service and file outcomes, including a file moved before a failed delete.
