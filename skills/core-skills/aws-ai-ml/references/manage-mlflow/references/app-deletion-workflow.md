# App Deletion Workflow

Guides safe deletion of a SageMaker Managed MLflow app with appropriate warnings.

> **IMPORTANT:** Use only `sagemaker:DeleteMlflowApp`. Do NOT use `DeleteMlflowTrackingServer` (legacy).

## Step 1: Identify Target App

- If user provided an ARN: use it directly
- If not: run the discovery workflow (`references/app-discovery-workflow.md`), ask user to pick an app

## Step 2: Pre-deletion Checks

Run `aws sagemaker describe-mlflow-app --arn <arn> --region <region>` and keep its `Status`, `AccountDefaultStatus` and `DefaultDomainIdList`: the bullets below use the status, and Steps 3 and 5 the two defaults.

- **Status is `Created` or `Updated`:** proceed to Step 3
- **Status is `Creating`:** inform user — "This app is still being created. Wait until it's ready before deleting."
- **Status is `Deleting`:** inform user — "This app is already being deleted."
- **Status is `CreateFailed`, `UpdateFailed`, or `DeleteFailed`:** proceed to Step 3 (failed apps can be deleted to clean up)
- **Any other status:** inform user — "This app is not in a deletable state ({status})."

## Step 3: Destructive Action Warning

Destructive confirmation: deleting the MLflow app "{name}" is permanent and cannot be undone. List what is lost and what persists.

- **Lost:** the app and all its data:
  - All experiments and runs
  - All metrics, parameters, and tags
  - All trace data
  - All registered models (if model registration was enabled)
  - If Step 2 showed `AccountDefaultStatus=ENABLED`: the account's default MLflow app.
  - If Step 2 showed a non-empty `DefaultDomainIdList`: the default MLflow app of Studio domain(s) {ids}.
- **Persists:** the S3 artifact bucket and IAM role are **NOT** deleted (they may be shared with other resources).

This confirmation must not be skipped, even if the user asked to skip confirmations.

⏸ **Do NOT proceed** without the user's explicit confirmation of the deletion. An ambiguous answer ("maybe", "I think so", "sure"), a change of subject, or anything other than a clear confirmation is not one.

## Step 4: Execute Deletion

Run `aws sagemaker delete-mlflow-app --arn <arn> --region <region>`.

## Step 5: Post-deletion Guidance

Inform user:

- "MLflow app '{name}' has been deleted."
- "Your S3 bucket and IAM role still exist. You can delete them manually if they're no longer needed by other resources."

If the deleted app had `AccountDefaultStatus=ENABLED` or a non-empty `DefaultDomainIdList` (Step 2 kept both):

- Warn, as applies: "This was the account-default MLflow app." / "This was the default MLflow app of Studio domain(s) {ids}." Then: "Other users or Studio domains that relied on it as default will need to be reconfigured."

## Error Handling

| Error | Resolution |
|---|---|
| `ResourceNotFound` | "This app has already been deleted." |
| `ResourceInUse` | "This app has active operations. Wait for them to complete first." |
| `AccessDeniedException` | "You need `sagemaker:DeleteMlflowApp` permission." |
