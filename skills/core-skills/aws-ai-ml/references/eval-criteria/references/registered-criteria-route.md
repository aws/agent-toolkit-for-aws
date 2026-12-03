# Registered Criteria Route

Use this route when the user's view or change concerns criteria named by a monitoring configuration or an evaluation. Read the named Hub criteria version before using criteria files. Use the overview's verified environment and [criteria-permissions.md](criteria-permissions.md).

Run every Hub command against the verified account and region. Resolve a missing account id silently with `aws sts get-caller-identity --query Account --output text --region <region>` after checking conversation context and project files.

## Read the registered version

Use AWS CLI syntax for the read so the runtime can route it through its available AWS tools.

Parse the hub, content name and version from the ARN, check its account and region against the verified environment, then run `aws sagemaker describe-hub-content --hub-name <hub> --hub-content-type JsonDoc --hub-content-name <content-name> --hub-content-version <version> --region <region> --output json`. Require the returned ARN and `HubContentVersion` to match those coordinates.

For status `Available`, decode `HubContentDocument`, require `SubType: AWS/EvaluationCriteria`, and decode `JsonContent` if it is a string. Then branch on the entity's `SchemaVersion`:

- **`0.1.0`, named by an evaluation, for training, or read for a view:** validate it against [evaluation-criteria-schema.md](evaluation-criteria-schema.md): one benchmark, and use its scorers or public benchmark and its condition levels.
- **`0.1.0`, read for a monitoring configuration's turn-on, criteria switch or quality-bar change:** when § Eligibility for selection finds it eligible, it is a monitoring criteria: use its scorers and `PerSamplePassConditions`. Otherwise return that it is not eligible, and why, to the create or change workflow that asked for this read; Step 1 of `../../model-deployment/references/model-monitoring/create-workflow.md` says what is collected instead.
- **Any other `SchemaVersion`, or none, named by a monitoring configuration:** for a view, show what the document holds. For a turn-on, a criteria switch or a quality-bar change it is not eligible; return that as the bullet above does.
- **Any other `SchemaVersion`, or none, named by an evaluation or for training:** evaluation jobs and training read only v0.1.0, so this criteria cannot be used here. Tell the user, and explain that a v0.1.0 criteria is one public or custom benchmark (a dataset plus the evaluators that score it) with its pass conditions per sample, aggregated, and for the benchmark overall. Offer to author a new v0.1.0 criteria through the overview from Step 1, asking for the evaluation dataset and the evaluators. Its scorer needs an evaluator registered with `output_metrics` (`evaluator-resolution.md`).

For another status, report it through [troubleshooting.md](troubleshooting.md) rather than using its document as criteria.

The entity's `DisplayName` is separate from the ARN's content name. The criteria's identity is its `HubContentName`, fixed at the first import; every version keeps it, and `DisplayName` is only a label. Read an explicit version directly, including `EvalCriteriaVersion` when the ARN has no version segment; a conflict between the two stops the read.

For a versionless ARN without `EvalCriteriaVersion`, use § List the Hub criteria versions below and show the `Available` choices. ⏸ Ask which version to inspect; recommend the highest available version when the conversation has not settled the choice.

An explicit monitoring version is the scheduled evaluation's pin. The unpinned consumer's version selection is unverified, so the inspected version does not prove what monitoring scores. Other readers of the same content name, including future training discovery, may see a later import. A monitoring-only local output path does not isolate a same-name import.

Use the returned ARN verbatim for a pin or undo and the decoded entity for the criteria: constructing an ARN can point the consumer at a version that was never registered. Keep this output private: criteria descriptions may contain prompt text or business details.

For a view request, present the fetched criteria and finish. A change request applies § Eligibility for selection and continues below. Another procedure calling this read receives its result.

On `ResourceNotFound`, verify the approved account and region, then the hub, content name and version. Only a missing version on that verified target can be treated as absent. Any other failed read leaves status unknown: report it through [troubleshooting.md](troubleshooting.md) § Common errors and write nothing. A missing recorded version does not authorize re-import from its retained criteria file; ask the user how to proceed.

### List the Hub criteria versions

Only when a version is unpinned, a new version needs collision checks, or a monitoring configuration is to be switched to another version of this criteria, run `aws sagemaker list-hub-content-versions --hub-name <hub> --hub-content-type JsonDoc --hub-content-name <content-name> --max-results 100 --region <region> --output json`.

1. Follow every `NextToken` with `--next-token <token>`; this operation is not auto-paginated.
2. Sort versions semantically by major, minor and patch. Retain every status for version-number allocation.
3. Apply § Eligibility for selection to the complete listing. A later page is part of the same choice set. For `1.9.0 Available`, `1.10.0 Deleting` and `2.0.0 ImportFailed`, allocate above `2.0.0`; only `1.9.0` can pass selection.

### Eligibility for selection

Before offering or selecting any criteria ARN, including one carried from deployment, read this project's artifacts through `python3 <skill-root>/references/directory-management/scripts/run_log.py list --project-dir <project-dir> --kind artifact` when a project directory exists.

- For each exact ARN, use the latest `remove-evaluation-criteria` outcome after its registration. `deleting`, `deleted` or `unknown` excludes it, even if a criteria file or Hub response remains. A later `failed` outcome permits selection only when its `service_status` is verified `Available` and the removal procedure has established that deletion failed or was rejected. A confirmed deletion needs newly approved registration before selection. Apply this test to Hub-discovered candidates too.
- For project evaluation, exclude a version recorded only under `register-monitoring-criteria`. A later, explicitly approved `register-evaluation-criteria` entry can adopt it as the project evaluation bar.
- For a monitoring configuration's turn-on, criteria switch or quality-bar change, a version is eligible only when its document is a monitoring criteria ([monitoring-criteria-schema.md](monitoring-criteria-schema.md) § Definition) and no `register-evaluation-criteria` entry names that version: such an entry makes it the project's evaluation bar, which monitoring does not take as it is, also when a configuration already reads it. Any other version is not eligible, for a reason to give the user: an evaluation criteria has aggregations and benchmark conditions, which need a whole evaluation run, while monitoring decides each live trace on its own; any other document lacks what that definition requires, such as a `SchemaVersion`. Monitoring with one as it is has no validated workflow here (`../../model-deployment/overview.md` § Out of Scope).
- Require the exact read above to establish an eligible `Available` version.
- Report an intentional removal rather than silently re-importing it. Re-registration requires a new overview Step 5 approval.

## Settle ownership and the change

Define the two choices as **new version** (same Hub content name) and **separate name** (a different Hub content name).

Determine name ownership and exact-version authorship separately, in this order:

1. Use the artifacts just read (`../../directory-management/overview.md` § Run Log). A `register-evaluation-criteria` or `register-monitoring-criteria` entry with `status: registered` and the same ARN hub and content name establishes this project's name ownership. Only an entry with the exact versioned ARN establishes its authorship of that version. A `reused` entry establishes adoption only.
2. When name ownership is not established, run `aws sagemaker list-tags --resource-arn <versionless criteria ARN> --region <region>`. A `sagemaker:project-id` is a name-level ownership hint, not proof of authorship or current lineage membership. Report whether it matches the active project; when the run log is silent, ask the user to confirm ownership before choosing a change. Tags do not establish who imported a particular version. Use the versionless ARN for tags (`../../projects/references/resource-association.md` § Which hub-content ARN carries the tag).
3. ⏸ With no active project, no tag, or a denied tag read, name ownership is unsettled. Report the evidence and error, then ask whether the criteria is the user's to change. A name containing a project id is context, not proof of ownership.

Settle an ownership question before asking about the change. Then collect only the missing decisions, one choice at a time, using conversation context and project files first:

- ⏸ The threshold, and which condition to change if the criteria has several, showing the conditions of the version read above by level and `Name`. The question takes the new threshold itself (and the condition, when several) as its answer.
- ⏸ The prompt condition from the fetched description; otherwise this project's `derive-evaluation-criteria` decision or prompt files (overview Step 0). Missing files alone do not establish `none`; ask if none of these records settles it.

A monitoring change is **monitoring only**: § Eligibility for selection leaves only a monitoring criteria eligible for it, and a monitoring criteria has no benchmark conditions, so it decides no evaluation verdict and does not become the project evaluation bar.

⏸ Recommend from the settled ownership and scope, then confirm. § Read the registered version owns a new version's effect on unpinned readers of the name.

| Name ownership  | Scope                  | Recommend                                                                                          |
| --------------- | ---------------------- | -------------------------------------------------------------------------------------------------- |
| This project    | Project evaluation bar | **New version**                                                                                    |
| This project    | Monitoring only        | **Separate name**; a user may choose **new version** after hearing the unpinned-reader consequence |
| Another project | Any                    | **Separate name**; another project's ownership takes precedence                                    |
| Unsettled       | Any                    | State the evidence, then the user chooses                                                          |

⏸ On **new version**, when a monitoring configuration reads this name unpinned, recommend pinning the version just read and confirm; `../../model-deployment/references/model-monitoring/change-workflow.md` § Changing the quality bar owns that update and its approval. Do not present a completed card with decisions the user has not made.

The change keeps the scorer, its metric names and every condition and aggregation `Name`; only the changed condition's threshold differs. Check the result against [cel-expression-guide.md](cel-expression-guide.md) § Validation Contract. For a request matching the overview's Out of Scope, follow that section before continuing.

Every version of a content name keeps that name's schema. A v0.1.0 criteria never takes a new version under a name whose versions have no `SchemaVersion`: a monitoring configuration reading that name unpinned would receive a document in another schema. When the change would do so, choose **separate name**.

## Choose coordinates and local output

Use the original ARN's hub for either choice. It supplies `[HUB_NAME_OVERRIDE]` for import and `[HUB_NAME]` for read-back, including when it is the AI Registry hub.

- **New version:** keep the ARN's `HubContentName`, the fetched entity's `DisplayName` and its schema version. Use § List the Hub criteria versions to determine a semantic version above all Hub criteria versions and the versions in the selected output directory, then show it on the Step 5 card.
- **Separate name:** the agent derives a new entity name under overview Step 5's naming rule, uses it as the new `HubContentName`, and starts at `1.0.0` or above existing files in the selected directory. Show the name and version on the Step 5 card. Step 6a checks them for collisions before import.

The scope sets the output directory and `[RUN_LOG_STEP]`:

| Scope                  | File                                                                                 | Registration step              | `PROJECT_ID`                             |
| ---------------------- | ------------------------------------------------------------------------------------ | ------------------------------ | ---------------------------------------- |
| Project evaluation bar | `specs/evaluation_criteria_v<version>.json`                                          | `register-evaluation-criteria` | Active project id, or `None` without one |
| Monitoring only        | `specs/monitoring-criteria/<hub>/<content-name>/monitoring_criteria_v<version>.json` | `register-monitoring-criteria` | `None`                                   |

The distinct monitoring filename and registration step leave the project evaluation bar unchanged. Preserve prior files on either path.

Continue at overview Step 5 as an update, with the fetched entity, chosen coordinates, changed condition and output path. Skip its view/update/start-fresh question.

## The Step 5 card

Add only the registered-change details to the overview's compact summary: original → proposed criteria version and changed condition, new version or separate name, hub/output path, and approved scope. Name the ownership evidence and any tag or unpinned-reader consequence settled above; keep their full explanation in the earlier decision step.

A project evaluation bar change affects later project evaluations and future training runs; a running plan keeps the version its `register-evaluation-criteria` entry recorded. Reversibility follows the overview's import/removal statement. Restoring the project evaluation bar requires a separately approved selection or version.

Tag values come from the scope table. A new version does not remove an existing name's project association; whether import replaces its tags is unverified (<https://docs.aws.amazon.com/sagemaker/latest/APIReference/API_ImportHubContent.html>; this may change). Ownership after import uses its run-log entry.

The overview's Step 5 approval applies: finish the turn with this card and wait before writing the new file or import code.

## Registration collisions

Always run overview Step 6a at the chosen coordinates before import. On a matching hit, reuse it and continue at Step 6c. On a different hit:

- **New version:** another import used that version; the agent repeats § List the Hub criteria versions, determines a higher version, and returns to the Step 5 card.
- **Separate name:** the agent determines another name and returns to the Step 5 card.
