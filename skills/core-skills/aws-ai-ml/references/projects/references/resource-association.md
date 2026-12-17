# Resource Association

How resources get associated with a SageMaker Project. Covers both automatic tagging (new resources) and explicit association (existing resources).

## Scope

This reference defines:

- The tagging contract that ALL skills must follow when a project is active
- How to manually associate existing resources via Lineage AddAssociation
- The cross-skill contract for tag propagation

**Out of scope:**

- Creating projects (see `project-lifecycle.md`)
- Discovering what's already associated (see `resource-discovery.md`)

---

## Principles

1. **Tag automatically, associate explicitly.** New resources get tagged at creation time (zero user effort). An explicit AddAssociation call is for the cases the tag cannot reach — see § *Manual Association*.
2. **Membership is the association, not the tag.** A resource is part of a project when its lineage node carries an association to that project's Lineage Context; that association is the only thing that counts. The `sagemaker:project-id` tag is how the association gets written automatically — it is not the membership itself, and a resource can hold the tag with no association behind it. To check whether a resource is in a project, read the association on its lineage node rather than looking for the tag (see `resource-discovery.md`).
3. **Don't ask permission to tag.** When a project is active in conversation context, apply § Automatic Association, including its monitoring-only criteria exception. The user already opted in by creating/selecting the project.

---

## Automatic Association (New Resources)

When a project is active (ProjectId in conversation context — see `overview.md` § *Determining the Active ProjectId*), the tag MUST be included on SageMaker resource-creation calls such as training jobs, endpoints, models, processing jobs, evaluation jobs and hub content. The monitoring-only criteria scope is the exception; its tagging decision is owned by `../../eval-criteria/references/registered-criteria-route.md` § Choose coordinates and local output.

**Tag:**

```
Key: sagemaker:project-id
Value: <ProjectId>
```

**Tag key casing — depends on the API surface.** The correct dict shape is NOT the same everywhere (the same rule holds for every template's `TAGS` slot, which carries the user's own tags and any tag your instructions say a created AWS resource must carry, without repeating a key the template already sets):

- **v3 SDK typed objects** — `SFTTrainer` / `DPOTrainer` / `RLVRTrainer` / `RLAIFTrainer` and `ModelTrainer` (via `tags=`) — validate tags through `sagemaker.core.shapes.Tag`, whose fields are **lowercase** `key` / `value`. Use `{"key": "sagemaker:project-id", "value": PROJECT_ID}`. Passing `{"Key": ..., "Value": ...}` raises a pydantic `ValidationError` at create time (missing required `key`/`value`, plus forbidden extras).
- **`ModelBuilder.deploy(tags=…)`** is the exception: use `{"Key": "sagemaker:project-id", "Value": PROJECT_ID}`. With the lowercase shape, deploying a JumpStart model raises `KeyError: 'Key'` before it creates the endpoint configuration. A deploy from a recommendation (`deploy(recommendation_index=…)`) is the exception to the exception: it passes the tags to the v3 typed creates, so use lowercase `key` / `value`, as `model-deployment/code_templates/optimize-recommendation.py` does.
- **`DataPreparer`** — `generate` / `evaluate` / `transform` / `analyze` on an instance (via `tags=`) — uses `{"Key": ..., "Value": ...}`. The class-level shortcut (`DataPreparer.generate(...)`) takes no `tags`, so call these on `DataPreparer(...)`.
- **`Pipeline.upsert(tags=…)`** uses `{"Key": ..., "Value": ...}` (`PROJECT_TAGS + TAGS` in the pipeline templates).
- **Raw boto3 client** — `client.create_training_job(Tags=[…])`, `create_endpoint`, etc. — uses the AWS API shape: `{"Key": "sagemaker:project-id", "Value": PROJECT_ID}`.
- **The evaluator** — `GenAIEvaluator` (via `tags=`) — accepts a plain `dict` and forwards it to the underlying boto3-shaped create, so use `{"Key": "sagemaker:project-id", "Value": PROJECT_ID}`. This is the only way the tag reaches an evaluation job, including one composed as a pipeline step: the captured `CreateJob` request carries it as `Tags`.

**How it works:** The Lineage service watches for resource creation events with this tag and automatically creates an Association between the resource's lineage entity and the project's Lineage Context node. No explicit AddAssociation call is needed for newly created resources.

**No setup for the project.** A project does not have to be registered with lineage first. The first tagged resource creates the project's Context node, so tagging at creation works even when nothing has been associated to the project yet.

**Late tags are conditional.** Tag at create. A tag often lands after the resource is created while lineage processes the creation within seconds, and whether a late tag still associates depends on the resource: if it emits a further update event after the tag lands, the association is written then; if it had already finished, it emits no more events and is never associated. See § *Troubleshooting* — *Tag not resulting in automatic association*.

**What the tag does not reach: a pipeline execution.** The tag attributes the pipeline and the jobs its steps create, but not the run itself. Executions cannot carry tags of their own. `AddTags` on an execution ARN fails, and `ListTags` on one returns the *parent pipeline's* tags. Executions are also not onboarded to automatic lineage. So until a run is linked, a project lists the jobs the run created but not the run, and "show me this project's runs" comes back empty even when every tag is correct. **When a user reports that their runs do not appear in a project, that is the cause**, not a missing or mis-cased tag, missing experiment-tracking logging, or a leaderboard. The client-side lineage association after `.start()` links each run to the project. Read [lineage-association.md](../../pipelines/references/lineage-association.md) before writing that association. Do not answer the gap by tagging the pipeline again, tagging the execution, or re-tagging after the fact. None of the three can attribute an execution.

**DataSet hub content follows the same rule.** Importing a `DataSet` with the tag makes the Lineage service create a `Dataset` artifact (the lineage type; the hub content type is `DataSet`) (source: the hub content ARN) and a `Dataset S3 URI` artifact, and associate both with the project context (`AssociatedWith`). An import with no tag gets the same two artifacts, but no association. Either way, do NOT run `aws sagemaker create-artifact` for it: the artifact already exists and the call fails.

**Which hub-content ARN carries the tag: the versionless name.** A hub content *version* does not support tags of its own — a dataset, evaluator, evaluation criteria or specification is tagged on its **versionless hub-content name**, and each version reads its membership from that name (restated for the lookup path in § *Manual Association* — *Which ARN carries the tag*). So the versionless name is also the answer to "make everything I publish from here on belong to this project": tag the name once and every later version inherits it, with nothing to do per release. Do not reach for `AddAssociation` to satisfy a request about *future* versions — its two cases are a type that is not onboarded to auto-lineage, or a resource that had already finished when the tag landed (§ *Manual Association*), and neither covers a release that has not been cut yet. An association writes one edge for the node you name; it is the tag on the versionless name that later versions read.

---

## Second-Degree Nodes

Some nodes are created by lineage while it handles a first-degree resource's event. They are in the project through their parent and **carry no tag of their own** — do not tag them, and do not read a missing tag on one as a missing association:

| Node | Inherits the project from |
|---|---|
| Training / testing / dataset S3 URIs | the `DataSet` hub content |
| Specification artifact | the dataset's `specificationArn` |
| Evaluator reference artifact | the evaluator's `reference` |
| Job input / output artifacts | the `Job` that produced them |

**Version S3 paths instead of overwriting them.** Second-degree artifacts are keyed on source URI, not content. Two first-degree resources in different projects that reference the same S3 path share **one** node, and that node carries a project edge to both. So overwriting an S3 path rather than writing a new one creates false cross-project provenance — a later run's output appears to have fed the earlier project. When a user asks why an unrelated project's resources show up in theirs, a reused output path is the first thing to check.

---

## Absent From Lineage

Some things a user expects to find in a project have no lineage node at all. Report the absence and its reason — deliberate for some, not yet built for others — rather than as a failed association. There is no node for a tag to attach a project to, so do not tell the user that the tag will take effect, that they should wait, or that re-publishing or re-tagging will make the entity appear.

| Entity | Why it is absent |
|---|---|
| A hub `JsonDoc` of any other subtype | Only the three named subtypes are tracked: `AWS/Evaluator`, `AWS/EvaluationCriteria` and `AWS/Specification`. Any other subtype creates nothing, deliberately — lineage cannot build a meaningful artifact from an unrecognised document shape. Once the subtype is named upstream, support is a one-branch addition. |
| Leaderboard | Deliberately absent: it ranks nodes already in the graph and adds no provenance of its own. The chosen candidate's provenance is already recorded on its model package and endpoint. |
| Data improvement recommendation | Not in lineage yet — the owning service emits no job events for it and no extractor is registered for its inputs and outputs. |
| AgentSpec | Not in lineage: it has no Hub kind, so there is no resource for lineage to watch. |
| Benchmark | Not in lineage: it has no Hub kind, and benchmarks are meant to be referenced across projects rather than scoped to one. |

**When the user needs one of these in a project anyway**, the way in is explicit: wrap it in an Artifact with `CreateArtifact` and associate that Artifact ARN to the project's Context with `AddAssociation` (see § *Manual Association* — the *Non-tracked resources* case). For a generic `JsonDoc`, the other route is to get its subtype recognised upstream. Offer the route rather than stopping at the absence.

---

## Cross-Skill Contract

This section is for OTHER skills that create resources. When your skill creates a SageMaker resource:

1. Check if `ProjectId` exists in conversation context (see `overview.md` § *Determining the Active ProjectId* for how it gets there).
2. If yes, include the `sagemaker:project-id` tag in your Create* call, subject to § Automatic Association's monitoring-only criteria exception
3. If no, follow `../../../SKILL.md` § Rules, *Offer a project before the first resource*, before the Create* call
4. Lineage association then happens automatically

Example pattern for any skill (**raw boto3 client → PascalCase `Key`/`Value`**; for v3 SDK objects follow the casing rule above):

```python
tags = []
if project_id:  # From conversation context
    tags.append({"Key": "sagemaker:project-id", "Value": project_id})

client.create_training_job(
    TrainingJobName=job_name,
    # ... other params ...
    Tags=tags
)
```

---

## Manual Association (Existing Resources)

Use `AddAssociation` in two cases: the resource's type is not onboarded to auto-lineage, or the resource had already finished when the tag landed, so no further update event can carry the association (see § *Automatic Association* — *Late tags are conditional*). Being created before the project is not by itself one of them: a project needs no lineage setup, because the first tagged resource creates its Context node, so a resource tagged at creation is associated even when the project's node did not exist beforehand.

### Step 1: Identify the resource

Ask the user which resource to associate. You need:

- The resource ARN (training job ARN, model ARN, endpoint ARN, etc.)
- OR enough info to look it up (name, type)

### Step 2: Find the resource's lineage entity ARN

`AddAssociation` only accepts lineage entity ARNs (Artifact, Context, Action, Experiment, ExperimentTrialComponent) as source/destination — NOT raw resource ARNs. So the resource must have a corresponding lineage entity.

- **Resources onboarded to auto-lineage**: TrainingJob, ProcessingJob, the seven `Job` categories (`SyntheticDataGeneration`, `DataQualityEvaluation`, `DataTransformation`, `AgentRFT`, `AgentRFTEvaluation`, `GenAIEvaluation`, `GapAnalysis`), Endpoint, ModelPackageGroup, ModelPackage, HubContent (`DataSet`, and the `JsonDoc` subtypes `AWS/Evaluator`, `AWS/EvaluationCriteria`, `AWS/Specification`), FeatureGroup, TransformJob, InferenceComponent, CompilationJob and Project. A lineage entity already exists for these. Find it via `ListArtifacts(SourceUri=<resource-arn>)` for an Artifact, `ListContexts(SourceUri=<resource-arn>)` for a Context, or via QueryLineage. An endpoint is the exception — the next bullet has its lookup.

  **Which ARN carries the tag.** A job, endpoint, model package group or project is tagged on itself. A registered model version is tagged on its **parent model package group** — a model package version does not support tags. A dataset, evaluator, evaluation criteria or specification is tagged on its **versionless hub-content name**, not on the version. Second-degree nodes carry no tag of their own (see § *Second-Degree Nodes*).

- **Endpoints:** an endpoint's lineage entity is a Context of type `Endpoint`, so `ListArtifacts` returns nothing for it. List the contexts with `aws sagemaker list-contexts --source-uri <endpoint-arn> --region <region>`, keep those whose `ContextType` is `Endpoint`, and take the newest by `CreationTime` (an endpoint name can be reused). Associate that Context with `AssociatedWith`, the type the Lineage service writes for an endpoint it links itself; the project's list of endpoints reads the Context, not the association type.
- **Amazon Bedrock models:** a Bedrock model is not a SageMaker resource and carries no project tag, so it joins a project only by manual association. Its lineage entity is an Artifact whose `ArtifactType` is exactly `Bedrock Model` (two words) and whose source URI is the model id. List the artifacts with `aws sagemaker list-artifacts --source-uri <model-id> --region <region>` and keep the one whose `ArtifactType` is `Bedrock Model`; when there is none, create it with `aws sagemaker create-artifact --artifact-type "Bedrock Model" --source SourceUri=<model-id> --region <region>`. Associate that Artifact with `AssociatedWith`: an Artifact of another type, or a `ContributedTo` association, leaves the model out of the project.
- **Resources with a lineage entity but no auto-lineage onboarding** (Model, Pipeline): a tracking entity exists, so `AddAssociation` has something to target, but neither type appears in the onboarded list above. Do not assume the tag attributed one — read the association on its lineage node, and associate explicitly if it is absent.
- **An MLflow app the project's jobs log to**: a `MlflowResource` Context exists once a job carrying both the app ARN and the project tag has run — lineage writes that Context from the job, so the app holds no tag of its own and is not in the onboarded list above. Find it via `ListContexts(SourceUri=<app-arn>)` or via QueryLineage (`resource-discovery.md` § *The project's MLflow app*).
- **Non-tracked resources** (MLflow tracking servers, arbitrary S3 objects): wrap them in an Artifact first via `CreateArtifact(Source={SourceUri: <resource-uri>, SourceTypes: [...]})`, then use the returned Artifact ARN.
- **Pipeline executions** are the case that looks tracked and is not. The *pipeline* has a lineage entity, but a *run* of it has none. So no `ListArtifacts(SourceUri=<execution-arn>)` lookup finds one, and `AddAssociation` cannot take an execution ARN directly. Wrap the execution in an Artifact whose source URI is the execution ARN, one per run, because each `start()` returns a new ARN. Associate that Artifact ARN in step 4. The full recipe is [lineage-association.md](../../pipelines/references/lineage-association.md).

### Step 3: Get the project's Lineage Context ARN

Look up the Context ARN using the project's ARN:

```bash
aws sagemaker list-contexts --source-uri <project-arn> --region <region> \
  --query 'ContextSummaries[0].ContextArn' --output text
```

Pass `--source-uri` only: the call rejects `--source-uri` and `--context-type` together. The result is `PROJECT_CONTEXT_ARN` in Step 4.

### Step 4: Create the association

```python
client.add_association(
    SourceArn=RESOURCE_LINEAGE_ENTITY_ARN,
    DestinationArn=PROJECT_CONTEXT_ARN,
    AssociationType='ContributedTo'  # for an endpoint or a Bedrock model, 'AssociatedWith' (Step 2)
)
```

### Step 5: Confirm

Tell the user the resource is now associated with their project and will appear in project resource discovery.

---

## Troubleshooting

### "Resource not found" when trying to associate

The resource may not have a lineage entity yet. SageMaker creates lineage entities asynchronously after resource creation. Wait a few seconds and retry, or verify the resource ARN is correct.

### A project's pipeline runs do not appear, only their jobs

The run itself is never attributed by the tag: executions are neither taggable nor auto-associated (see § *Automatic Association* — *What the tag does not reach*). Each run needs its own client-side association after `start()`, per `../../pipelines/references/lineage-association.md`. Re-tagging the pipeline does not fix it.

### Tag not resulting in automatic association

**Tag at resource creation time** — that is the advice, because a tag added later is conditional. Lineage processes a creation event within seconds, so a tag applied afterwards often lands after the node already exists, and what happens then depends on the resource:

- If the resource emits a further update event after the tag lands, the association is written then.
- If the resource had already finished when the tag landed, it emits no more events and is never associated. Manual AddAssociation is the only path for it.

So a late tag on a still-running job can still associate, while a late tag on a completed one never will. Read the association on the resource's lineage node to tell which case you are in, rather than inferring it from the tag being present.

### "Association already exists"

AddAssociation is idempotent — calling it again with the same source/destination/type is a no-op. This is safe to retry.
