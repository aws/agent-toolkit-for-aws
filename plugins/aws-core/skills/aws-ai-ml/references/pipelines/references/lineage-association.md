# Lineage association

Why every template that starts an execution ends with a lineage cell, and what that cell does.

## The gap this closes

A pipeline execution cannot carry tags, and automatic lineage does not record it. So every script that calls `pipeline.start()` in a project ends with the lineage cell below, placed after `start()`. Without it the project lists the jobs but not the run. Do not drop the cell when you shorten a template, and add it to a script you build without one.

## Why it is client-side code and not a step

Do not move the association into a `LineageStep`, because a failed run would never reach it. Run it after `start()` with a plain `Session`, not the `PipelineSession`.

## The call

`AddAssociation` accepts only lineage entity ARNs (`Artifact`, `Context`, `Action`, `Experiment`, `ExperimentTrialComponent`), and an execution ARN is not one. So:

1. **Wrap the execution in an `Artifact`** whose `source_uri` is the execution ARN, with `ArtifactType` `PipelineExecution`. Each `start()` returns a new ARN, so this gives one Artifact per run, findable with `Artifact.list(source_uri=execution.arn)`. Leave `ArtifactName` unset, because it must be unique in the account and region and a fixed name collides on the second run.
2. **Associate it with the project's lineage `Context`.** The Context is keyed by the project **ARN**, not the project id: `Context.list(source_uri=PROJECT_ARN, sagemaker_session=...)` from `sagemaker.core.lineage.context`. ListContexts accepts only one of `SourceUri` and `ContextType`.

```python
Association.create(
    source_arn=execution_artifact.artifact_arn, destination_arn=project_context_arn,
    association_type="ContributedTo", sagemaker_session=lineage_session,
)
```

**Direction and type.** The run's Artifact is the source, the project Context is the destination, and the type is `ContributedTo`, as in `../../projects/references/resource-association.md` § _Manual Association_, step 4. Reversing the two ARNs puts the run where discovery does not look.

## Two things to get right

**Skip the block when no project is active** (`../overview.md` workflow step 8). An unknown project id or ARN is filled as `""`. The cell runs only when both are set and neither is still a `[...]` placeholder; otherwise it prints `Skipping project association: project id or ARN not set.` and the watch cell still runs. Tell the user the run is not linked to the project.

**Report a missing or ambiguous Context.** If more than one Context matches, the cell warns and uses the first, so tell the user which one it used. If `Context.list` returns nothing, the run is live and correct but unattributed, and will not appear in the project's resource list until it is associated. Say so rather than passing silently. If a lineage call raises, the cell prints the error and the watch cell still runs, so pass that message on to the user.
