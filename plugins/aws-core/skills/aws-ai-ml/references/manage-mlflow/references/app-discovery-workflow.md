# App Discovery Workflow

Discovers existing MLflow apps in the user's account and helps them select one.

> **IMPORTANT:** Use only the MLflow **App** APIs (`ListMlflowApps`, `DescribeMlflowApp`, `CreateMlflowApp`, etc.). Do NOT use the legacy MLflow **Tracking Server** APIs (`ListMlflowTrackingServers`, `CreateMlflowTrackingServer`, `DescribeMlflowTrackingServer`, etc.).

## Steps

1. Run `aws sagemaker list-mlflow-apps --region <region> --output json --query 'reverse(sort_by([Summaries][], &CreationTime))'` (`../overview.md` principle 6). The query sorts the list newest first and returns an empty list when the response has no apps; it needs `--output json`, because with text output the CLI runs a query once per page. For a list fetched without the query, assume no order: Step 3 ranks it.
   - **Throttle.** On a `ThrottlingException` ("Rate exceeded") from `list-mlflow-apps`, `describe-mlflow-app` or `create-mlflow-app`, report it and offer to run the command again after a short wait. Do not retry in a loop: the CLI has already retried.

2. **Filter results:**
   - Show apps with status `Created`, `Updated`, `Creating`, `Updating`, or `UpdateFailed`
   - Exclude apps with status `Deleting`, `CreateFailed`, `DeleteFailed`, or `Deleted`

3. **Rank results.** List summaries carry no default flag, so find the defaults by filtering the same command:
   - The Studio domain's default: `--default-for-domain-id <domain-id>`. The domain comes from `aws sagemaker list-domains --region <region>` (`../overview.md` principle 6): when exactly one domain is `InService`, that is the Studio domain. With none or several, or when the call fails (report the error once), the domain is unknown: skip this filter.
   - The account default: `--account-default-status ENABLED`
   - Then the rest, newest first: compare their `CreationTime` values, whatever their names suggest and whatever order a list shows them in

4. **Present to user:**
   - Show: name, ARN, status, MLflow version, creation time
   - If exactly one ready app (`Created` or `Updated`): suggest it directly — "You have one MLflow app: {name}. Use this one?"
   - If multiple ready apps: present the apps (name, ARN, status) and ask the user to choose one
   - If zero apps found: inform user — "No MLflow apps found in {region}. Would you like me to create one?"
   - If the only apps are `Creating`, `Updating`, or `UpdateFailed`: present them with their status; the user may pick one (a `Creating` app: see Edge Cases) or create a new one

## Edge Cases

- **App in `Creating` status:** Inform user it's still provisioning. Offer to wait (poll with `aws sagemaker describe-mlflow-app --arn <arn> --region <region>` until `Created`) or pick another app.
- **All apps are `CreateFailed`:** Suggest creating a new one rather than troubleshooting failed apps.
- **Wrong region:** If user expected to find an app, ask if they want to check a different region before offering to create.

## Pick without asking

Picks an app without presenting the list; asks only when an app the user named cannot be used:

- An app the user named or picked earlier in the conversation: by ARN, check it with `aws sagemaker describe-mlflow-app --arn <arn> --region <region>`; by name, find it in the Step 1 list. If it is not found, or its status is not one Step 2 shows, report why and ⏸ ask the user to choose another app from the Step 1 list or a new one (for a new one, return none). If the describe call itself fails, report the error and return "lookup failed".
- Otherwise the first app in the Step 3 order whose status is `Created` or `Updated`, else the first that is `Creating`, `Updating`, or `UpdateFailed`.
- No app in a status Step 2 shows: return none. If the list call itself fails, report the error and return "lookup failed", which is not "none".

Run the Step 3 domain lookup even when the list is empty: a new project app may become that domain's default (`app-creation-workflow.md` § Called from projects). Return the app's name, ARN and status, why it was picked (named, domain default, account default, or, for one of the rest, newest ready app, or newest app when no app is ready), and the Studio domain ID, or that the domain is unknown.

The user saw no list. Unless the calling step says what to show for the app, the caller tells them which app it is: its name, its ARN verbatim and that reason, and, for a default or the newest, that other work in the account may log to it too.

## Usable before a job

Training and evaluation jobs are rejected while their MLflow app is still being created, so before the first job in a conversation that logs to an app, read its status with `aws sagemaker describe-mlflow-app --arn <arn> --region <region>`:

- `Created`, `Updating`, `Updated` or `UpdateFailed`: usable, a wider set than the ready apps of Step 4; submit.
- `Creating`: tell the user the job waits for the app and poll every 15 seconds; after 10 minutes, tell the user, submit nothing, and offer to keep waiting or to submit later.
- Any other status, or the app is not found: tell the user; the caller resolves another app (for a project, `../../projects/references/project-lifecycle.md` § Describe Project).
- The describe call itself fails: report the error, keep the app, and submit nothing.
