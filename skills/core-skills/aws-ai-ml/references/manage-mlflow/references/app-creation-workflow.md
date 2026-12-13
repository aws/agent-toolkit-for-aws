# App Creation Workflow

Creates a SageMaker Managed MLflow app using a user-provided or discovered IAM role and S3 bucket, or a project's defaults (§ Called from projects).

> **IMPORTANT:** Create the app only with the `create-mlflow-app` command (a serverless MLflow app). Do NOT use the `CreateMlflowTrackingServer` API, which creates a serverful tracking server. The SageMaker AI documentation says to prefer MLflow Apps to MLflow Tracking Servers ([MLflow App Setup](https://docs.aws.amazon.com/sagemaker/latest/dg/mlflow-app-setup.html)). This guidance can change.

## Step 1: Ask User Preference for IAM Role and S3 Bucket

Before searching, ask the user:

> "To create an MLflow app, I need an IAM role and an S3 bucket. Would you like to:
>
> 1. Provide the ARN/name directly
> 2. Have me search your account for existing ones"

### If user provides directly:

- Accept the IAM role ARN and S3 bucket name as-is
- Proceed to Step 2

### If user wants agent to search:

**IAM Role discovery:**

- Run `aws iam list-roles` and look for roles with `sagemaker.amazonaws.com` in the trust policy
- If a role from `sdk-getting-started` skill is already in conversation context, suggest reusing it
- If multiple candidates found, present them and ask user to choose

**S3 Bucket discovery:**

- Run `aws s3api list-buckets`
- If a bucket contains "sagemaker" or "mlflow" in the name, suggest it
- Check bucket is in the same region as where the MLflow app will be created

### If no suitable resources found:

**No IAM role:**

- Inform user: "No suitable IAM role found. You need a role with SageMaker as a trusted service and S3 permissions."
- Link to documentation: [MLflow App IAM Prerequisites](https://docs.aws.amazon.com/sagemaker/latest/dg/mlflow-app-setup-prerequisites-iam.html)
- Ask user to create the role and provide the ARN

**No S3 bucket:**

- Inform user: "No suitable S3 bucket found in {region}."
- Suggest user creating one with recommended name: `sagemaker-mlflow-{account_id}-{region}` and provide the bucket name

## Step 2: CreateMlflowApp

Before calling, confirm with user: "I'll create an MLflow app named '{name}' in {region} using role {role_arn} and bucket {bucket}. Proceed?"

Run `aws sagemaker create-mlflow-app --region <region>` with:

- `Name`: user-provided, or auto-suggest as `mlflow-app-{YYYYMMDD-HHMMSS}`
- `ArtifactStoreUri`: `s3://{bucket_name}/mlflow-artifacts`
- `RoleArn`: the role from Step 1

For optional parameters (ModelRegistrationMode, AccountDefaultStatus, etc.), discover what the API accepts at runtime rather than hardcoding values.

## Step 3: Poll until Created

Run `aws sagemaker describe-mlflow-app --arn <arn> --region <region>` in a loop (every 15 seconds). The status
values below are `DescribeMlflowApp`'s `Status` enum — if a poll never
resolves, confirm against the current API rather than assuming these are stale:

- Expected progression: `Creating` → `Created`
- Timeout: 10 minutes
- If `CreateFailed`: report it (the response gives no reason) and suggest checking the role's trust policy and its access to the bucket
- If timeout: warn user, suggest checking Console

## Called from projects

`../../projects/references/project-lifecycle.md` § MLflow App has confirmed this app with the user, resolved `<ROLE_ARN>` (a SageMaker execution role) and made sure the account owns the bucket, so skip Steps 1–3 and their questions. Run `aws sagemaker create-mlflow-app --region <region> --name <ProjectName>-mlflow --artifact-store-uri s3://sagemaker-<region>-<account>/mlflow-artifacts --role-arn <ROLE_ARN> --account-default-status DISABLED --default-domain-id-list <domain-id> --tags Key=sagemaker:project-id,Value=<ProjectId>` and return the `Arn` it prints, without polling: the project records it, and § Usable before a job in `app-discovery-workflow.md` waits for it when a job first needs it.

- These values are the project's defaults, not questions: the user agreed to the new app when confirming the project, or when accepting that file's § Describe Project offer, and the project's summary names the role. Quote each value in the command.
- `--default-domain-id-list` makes the new app the Studio domain's default MLflow app, for every user of that domain. `<domain-id>` is the Studio domain that `app-discovery-workflow.md` § Pick without asking returns; when the caller has no pick (the user pasted the app list), read that section and take the domain as it says before writing the command. Leave the flag out when the domain is unknown, or when the account has an app the pick could have used (the user chose a new one after the app they named could not be used): a default the domain already has fails the call.
- On an error, report it per the table below and return none. Run the command again only as the table's domain-default and throttle rows say, never with another name, role, or bucket.

## Error Handling

| Error | Resolution |
|---|---|
| `AccessDeniedException` on CreateMlflowApp | Name the action the error denies: creating an app needs `sagemaker:CreateMlflowApp`, `iam:PassRole` on the role, and `sagemaker:AddTags` when tags are sent. |
| `ThrottlingException` on CreateMlflowApp | Handle it as `app-discovery-workflow.md` Step 1 says. |
| `ResourceLimitExceeded` | "Account limit on MLflow apps reached. Delete unused apps or request a quota increase." |
| `ValidationException` on RoleArn | "The IAM role is not valid for MLflow. Check trust policy includes sagemaker.amazonaws.com. See: [IAM prereqs doc](https://docs.aws.amazon.com/sagemaker/latest/dg/mlflow-app-setup-prerequisites-iam.html)" |
| `ValidationException` on ArtifactStoreUri | "The S3 bucket is not accessible. Verify bucket exists, is in {region}, and role has access." |
| `ValidationException` saying a default MLflow app already exists (for the domain, or account-level) | Another app is that default (from § Called from projects: one in a status the list does not show). From § Called from projects, run the command again without `--default-domain-id-list` and say the new app is not the domain's default; from Step 2, tell the user which app holds the default (Step 3's filter in `app-discovery-workflow.md`) and ask how to proceed. |
