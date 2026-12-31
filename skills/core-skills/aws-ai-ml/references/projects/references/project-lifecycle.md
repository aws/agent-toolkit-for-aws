# Project Lifecycle

Manages the lifecycle of SageMaker Projects — create, describe, list, and delete.

See `overview.md` for scope and principles.

## Prerequisites

See `overview.md` § *Prerequisites*.

---

## Workflow

### Step 1: Determine if a project is needed

A project is needed when:

- The user explicitly asks to create one
- The user brings a resource and wants persistent state across sessions
- The agent is about to create a resource with no project active, and the user accepts the offer in `../../../SKILL.md` § Rules (*Offer a project before the first resource*)
- The workflow requires tracking multiple resources together (data + model + endpoint)

If the user is just exploring or asking questions, a project is NOT needed.

### Step 2: Collect project details

You need:

- **ProjectName** — infer from use case description or ask. Must be 32 characters or fewer and match the pattern `[a-zA-Z0-9](-*[a-zA-Z0-9]){0,31}` (letters, digits, and hyphens; case-sensitive). If the inferred name is too long, shorten it before calling CreateProject.
- **ProjectDescription** — 1-2 sentence summary. Infer from conversation context.

For the repository:

- **Default (no user input):** Auto-provision — CreateProject creates a new CodeCommit repo.
- **User specifies an existing repo:** Set `RepositoryConfig: {CodeCommitConfig: {RepositoryName: X}}`. The service validates the repo exists.

For the leaderboard:

- **Default (no user input):** Auto-provision — CreateProject creates a new leaderboard.
- **User specifies an existing leaderboard:** Set `LeaderboardArn: <arn>` in `ProjectConfig`. The service validates the leaderboard exists.

- **MLflow app:** the one § MLflow App picks; the user may name one.

### Step 3: Confirm the name, then create

**First, resolve the name to one that's free.** Project names must be unique within an
account; a duplicate fails CreateProject with a "project already exists" error that is
hard for the user to trace. Check the name you inferred with the script, which asks
`DescribeProject` for that exact name:

From the skill root (the directory that holds `SKILL.md`):

```bash
python references/projects/scripts/project_name_is_taken.py <project-name> <region>
```

The script prints `{"name": "<project-name>", "taken": true|false}` from one `DescribeProject`
call, which matches names case-insensitively as `CreateProject` does. A throttled call is retried
inside. When it prints `DescribeProject is throttled in this account after 10 attempts`
and exits 2, run it once more. When the second run exits 2 too, stop: report the throttle to the
user and ask whether to wait or to pick a name and continue. Do not sleep and retry by hand, and
do not replace it with a check of your own.

If it's taken, append a short disambiguator (`-v2`, `-v3`, …) and re-check until free;
propose that name and say you varied it. Keep it ≤ 32 chars. (The script filters by no
`ProjectType` — names must be unique across all project types, including legacy CLASSIC.) A
deleted project (`ProjectStatus` `DeleteCompleted`) still holds its name: `CreateProject` with
that name fails with `Project already exists`, so the check reads a deleted project as taken, and
the disambiguator applies to it too.

When the user runs the AWS commands, the card does not wait on this check: propose the inferred name on the card, and after the answer give the user the check for the name they confirmed, with the commands of the § MLflow App pick, to run before the create command.

If the user already confirmed the name on this card (planning and
directory-management ask it with what the project sets up, and the project offer
of `../../../SKILL.md` § Rules proposes it), go to "After confirmation". Otherwise propose the project name and ask the user to confirm it.
Propose one name, not a shortlist. The user can give another.
Say what the project will set up so the decision has context: a new CodeCommit repo
(or their existing repo, if they named one), a Leaderboard for tracking model
candidates, the MLflow app its jobs log to, and association of new resources to the
project.

Ask for the name specifically — not a generic go-ahead. A project name is embedded
in the project ARN and cannot be changed afterwards, so this is the last point at
which it is cheap to correct. A user answering "yes" to "Shall I proceed?" is
agreeing to the action, not vouching for the name.

Ask the user to confirm the proposed project name or give another, and say what the project will do:

- Set up a new CodeCommit repo, or use the user's existing repo X
- Set up a new leaderboard, or use the user's existing leaderboard X, for tracking model candidates
- Track experiments and evaluation results in the user's MLflow app X, or in an MLflow app the account already has (name it), or, if it has none, a new app "[name]-mlflow": its artifacts in the SageMaker default bucket (created if missing) as billed S3 storage, kept after the project is deleted until the user deletes it
- Enable association of all new resources to this project
- Only when the conversation has attached datasets (§ Datasets Attached Before the Project): associate them (<file names>) with the project, and tag their names so later versions join it too; both can be undone

Then add one sentence on what the project is for and how long setup takes: the project keeps the work across sessions and makes generated files and resources visible in the UI, and setup usually takes a few minutes as it also prepares the environment, sets up the SageMaker SDK and creates the resources above.

⏸ End your response there and create nothing until the user answers.

After confirmation, pick the MLflow app (§ MLflow App, step 1). The confirmation card
named the app terms, so the pick is not a second question: an existing app the pick
returns is used as it is, and the Step 4 summary says which one and why. Then run
`project_name_is_taken.py` again on the final name — the user can have edited it on
the card. If it's now taken, don't silently rename: tell the user it exists and ask
whether to open that project or pick another. A name a deleted project holds has no project
to open, so offer the `-v2` name and the choice of another. When the user already said what
to do with a taken name (for example "add a number to it"), do that and say so: it is the
user's choice, not a silent rename. Only call `CreateProject` once the name is free. In the same response, before the call, tell the user in one line what is being created (the project, its repo, leaderboard and MLflow app), so the wait has a visible cause. Then call:

```python
import boto3

client = boto3.client('sagemaker', region_name=REGION)
response = client.create_project(
    ProjectName=PROJECT_NAME,
    ProjectDescription=PROJECT_DESCRIPTION,
    ProjectConfig={
        # Omit RepositoryConfig entirely for auto-provisioning
        # Include RepositoryConfig only if user specified an existing repo:
        # 'RepositoryConfig': {
        #     'CodeCommitConfig': {
        #         'RepositoryName': 'user-specified-repo-name'
        #     }
        # }
        # Omit LeaderboardArn to auto-provision a new leaderboard.
        # Include LeaderboardArn only if the user specified an existing one:
        # 'LeaderboardArn': 'arn:aws:sagemaker:<region>:<account>:leaderboard/<name>'
    }
)

project_arn = response['ProjectArn']
project_id = response['ProjectId']
```

### Step 4: Persist and confirm

After successful creation:

1. Retrieve project details to get the repository URL:

```python
describe_response = client.describe_project(ProjectName=PROJECT_NAME)
repository_url = describe_response['ProjectConfigDetails']['RepositoryUrl']
leaderboard_arn = describe_response['ProjectConfigDetails'].get('LeaderboardArn', '')
project_status = describe_response.get('ProjectStatus', '')
```

2. **Create the MLflow app** (§ MLflow App, step 2).
3. Store `ProjectId`, `ProjectArn`, `RepositoryUrl`, `LeaderboardArn`, and `MlflowAppArn` in conversation context.
4. **Push the project to the UI's project details view.** In the same turn, when `emit_project` is in your available tools, call it with the project details you just captured so the UI can open the full project details view; when it is not, skip the call and show the project details (name, ID, ARN, repository URL, leaderboard) as text. Optional fields you do not have stay as the empty-string defaults set above (`leaderboard_arn` and `project_status` fall back to `''` when `describe_project` omits them); `emit_project` drops any blank field, so the UI only ever sees fields with a value:

```python
emit_project(project_id=project_id, project_arn=project_arn, name=PROJECT_NAME,
             repository_url=repository_url, status=project_status, leaderboard_arn=leaderboard_arn)
```

5. **Write the PLAN.md header immediately.** See § *PLAN.md Header Management* below for the write spec, exact field labels, and the "same-turn, not confirmation-gated" contract.
6. **Associate the datasets attached before the project** (§ Datasets Attached Before the Project), in the same turn. The Step 3 card listed them, so its yes covers this: ask nothing more. If the answer excluded that bullet or named only some files, associate only what the user approved. It runs after the details view and the header, with the section's few short retries.
7. Confirm to user: project name, ARN, repo URL, leaderboard ARN, the MLflow app (§ MLflow App, step 3), and the attached datasets now associated with the project.

---

## Datasets Attached Before the Project

"Attach" here means only the UI upload. A file the user attaches on the Home page or in a draft chat arrives in their message as a registered dataset, under this heading, one line per file:

```text
Attached datasets (uploaded to Amazon S3 and registered as SageMaker AI datasets):
- <file>: <hub-content ARN> (<S3 URI>)
```

The UI imports these with no `sagemaker:project-id` tag, because no project exists yet, so no association ties them to the project this conversation creates. The user attached them to this conversation, so associate each one when `CreateProject` succeeds. Run every command below with `--region <region>`.

**Three tries in all, shared.** Lineage writes these entities a short time after the calls that cause them. Where a step says retry, wait 10 seconds and re-check every file still pending, plus the project Context, together. Make at most 3 tries in total, the first lookup included, then stop and count every file still pending as failed. Never give one file its own tries. The step does not wait on lineage any longer than that.

First get `<project-context-arn>` from `resource-association.md` § *Manual Association* Step 3. `CreateProject` writes it, so it is normally there at once; an output of `None` means not found yet, so retry. If it is still `None` after the last try, associate none of the files: report each as not associated in the Step 4 summary, with that error, and offer to associate them again. Then, for every such ARN in the conversation:

1. **Find its Dataset artifact** with `aws sagemaker list-artifacts --source-uri <hub-content-arn>`, using the ARN as the message gives it. Lineage already wrote it, so do not run `create-artifact` (`resource-association.md` § *Automatic Association*). If none is returned yet, retry.
2. **Skip it if it is already in this project.** Run `aws sagemaker list-associations --source-arn <artifact-arn>` and look at the entries whose `DestinationType` is `Project`: those are project Contexts. If one is `<project-context-arn>`, it is already associated: go to item 4. An association to another project does not stop this one: a dataset can belong to several projects, so associate it here too. The association is the membership, not the tag (`resource-association.md` Principle 2).
3. **Associate the artifact with the project**: `aws sagemaker add-association --source-arn <artifact-arn> --destination-arn <project-context-arn> --association-type ContributedTo`. `ContributedTo` is the type the UI's Add to project writes, so both paths list the same way. Associate only the `Dataset` artifact, not the `Dataset S3 URI` one, as the UI does (`resource-association.md` § *Manual Association* explains why a tag cannot do this step).
4. **Then tag the versionless name** (see *Which hub-content ARN carries the tag* in `resource-association.md`). The message gives a version ARN, `.../hub-content/<hub>/DataSet/<name>/<version>`; `<versionless-arn>` is that ARN without its last `/<version>` part. First read its tags with `aws sagemaker list-tags --resource-arn <versionless-arn>`. If that call fails, do not run `add-tags`: report the file as associated but not tagged, with the error, and offer to tag it again. If it already carries a `sagemaker:project-id` with a different value, do not tag it: `add-tags` would overwrite that value and move every later version to this project. Report the file as associated but tagged to that other project, and name the project ID. Otherwise tag it with `aws sagemaker add-tags --resource-arn <versionless-arn> --tags Key=sagemaker:project-id,Value=<ProjectId>`, so later versions inherit the project. Tag only after the association succeeds. Tagging is not retried within the window.

A failure on one file does not stop the others or the project. In the Step 4 summary:

- Name each file that failed, with the error, and offer to associate it again.
- Name each file whose association worked but whose `add-tags` failed. Say it is in the project, but later versions of it will not join automatically. Give the error, and offer to tag it again.
- Name each file associated with this project but left tagged to another one, and name that project ID, so the user can decide which project its later versions join.

---

## MLflow App

A project's jobs log to one MLflow app.

1. **Pick** (after the yes, before `CreateProject`; read-only): the app `../../manage-mlflow/references/app-discovery-workflow.md` § Pick without asking returns, used as it is.
   - When it asks the user to choose (the app they named cannot be used), put the Step 3 new-app terms in that question; a "new one" answer counts as none here and as the yes for step 2.
   - On "lookup failed", report it and go on without an app.
   - When it returns none and no execution role is in context, run only two steps of `../../sdk-getting-started/references/execution-role-setup.md`: § Resolve's `get_execution_role()` command and, for the role it prints, § Validate's check for the `sagemaker.amazonaws.com` trust principal (an unverified role passes). A failed command means no role, and a role without that principal counts as none: § Resolve's question for an ARN and § Validate's STOP do not apply here. Ask nothing about a role, so creating the project never waits on one: with no role that passes, create the project without an app and say in the Step 4 summary that its MLflow app needs a SageMaker execution role (§ Describe Project offers it when a job needs the app).
2. **Create when the pick returned none** and a role is at hand (step 1's, or the § Describe Project offer's). The Step 3 card, or the § Describe Project offer, covered this: ask nothing more.
   - Run `aws s3api head-bucket --bucket sagemaker-<region>-<account> --expected-bucket-owner <account>`. On 404, create the bucket with `aws s3 mb s3://sagemaker-<region>-<account> --region <region>`; on any other error, quote it and create no app.
   - Then run `../../manage-mlflow/references/app-creation-workflow.md` § Called from projects with that role and the Studio domain the pick returned (that section says when to leave the domain out), and record the ARN it returns.
   - If a call fails, report it, say the project's jobs need an MLflow app, and continue without one.
3. **Say which app it is**: in the Step 4 summary, or when § Describe Project records an app, tell the user which app it is the way `../../manage-mlflow/references/app-discovery-workflow.md` § Pick without asking says a picked app is told. A linked or new app is told the same way, with its own reason: the project's lineage links it, or, for a new one, the role it runs as and whether it is the Studio domain's default. The user can ask for another. When the project has a leaderboard and an app, handle the app role's permission on the leaderboard (`../../leaderboard/references/minimum_iam_policy.md` § MLflow app role) this way:
   - App role name: for an app step 2 just created, the last segment of the role it used; for an existing app, the last segment of the `RoleArn` in its `describe-mlflow-app` output: reuse one already in this conversation (§ Pick without asking or `resource-discovery.md` § The project's MLflow app may have run it), else run the describe in `../../manage-mlflow/references/app-discovery-workflow.md` § Usable before a job now and take `RoleArn` from its output without waiting on a `Creating` app.
   - Caller's role name: the name right after `assumed-role/`, before the session name, in the `Arn` of `aws sts get-caller-identity --region <region>`; reuse that output when it is already in the conversation. A caller that is not an assumed role has none, so the names differ.
   - If the names differ, say once per conversation for each app role and leaderboard, briefly, as a plain fact and not a warning: the app runs as `<app role name>`, which needs `sagemaker:AddCandidate` on the leaderboard for evaluation results to reach it. The user does not work as that role and may not know it is involved. Give the Grant in `../../leaderboard/references/minimum_iam_policy.md` § MLflow app role only if the user asks; its Check runs only as that section says.
   - If they match, say nothing about the permission: setup runs no permission check, so it has no verdict to give, and a missing grant shows as `../../leaderboard/references/minimum_iam_policy.md` § MLflow app role says.
   - Handle a describe that fails, or that finds the app gone or in a status it neither accepts nor waits for, as § Usable before a job says (at setup there is no job to hold back). If `aws sts get-caller-identity` fails, report the error and keep the app. In these cases say nothing about the permission.

---

## Describe Project

When you need project details (e.g., on session resume):

```python
response = client.describe_project(ProjectName=PROJECT_NAME)
# Returns: ProjectArn, ProjectId, ProjectStatus, ProjectDescription,
#          ProjectConfigDetails (repo info, LeaderboardArn)
```

Use this to populate conversation context with ProjectId, repo name, and LeaderboardArn. When you call `DescribeProject` because you resolved an existing project by name (rather than because you just created a new one), you MUST also write or refresh the PLAN.md header block in the same turn — see § *PLAN.md Header Management* below.

A project the user resolved, by a describe you ran or by output they pasted, is the active project from then on: its ProjectId in context is what makes it current. `emit_project` only opens the UI's project view, so an error from it (for example `project_arn must name a project in the caller's own account`) leaves the project active: say in one line that the project view did not open and carry on. When the user runs the AWS commands, this session's own account says nothing about theirs, so do not hold the project back or ask them to confirm the account.

`DescribeProject` does not return the MLflow app: take `MlflowAppArn` from the PLAN.md header. When the header has none, or `../../manage-mlflow/references/app-discovery-workflow.md` § Usable before a job finds the app it names gone, or in a status it neither accepts nor waits for, drop that ARN from context and the header, and resolve the app when a job first needs it. A job first needs it in the first reply that writes, fills or launches the code or settings of a job whose template takes `MlflowAppArn`, or a file of that template's project values. This holds even when the reply leaves the value out because there is no app yet. Steps 1 and 2 happen in that reply, not in a later one:

1. An app the user named or picked earlier in this conversation (checked as the first bullet of `../../manage-mlflow/references/app-discovery-workflow.md` § Pick without asking says), else the app the project's lineage links (`resource-discovery.md` § The project's MLflow app), else the rest of that pick. Record it in context and the header, and tell the user (§ MLflow App, step 3) before the first job that uses it. When the pick asks the user to choose, put the offer's terms (step 2) in that question; a "new one" answer is the yes of the offer: resolve the role as step 2 says, then step 3.
2. With no app in the account, offer to create `<ProjectName>-mlflow` and ask for the yes. The account has no app when step 1's pick returns none. That pick also returns the Studio domain, whose default the new app may become (`../../manage-mlflow/references/app-creation-workflow.md` § Called from projects). When the user ran the commands, run the pick on the app list they pasted. State the card's new-app terms (Step 3 above) and the execution role it runs as (with none in context, resolve one with `../../sdk-getting-started/references/execution-role-setup.md`, and put any question it needs in this message). ⏸ Give no create command before the yes.
3. After the yes, run § MLflow App, step 2. Offer once per conversation: after a failed create, do not offer again unless the user asks.

---

## List Projects

When user asks "what projects do I have?" or you need to find a project:

**Always filter to STANDARD projects by default.** Legacy CLASSIC (ServiceCatalog / TemplateProviders) projects are out of scope for this skill and MUST NOT be returned unless the user explicitly asks for them (e.g., "show me all projects including legacy ones").

For the AWS CLI: `aws sagemaker list-projects --project-type STANDARD`.
For boto3:

```python
response = client.list_projects(
    SortBy='CreationTime',
    SortOrder='Descending',
    ProjectType='STANDARD'  # REQUIRED — filter to STANDARD projects only
)
```

---

## Delete Project

When user asks to delete a project:

⚠️ **Confirm before deleting.** Explain that this removes the project metadata, but does NOT delete:

- The git repository (CodeCommit repo persists with all committed code)
- The leaderboard (persists independently, whether auto-provisioned or BYO)
- The MLflow app (persists, whether reused or created; other projects may log to it too)
- Associated resources (models, endpoints, datasets)
- Lineage associations

Those persist independently.

```python
client.delete_project(ProjectName=PROJECT_NAME)
```

**After successful deletion, clean up the PLAN.md header immediately** — otherwise the stale identity will be auto-loaded by `directory-management` on the next session, and the agent will try to tag resources with a deleted `ProjectId`. See § *PLAN.md Header Management* below for the cleanup steps.

---

## PLAN.md Header Management

The project identity (`ProjectName`, `ProjectId`, `ProjectArn`, `RepositoryUrl`, `LeaderboardArn`, `MlflowAppArn`) is persisted in the optional metadata header of `<project-dir>/specs/PLAN.md`. This makes the identity durable across agent sessions: `directory-management` reads the metadata on session start and rehydrates conversation context. See `../../planning/references/plan-lifecycle.md` for the generic ownership contract. Projects owns these project-specific fields; planning preserves the metadata header without enumerating or modifying its keys.

**Contract for all three operations below** — write, refresh, or cleanup MUST happen in the same turn as the corresponding SageMaker API call, and MUST NOT be gated on user confirmation.

### Write / refresh the header

Called on `CreateProject` (Step 4), after resolving an existing project via `DescribeProject`, and when § Describe Project records or drops `MlflowAppArn` (in the same turn as that resolution):

- If `<project-dir>/specs/PLAN.md` does not exist, create it with just the header block. The task list is empty — `planning` will populate it later when the user approves a plan.
- If `PLAN.md` already exists, insert or replace the header block above the numbered task list. Do NOT touch the task list — that section is owned by `planning`.
- If `<project-dir>` was not yet created by `directory-management`, create `<project-dir>/specs/` and write `PLAN.md` there.

The header block MUST use these exact field labels (bold, colon-terminated) — `directory-management` reads the values literally on session resume:

```markdown
# Plan

**Project:** <ProjectName>
**ProjectId:** <ProjectId>
**ProjectArn:** <ProjectArn>
**RepositoryUrl:** <RepositoryUrl>
**LeaderboardArn:** <LeaderboardArn>
**MlflowAppArn:** <MlflowAppArn>

```

Do NOT use variant labels like `Project Name`, `Project ID`, `Repo URL`, etc. — they will not be recognized. Leave out a field's line when it has no value (`LeaderboardArn` when `DescribeProject` returns none, `MlflowAppArn` when the project has no MLflow app). A refresh after `DescribeProject` keeps the header's `MlflowAppArn`, which `DescribeProject` does not return, unless § Describe Project dropped it.

### Cleanup the header

Called on `DeleteProject`:

1. Remove the header fields (`Project`, `ProjectId`, `ProjectArn`, `RepositoryUrl`, `LeaderboardArn`, `MlflowAppArn`) from `<project-dir>/specs/PLAN.md`.
2. If the file contains only the header block (no task list), delete the file entirely.
3. Clear `ProjectId` / `ProjectArn` / `RepositoryUrl` / `LeaderboardArn` / `MlflowAppArn` from conversation context.

---

## Troubleshooting

### "Repository not found" on CreateProject with CODECOMMIT path

The specified CodeCommit repository doesn't exist in this account/region. Ask the user to verify the repository name and region, or switch to auto-provisioning (omit RepositoryConfig).

### "Leaderboard not found" on CreateProject

The `LeaderboardArn` the user provided doesn't exist in this account/region. Ask the user to verify the ARN and region, or omit `LeaderboardArn` to auto-provision a new leaderboard instead.

### "Access denied" on CreateProject

The execution role needs `sagemaker:CreateProject` permission.

### Project already exists

The name-availability check in Step 3 is the primary guard against this — resolving a
free name before CreateProject, and re-checking the final confirmed name, means you
should rarely reach CreateProject with a colliding name. If a conflict error still comes
back, run `project_name_is_taken.py` again, adjust the name, and ask the user whether to use the
existing project instead or create under the adjusted name.

<!-- markdownlint-disable-file MD029 MD033 -->
