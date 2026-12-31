# Minimum IAM Policy — Leaderboard

The normal leaderboard path is read-only. Every read operation authorizes on the leaderboard ARN in the request; resolving that ARN from a project needs `sagemaker:DescribeProject` on the project. The two confirmed writes, failed-ingestion recovery and adding self-scored results, use the execution role configured by `sdk-getting-started`.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "LeaderboardRead",
      "Effect": "Allow",
      "Action": [
        "sagemaker:GetLeaderboard",
        "sagemaker:ListCandidates",
        "sagemaker:GetCandidate"
      ],
      "Resource": "arn:aws:sagemaker:REGION:ACCOUNT_ID:leaderboard/LEADERBOARD_NAME"
    },
    {
      "Sid": "ResolveLeaderboardFromProject",
      "Effect": "Allow",
      "Action": "sagemaker:DescribeProject",
      "Resource": "arn:aws:sagemaker:REGION:ACCOUNT_ID:project/PROJECT_NAME"
    },
    {
      "Sid": "KnowledgeBaseFreshnessRead",
      "Effect": "Allow",
      "Action": [
        "bedrock:GetKnowledgeBase",
        "bedrock:ListDataSources",
        "bedrock:ListIngestionJobs"
      ],
      "Resource": "arn:aws:bedrock:REGION:ACCOUNT_ID:knowledge-base/KNOWLEDGE_BASE_ID"
    }
  ]
}
```

## Scoping Notes

- **sagemaker:GetLeaderboard / ListCandidates / GetCandidate** — Scope to the project's leaderboard by replacing `LEADERBOARD_NAME` with its name (the last segment of the `LeaderboardArn`), or use `*` for all leaderboards in the account. All three authorize on the leaderboard ARN carried in the request.
- **sagemaker:DescribeProject** — Needed only when the `LeaderboardArn` is not already in conversation context (Step 1 of the workflow). Replace `PROJECT_NAME` with the project's name, or use `*` for all projects in the account.
- **bedrock:GetKnowledgeBase / ListDataSources / ListIngestionJobs** — Needed only to check whether a RAG candidate's Knowledge Base changed since it was evaluated (`knowledge_base_freshness.py`). All three are reads. Replace `KNOWLEDGE_BASE_ID` with the 10-character ID in the candidate's `RAG_KNOWLEDGE_BASE_ARN`, or use `*` for all Knowledge Bases in the account.
- **Write actions** — The read policy excludes every write. For the confirmed one-run recovery or adding self-scored results, apply the scoped `sagemaker:AddCandidate` statement in § AddCandidate grant to the execution role. `sagemaker:DeleteCandidate`, `sagemaker:CreateLeaderboard`, and `sagemaker:DeleteLeaderboard` have no validated workflow in this reference; see `../overview.md` § Out of Scope.
- **Recovery authorization** — The workflow does not inspect IAM policies. Recovery and adding self-scored results need `sagemaker:AddCandidate` from the scoped grant and `sagemaker:GetCandidate` from `LeaderboardRead`, because `Candidate.create` reads the candidate after adding it, and adding self-scored results reads it back with `get-candidate`. The approved request is the authoritative authorization check; an `AccessDeniedException` from `AddCandidate` stops recovery before the MLflow tag write, and stops adding self-scored results before the next model.
- **Read failures** — If a leaderboard or candidate read fails, the script records the error and returns without continuing the snapshot. Treat that result as unreadable, not as an empty leaderboard, and do not calculate readiness from partial data.

## MLflow app role

Evaluation results reach the leaderboard through the MLflow auto-ingestion plugin, which calls `AddCandidate` as the app role (the `RoleArn` of `describe-mlflow-app`, run as `../../manage-mlflow/overview.md` principle 6 says), so that role, not the caller's, needs `sagemaker:AddCandidate` on the leaderboard. The plugin records its outcome on the MLflow run (`../overview.md` § Verify ingestion is the read of that record), so a missing grant shows when an evaluation job's results do not reach the leaderboard; the Check below can tell before that, and a check the caller cannot run is not a finding about the role.

Run the Check only when the user asks whether the app role has the permission: run unasked, each IAM call the caller is denied leaves an AccessDenied entry in the customer's CloudTrail.

**Check** (read-only): `aws iam simulate-principal-policy --policy-source-arn <app-role-arn> --action-names sagemaker:AddCandidate --resource-arns <LeaderboardArn> --query "EvaluationResults[].[EvalDecision,PermissionsBoundaryDecisionDetail.AllowedByPermissionsBoundary,OrganizationsDecisionDetail.AllowedByOrganizations,MissingContextValues]" --output text`. When the caller lacks `iam:SimulatePrincipalPolicy`, read the role's policy text instead (`<app-role-name>` is the last segment of the role ARN, without its path):

1. `aws iam list-attached-role-policies --role-name <app-role-name>` and `aws iam list-role-policies --role-name <app-role-name>`.
2. Each document: `aws iam get-policy --policy-arn <policy-arn>` for its `DefaultVersionId`, then `aws iam get-policy-version --policy-arn <policy-arn> --version-id <version-id>`; `aws iam get-role-policy --role-name <app-role-name> --policy-name <policy-name>`. The AWS managed `AmazonSageMakerFullAccess` ([reference](https://docs.aws.amazon.com/aws-managed-policy/latest/reference/AmazonSageMakerFullAccess.html), whose document may change: `sagemaker:*` with a `NotResource` list that leaves leaderboards in) and `AdministratorAccess`, attached by their `arn:aws:iam::aws:policy/` ARNs, grant the action and deny nothing, so they count as read when their documents cannot be.
3. With every policy read, the text grants the action when an `Allow` statement covers both `sagemaker:AddCandidate` (`sagemaker:*`, `*` and `sagemaker:Add*` do) and the leaderboard ARN (`*` and `arn:aws:sagemaker:REGION:ACCOUNT_ID:leaderboard/*` do; a `NotAction` or `NotResource` covers everything it does not list) and no `Deny` statement covers both. The text evaluates no conditions, boundaries or SCPs.

Outcomes (one line each, plus the Grant where it applies):

- `allowed`: the permission is in place.
- Granted by the policy text: say so, and that conditions, boundaries and SCPs were not evaluated.
- `implicitDeny` with neither detail `False` and no missing context values, or a policy text with no covering `Allow` and no covering `Deny`: give the user the Grant below.
- `explicitDeny`, an `implicitDeny` whose boundary or Organizations detail is `False`, or a covering `Deny` without a `Condition` in the policy text: report it; the Grant cannot lift it.
- A covering `Deny` with a `Condition` in the policy text, or an `implicitDeny` that lists missing context values: name the statement or the context keys and say the conditions were not evaluated; no Grant (the missing grant may not be the cause), and an evaluation job shows the outcome.
- Cannot check: the caller lacks `iam:SimulatePrincipalPolicy` and a policy read was denied, or a document read failed, so some policy went unread (`AmazonSageMakerFullAccess` grants no IAM policy read, and a Studio execution role seldom has one). That says nothing about what the role may do: report, as a plain fact and not a warning, that the session could not read the app role's IAM policies, so the permission was not checked, and that an evaluation job shows whether it is in place (its results reach the leaderboard, or they do not); hand over neither the simulation command nor the Grant unless the user asks for them, and never call the permission missing. Do not retry a read the caller was denied earlier in the conversation.
- Any other error of the simulation or of a listing: quote it; a `NoSuchEntity` for the role means the role no longer exists.

**AddCandidate grant** (the user applies it; the agent never changes IAM): use this same scoped statement for either principal. Attach it to the MLflow app role to repair automatic ingestion for future evaluations, or to the execution role for the confirmed one-run recovery or adding self-scored results. Save the policy below as `leaderboard-ingestion.json` with the leaderboard ARN filled in, then run `aws iam put-role-policy --role-name <target-role-name> --policy-name LeaderboardIngestion-<LEADERBOARD_NAME> --policy-document file://leaderboard-ingestion.json`. An evaluation job that completed before an app-role grant is not ingested automatically: re-run it, a new job that costs like the first. Undo with `aws iam delete-role-policy --role-name <target-role-name> --policy-name LeaderboardIngestion-<LEADERBOARD_NAME>`.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "LeaderboardIngestion",
      "Effect": "Allow",
      "Action": "sagemaker:AddCandidate",
      "Resource": "arn:aws:sagemaker:REGION:ACCOUNT_ID:leaderboard/LEADERBOARD_NAME"
    }
  ]
}
```

See [Identity and Access Management for Amazon SageMaker AI](https://docs.aws.amazon.com/sagemaker/latest/dg/security-iam.html) for policy guidance.
