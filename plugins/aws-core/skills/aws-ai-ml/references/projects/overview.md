# Projects

Manages SageMaker Projects — the persistent unit of work for a model customization workflow. Handles project lifecycle, resource association via Lineage, and resource discovery.

## Scope

This reference covers STANDARD projects (created via ProjectConfig). It does NOT cover legacy CLASSIC projects (ServiceCatalog or TemplateProviders paths).

A project provides:

- A git repository (CodeCommit auto-provisioned, or BYO existing CodeCommit repo) for persistent agent context
- A Leaderboard for tracking model candidates (auto-provisioned, or BYO existing leaderboard ARN)
- The MLflow app its jobs log to (an existing one, or one created with the project)
- Lineage-based resource tracking — a resource belongs to the project when its lineage node carries an association to the project's Lineage Context; tagging it `sagemaker:project-id` is what gets that association written automatically. A resource can hold a correct tag with no association behind it, and in that state it is not in the project — decide membership by reading the association on the lineage node, never from the tag's presence (see `references/resource-association.md`)

**Out of scope:**

- Legacy CLASSIC project creation
- Model training, evaluation, or deployment (handled by their respective skills)

## Prerequisites

- AWS credentials available (boto3 session)
- Region known from conversation or environment

---

## Principles

1. **Auto-load on session resume.** When directory-management loads a PLAN.md whose header contains a ProjectId, that identity is already active — surface it to the user without waiting for them to ask. If more detail is needed than what the header carries (full Description), call `DescribeProject` on demand.
2. **Guide, don't interrogate.** Infer project name and description from conversation, but always confirm before creating a project.
3. **Confirm before mutating.** Summarize what will be provisioned and get user approval before CreateProject or DeleteProject.
4. **Don't ask permission to tag.** When a project is active, always include `sagemaker:project-id` tag on created resources. The user opted in by creating/selecting the project.
5. **Discover resources only on demand.** Do not query Lineage for associated resources unless the user asks (the one exception is `references/resource-discovery.md` principle 4). Resource discovery is expensive and not always needed.

---

## Workflow

### Step 1: Determine intent

Based on what the user wants, load the appropriate reference:

| User intent | Reference |
|---|---|
| Create, describe, list, or delete a project | `references/project-lifecycle.md` |
| Associate a resource with a project (tagging or explicit) | `references/resource-association.md` |
| Discover what resources are in a project, or whether one resource is | `references/resource-discovery.md` |
| Trace one result back to the inputs it consumed, at version granularity | `references/resource-discovery.md` § *Result provenance* |
| Commit and push project files to the project repo, or see and pull in what teammates pushed | `references/git-sync.md` |

**This table is binding for the intents it lists.** When the request is one of them, read the reference named here and answer from it. A planning reference or a plan template does not substitute for it, and neither does `eval-criteria` for a question about which bar a run used — that is the last row's provenance question.

### Step 2: Follow the reference workflow

Read the selected reference file and follow its instructions.

---

## Determining the Active ProjectId

On every turn where a resource-creating skill would run (finetuning, model-deployment, etc.), the agent MUST determine whether a SageMaker Project is active before generating any `Create*` call. Before the first such call in a conversation, follow § *Offering a project* below.

The active ProjectId lives in **conversation context**. It gets there in three ways:

1. **Fresh project this session** — the agent called `CreateProject` earlier in the conversation, and the response (which includes `ProjectId`) is in the transcript.
2. **User named an existing project this session** — the agent called `DescribeProject(ProjectName=...)` earlier in the conversation to look it up, or the user pasted its output. Either way, follow `references/project-lifecycle.md` § Describe Project in that reply.
3. **Loaded from PLAN.md on session start** — the `directory-management` skill scans for `*/specs/PLAN.md` at session start; when it loads a `PLAN.md` whose header contains a `ProjectId:` field, that value is now in conversation context.

If none of the above applies, operate without project context (no `sagemaker:project-id` tag on `Create*` calls, no Lineage association) when the project offer is not outstanding: the user declined it earlier in this conversation, or § *Offering a project* (*When*) does not cover the request.

### Offering a project

`../../SKILL.md` § Rules points here. The offer nudges the user toward a project; it never forces one.

- **When.** Before the first call in a conversation that creates a project-trackable SageMaker resource: a training, tuning, evaluation, processing, transform, data-preparation, or recommendation job; a dataset, evaluator, or other hub content; a model or model package; an endpoint, endpoint configuration, or inference component; a monitoring configuration; a pipeline or pipeline execution; an MLflow app; a Lambda reward or scorer function. Not for shared or untracked infrastructure (Studio domains, spaces, and apps; benchmark jobs; CloudWatch alarms and SNS topics; S3 objects; Athena queries), read-only, describe, or diagnostic requests, or resuming a run launched earlier.
- **Due.** The offer is due when no project is active (above) and the user has not answered it earlier in this conversation.
- **Where.** In the owning reference's first `⏸` approval before the create call, in the same message. When that reference has none before the call, the offer is its own stop: ask it and wait before creating the resource. The owning reference is loaded first, because asking before it skips that reference's own gates and the inputs they collect.
- **What it says.** One line on what a project gives: the resources are tracked together, with a leaderboard and MLflow, and show in the project view. Propose a project name, checked free, and what the project sets up, both as `references/project-lifecycle.md` Step 3 says, so that accepting also confirms the name. For the existing-project option, list projects as `references/project-lifecycle.md` § *List Projects* says, and offer them by name.
- **Answer.** A project is accepted only by an answer that addresses it: the proposed name, another name, or an existing project. A bare yes to the host checkpoint approves that checkpoint only: ask the project part again on its own before the create. Accepting runs `references/project-lifecycle.md`. Continuing without a project is always valid: create the resource without the `sagemaker:project-id` tag, and do not offer again in this conversation, including in `directory-management`. A capability that cannot run without a project says so in the offer and stops when the user declines.

### PLAN.md as the persistence mechanism

For a project to survive across agent sessions, its identity is persisted in the `PLAN.md` header block. The `projects` skill writes/refreshes the header on `CreateProject` and `DescribeProject`, and cleans it up on `DeleteProject`. This guarantees the project identity is durable from the moment it is created, regardless of whether the user ever engages the planning flow.

- See `references/project-lifecycle.md` § *PLAN.md Header Management* for the project-specific fields, format, and write/cleanup steps.
- See `../planning/references/plan-lifecycle.md` for the generic ownership contract: capabilities own the metadata they write, while planning preserves all metadata and owns only the numbered task list.

**Cross-skill tag contract:** before generating a resource-creation call for a SageMaker resource, consuming skills check conversation context for a ProjectId and — if present — include the `sagemaker:project-id` tag. Tag key casing depends on the API surface — see `references/resource-association.md` § *Tag key casing* for the exact shapes.

**Cross-skill MLflow contract:** a job that logs to MLflow uses the active project's `MlflowAppArn`.

- It comes from project creation or the PLAN.md header; a project active without one resolves it first (`references/project-lifecycle.md` § Describe Project).
- Before the first such job in a conversation, check the app and wait while it is being created: `../manage-mlflow/references/app-discovery-workflow.md` § Usable before a job.
- With no app, a training job that names none leaves the choice to the SageMaker Python SDK: it honors no default (its default checks read list summaries, which carry no default flag) and takes the first ready app in whatever order the service returns them, which may not be the newest, else a new app, with the SageMaker default bucket if missing, that outlives the job; none if its lookup fails. Say so before the job starts.
