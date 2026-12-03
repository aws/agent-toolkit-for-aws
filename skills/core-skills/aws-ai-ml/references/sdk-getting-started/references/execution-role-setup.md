# Execution Role Setup

## Resolve

Auto-detect the execution role by running:

```
python -c "from sagemaker.core.helper.session_helper import get_execution_role; print(get_execution_role())"

```

If it succeeds, store the printed ARN as ROLE_ARN and continue to Validate.

If it fails (user is not authenticated as a role, or credentials are missing), ask the user for their execution role ARN:

> What IAM role should SageMaker use to run jobs? I need the full ARN (e.g., `arn:aws:iam::123456789012:role/MySageMakerRole`). This must be an IAM role (not an IAM user).
>
> If you don't have one yet, see: https://docs.aws.amazon.com/sagemaker/latest/dg/model-customize-open-weight-prereq.html

Store the user-provided ARN as ROLE_ARN, continue to Validate.

## Validate

Extract role name from ROLE_ARN and run:

```
aws iam get-role --role-name <ROLE_NAME>

```

- **AccessDenied** → warn: "⚠️ Cannot verify role (missing iam:GetRole). Proceeding with unverified role." Continue.
- **Role found** → read each `Allow` statement of `AssumeRolePolicyDocument`: its `Principal.Service`, its `Action`, and its `Condition`. A principal is trusted for an action only through a statement that names the two.
  - `sagemaker.amazonaws.com` missing → STOP. Tell user their role needs `sagemaker.amazonaws.com` in the trust policy. Link to [the SageMaker model-customization prerequisites documentation](https://docs.aws.amazon.com/sagemaker/latest/dg/model-customize-open-weight-prereq.html).
  - `sagemaker.amazonaws.com` or `job.sagemaker.amazonaws.com` without `sts:TagSession` → STOP before a data quality, synthetic data generation, or data transformation job. The service assumes the role with session tags, so `sts:AssumeRole` alone fails the job in seconds. Tell the user the statement for the two principals must hold `"Action": ["sts:AssumeRole", "sts:TagSession"]`.
  - `job.sagemaker.amazonaws.com` missing → STOP before a data quality, synthetic data generation, or data transformation job. Those jobs assume the role as that principal.
  - An `aws:SourceArn` condition on the `sagemaker.amazonaws.com` or `job.sagemaker.amazonaws.com` statement → STOP before a data quality, synthetic data generation, or data transformation job. The job services do not send a source ARN the pattern matches, so the assume fails with "Unable to register credentials for customer role". Tell the user to replace the `aws:SourceArn` condition on that statement with `"StringEquals": {"aws:SourceAccount": "<account-id>"}`, which keeps the confused-deputy protection. A statement that already carries `aws:SourceAccount` keeps it.
  - `bedrock.amazonaws.com` missing → WARN: "Role missing bedrock trust. Bedrock steps may fail."
  - `lambda.amazonaws.com` missing (and plan includes RLVR) → WARN: "Role missing lambda trust. RLVR reward functions will fail."

A STOP names the statement to change and the exact `Action` or `Condition` text. The edit is the user's: the trust policy is the user's access control, and the agent never widens it on its own.

## Required Permissions

Attach the `AmazonSageMakerModelCustomizationCoreAccess` managed policy to your SageMaker AI execution role. This policy covers the permissions needed for model customization — serverless training, custom reward-function RL, model evaluation, and deployment to SageMaker AI or Bedrock endpoints.

For full setup instructions (including separate scoped-down roles for Lambda and Bedrock), see: https://docs.aws.amazon.com/sagemaker/latest/dg/model-customize-open-weight-prereq.html

**S3 caveat:** The managed policy only grants S3 access to buckets with "sagemaker" in the name. If your data is in other buckets, add a supplemental S3 policy.

**Data jobs:** a data quality, synthetic data generation, or data transformation job also needs `s3:GetBucketLocation` on its input, code and output buckets and `sagemaker:DescribeHub` on the account's hub, which the managed policy does not grant. Without them the job fails in validation, within seconds, with "Unable to verify region for ... bucket '<bucket>'. Ensure the IAM role grants s3:GetBucketLocation permission." or "Unable to verify that hub '<hub>' exists. Ensure your execution role has sagemaker:DescribeHub permission." Tell the user to add a supplemental policy with both actions; the edit is the user's, as for the trust policy.

## Troubleshooting

Each entry below is a trust-policy defect. The fix is the § Validate rule it names, applied by the user, and a rerun of the job that failed. The failure is logged in the job's `FailureReason`, never on the `CreateJob` call. A job that fails in seconds after creation is the signal to read it.

### "Access denied when attempting to assume role"

The role's trust policy is missing the required service principal. Add `sagemaker.amazonaws.com` to the trust policy.

### "Unable to register credentials for customer role '<role-arn>'. Ensure the role exists and trusts this service."

A data quality, synthetic data generation, or data transformation job could not assume the role as `job.sagemaker.amazonaws.com`. One of three defects: the principal is missing, its statement lacks `sts:TagSession`, or its statement carries an `aws:SourceArn` condition. Read the statement and name the defect. For the condition, name the replacement: `aws:SourceAccount` = the account id, which keeps the confused-deputy protection. This is not an account enrolment problem, and a `dataquality.sagemaker.amazonaws.com` principal is not the fix: the three jobs assume the role as `job.sagemaker.amazonaws.com` alone.

<!-- markdownlint-disable-file MD033 -->
