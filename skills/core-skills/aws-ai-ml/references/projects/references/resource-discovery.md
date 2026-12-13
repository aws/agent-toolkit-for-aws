# Resource Discovery

How to discover what resources are associated with a SageMaker Project, and how to trace a single
result back to the inputs that produced it. Used when users ask "what's in my project?", when they
ask what an evaluation was scored against or held to, or when the agent needs to understand project
contents.

## Scope

This reference covers:

- Deriving the Project Lineage Context ARN from ProjectId
- Querying associated resources via QueryLineage
- Getting resource details via Search API
- Tracing one result to its inputs at version granularity (§ *Result provenance*)

**Out of scope:**

- Creating projects (see `project-lifecycle.md`)
- Associating new resources (see `resource-association.md`)
- Judging whether a score is good enough to ship (see `model-evaluation/` or `leaderboard/`)

---

## Principles

1. **On demand only.** Run discovery when the user asks "what's in my project?" or "show project resources." Do NOT run automatically on session start — it's expensive and not always needed. A provenance question ("what was this scored against?") is also on demand, and starts from the result rather than the project — see § *Result provenance*.
2. **Summarize, don't dump.** Present resources grouped by type (datasets, models, endpoints, jobs) with key details. Don't overwhelm with raw ARNs.
3. **Use Search for bulk details.** Calling individual Describe APIs for each resource is expensive. Use the Search API to get details for multiple resources in one call.
4. **A tag is not an answer.** Membership is the association on the resource's lineage node, never the presence of a `sagemaker:project-id` tag. A resource can hold a correct tag with no association behind it, and in that state it is **not** in the project. So when the user asks whether a tagged resource is in their project, read the association and answer from that: an empty result against the project context — no vertex from QueryLineage, no `AssociationSummaries` from `ListAssociations` — is the answer, not a propagation delay and not a reason to trust the tag instead. Say the resource is not in the project, then name the way in: an explicit `AddAssociation` always writes it (`resource-association.md` § *Manual Association*), while whether the tag will write it on its own depends on the resource still emitting events (`resource-association.md` § *Automatic Association* — *Late tags are conditional*).
5. **One lookup runs unasked:** § *The project's MLflow app*, when a job needs the project's app.

---

## Workflow

### Step 1: Get Project Lineage Context ARN

The ProjectArn (from conversation context; see `overview.md` § *Determining the Active ProjectId*, or call `DescribeProject` if it isn't yet in context) is used to look up the project's Lineage Context ARN.

```python
import boto3

client = boto3.client('sagemaker', region_name=REGION)

# Look up the Project Context ARN using the project's ARN
response = client.list_contexts(SourceUri=PROJECT_ARN)  # SourceUri only; ContextType cannot be combined with it

project_context_arn = response['ContextSummaries'][0]['ContextArn']
```

### Step 2: Query associated resources

Use QueryLineage with IncludeEdges to get the lineage entities associated with the project context:

```python
response = client.query_lineage(
    StartArns=[PROJECT_CONTEXT_ARN],
    Direction='Ascendants',
    MaxDepth=1,
    IncludeEdges=True
)

# response['Vertices'] is a list of lineage entities. Each vertex carries only
# Arn (the lineage entity's ARN), Type, and LineageType — there is no Source
# field. Use the vertex Arn to resolve the underlying resource in Step 3.
```

Each vertex's `Arn` is the lineage entity (Artifact/Context) ARN, not the resource. Step 3 resolves each entity to its resource ARN, then gets details through the Search API where the resource type is searchable.

### Step 3: Get resource details via Search

Use the Search API to get details for multiple resources in a single call. Use `Operator: Or` with multiple filters to batch resource names (the `In` operator has a value length limit, so split across multiple filters):

First resolve each Step 2 vertex to the resource it stands for. The vertex `Arn` is the lineage entity, not the resource. Its `Source.SourceUri` is the resource ARN:

```python
def resource_arn(vertex):
    if vertex['LineageType'] == 'Artifact':
        entity = client.describe_artifact(ArtifactArn=vertex['Arn'])
    elif vertex['LineageType'] == 'Context':
        entity = client.describe_context(ContextName=vertex['Arn'])  # accepts the ARN
    else:
        return None
    return entity.get('Source', {}).get('SourceUri')

resource_arns = [arn for arn in map(resource_arn, response['Vertices']) if arn]
```

Group `resource_arns` by the resource type in the ARN (`:training-job/`, `:endpoint/`, `:model/`, and so on). The name is the segment after the type.

```python
# Names of one type, from resource_arns
training_job_names = [arn.split(':training-job/')[1] for arn in resource_arns if ':training-job/' in arn]

# Search for training job details — batch names across multiple filters
search_response = client.search(
    Resource='TrainingJob',
    SearchExpression={
        'Operator': 'Or',
        'Filters': [
            {
                'Name': 'TrainingJobName',
                'Operator': 'In',
                'Value': ','.join(training_job_names[:25])  # batch 1
            },
            {
                'Name': 'TrainingJobName',
                'Operator': 'In',
                'Value': ','.join(training_job_names[25:50])  # batch 2
            }
            # Add more filter entries as needed for large result sets
        ]
    }
)
```

For mixed resource types, make one Search call per type (TrainingJob, Endpoint, Model, etc.) based on the ARN pattern. Split resource names into batches across multiple `Filters` entries using `Operator: Or`.

### Step 4: Present to user

Show the project's resources grouped by type (datasets, training jobs, models, endpoints), with the count of each type and key details per resource: for a dataset, its S3 location and record count; for a training job, its status and headline metric; for a model, its Model Package ARN. For a type with none, say so and offer the next step (for endpoints, deploying).

---

## The project's MLflow app

When `project-lifecycle.md` § Describe Project needs the app the project's earlier jobs logged to, run Steps 1–2 (following `NextToken`), keep the vertices whose `Type` is `MlflowResource`, resolve each (Step 3's `resource_arn`), and take the first whose source URI is an `:mlflow-app/` ARN with a usable status (`../../manage-mlflow/references/app-discovery-workflow.md` § Usable before a job; one not found is skipped). Name any others to the user. Lineage creates these contexts from the first job that carries both the app ARN and the project tag, so a project whose jobs have not run yet has none.

---

## Result provenance

Project discovery above starts at the project and fans out to everything in it. A provenance
question is the opposite shape: it starts at **one result** and walks back to the inputs that
produced it. Use this workflow when the user asks what an evaluation was scored against, what a
model was held to, how a number was arrived at, or whether a result can be reproduced.

### Step 1: Walk back from the result

The result's lineage entity is its trial component — an evaluation job and a training job each
appear as one. Walk `Ascendants` to reach the artifacts it consumed:

```python
response = client.query_lineage(
    StartArns=[TRIAL_COMPONENT_ARN],
    Direction='Ascendants',
    MaxDepth=1,
    IncludeEdges=True
)
```

**Attribute only the result's own inputs.** `Ascendants` returns the inputs *of* those inputs too,
so the data a model was **trained** on comes back beside the data an evaluation **scored** it
against. Treating the whole vertex list as this result's inputs states the training set as what the
run was graded on. Keep the vertices sitting on an edge whose destination is the trial component
itself:

```python
direct = {e['SourceArn'] for e in response['Edges'] if e['DestinationArn'] == TRIAL_COMPONENT_ARN}
inputs = [v for v in response['Vertices'] if v['Arn'] in direct]
```

The edge filter, not the depth, is what bounds attribution: `inputs` holds direct edges only
whatever `MaxDepth` is. A vertex that is not on a direct edge therefore cannot be attributed, and
raising the depth will not bring one into `inputs` — so do not relax the filter to pull one in.
That is why one hop is enough. A job's input artifacts attach straight to the job: they are
"associated with the Amazon Resource Name (ARN) of the SageMaker AI job"
([SageMaker AI–Created Tracking Entities](https://docs.aws.amazon.com/sagemaker/latest/dg/lineage-tracking-auto-creation.html)),
so a single hop reaches them, and a deeper walk returns the entities that *produced* those inputs —
a different question from what this result consumed, and one this workflow does not answer. If
`inputs` comes back empty, say the lineage recorded no direct input for that result rather than
reaching further up the walk for something to name.

Carry `inputs` forward; the steps below describe the result's own inputs only.

### Step 2: Resolve each artifact to a versioned source

A vertex carries only `Arn`, `Type` and `LineageType`. `DescribeArtifact` supplies the
`Source.SourceUri` that names the real input, as in Step 3 of the discovery workflow above. Check
`LineageType` before calling it: `DescribeArtifact` does not resolve a vertex that is not an
`Artifact`, and one that is an `Action` or a `Context` resolves with `DescribeAction` or
`DescribeContext` instead.

An input that came from a hub carries a hub-content ARN, and its **last segment is the version**:

```
arn:aws:sagemaker:<region>:<account>:hub-content/<hub>/<Type>/<name>/<version>
                                                  └ hub ┘ └type┘ └ name ┘ └ 1.0.0 ┘
```

The version segment is not always there: a public-hub ARN is `hub-content/<hub>/<Type>/<name>` with
no version, which is the `SageMakerPublicHubContentArn` pattern in the
[CreateHubContentReference API reference](https://docs.aws.amazon.com/sagemaker/latest/APIReference/API_CreateHubContentReference.html).
So read the segments, don't assume the count — return no version rather than raising mid-answer.
`hub_content_parts` below gives `(hub, type, name, version)` at four segments, the same tuple with
**version `None` when absent** at three, and `None` for anything that is not a hub-content ARN:

```python
def hub_content_parts(source_uri):
    if ':hub-content/' not in source_uri:
        return None
    p = source_uri.split(':hub-content/')[1].split('/')
    return tuple(p) if len(p) == 4 else (*p, None) if len(p) == 3 else None
```

When the version comes back `None`, name the input without one and say the ARN carried no version,
rather than presenting the name as if it were version-qualified — an unversioned name cannot tell
two runs apart (see Step 3).

### Step 3: Report at version granularity

**Always name the version alongside the input.** A name on its own cannot tell two runs apart, and
is not an answer to a provenance question — `support-tickets` is ambiguous, `support-tickets`
version `1.0.0` is the answer.

**The lineage edge IS the attribution.** An artifact on a direct edge into the trial component
(Step 1) is an input that result consumed. Do not hedge it into a maybe, and do not downgrade it to
"a catalog listing" — the hub-content ARN on that edge records the version the run resolved at the
time it ran. Say which version the result used, plainly. This applies to the direct inputs only:
a vertex further up the walk has no such standing, and Step 1 has already separated the two.

**Keep each input in its own role.** A run can consume several hub-content artifacts of the same
`Type`, and they are different things: a *scorer* produces the number, a *criteria bar* is the
threshold the number is held to. Report each with its own name and its own version. They are used
together and may be described that way, but one's version is never the other's, and neither is
a single artifact that did both jobs. When the roles are not obvious from the names, say which
artifact you are treating as which, rather than merging them.

### Step 4: Separate the version used from the version current

The hub holds every version of its content, and the latest is frequently **not** the one the run
used. When the distinction matters to the user's decision — signing off, reproducing, comparing two
runs — read the available versions and present both:

```python
kwargs = dict(HubName=hub, HubContentType=content_type, HubContentName=name)
versions = []
while True:
    page = client.list_hub_content_versions(**kwargs)
    versions += page["HubContentSummaries"]
    if not page.get("NextToken"):
        break
    kwargs["NextToken"] = page["NextToken"]
```

Attribute the result to the version on the lineage edge, and name a newer one only as a later
version that exists, never as what the result was graded against:

> Your 0.82 was produced by scorer `answer-relevance-scorer` version **1.0.0** and graded against
> `support-quality-bar` version **1.0.0**. The hub now also holds `support-quality-bar` **2.0.0** —
> that bar is newer than this run and the 0.82 was not held to it. Re-run against 2.0.0 if you need
> a number that reflects the current bar.

### When the user supplies the lineage output

A user may paste `query-lineage` and `describe-artifact` output they ran themselves, and ask you not
to make the calls. Answer from what they pasted — it is the same graph this workflow would have
read. Read this reference for how to interpret those ARNs, and skip only the calls.

### No conversation leg

Lineage records the resources a result consumed, not the conversation that led to it. The resources the skill created, and the conversation each came from, are in the project's run log (`../../directory-management/overview.md` § *Run Log*). When the user asks which conversation or session a result came out of:

1. **Find the job's `launched` entry in the run log**, matching its `arn`, and give its `conversation_id`, `turn_id` and date (`created_at`).
2. **If there is no project directory, no run log, no entry, or no `conversation_id`**, say the conversation was not recorded: only jobs the skill started are logged. Only lineage is available. Say so before any search of the account. Do not search outside the project directory for a run log.
3. **Either way, offer what lineage records** (data and version, base model and settings; for an evaluation, dataset, scorer and criteria bar) and look it up only if the user wants it, as in § *Result provenance* Step 1.

Answer from the run log and lineage only. Leave local chat history and transcripts out of the reply unless the user brings them up: they are not a project record and nothing in them ties a conversation to the job. Never give an ARN or an id the run log didn't return.

---

## Troubleshooting

### QueryLineage returns empty results

- Verify the Context ARN is correct
- Check if resources were tagged with `sagemaker:project-id` at creation time (a tag added afterwards associates only if the resource emits a further update event after it lands; one that had already finished emits none and needs manual AddAssociation — see `resource-association.md` § *Automatic Association* — *Late tags are conditional*)
- Newly created resources may take a few seconds for lineage to propagate

A tagged resource that is still missing after that is **not** waiting on propagation. An empty result against the project context is the membership answer for it (see § *Principles* — *A tag is not an answer*): report it as not in the project and offer the explicit `AddAssociation`, rather than attributing the gap to a delay or treating the tag as the membership.

Some entities never appear because they have no lineage node at all — a hub `JsonDoc` outside the three tracked subtypes, a Leaderboard, a data improvement recommendation, an AgentSpec, a Benchmark. Nothing is missing in those cases; see `resource-association.md` § *Absent From Lineage* for which are deliberate and what to offer instead.

### Search API — not all resource types are searchable

The Search API accepts a fixed set of `Resource` values. **Approach:** for each resource type resolved in Step 3, try `Search(Resource=<type>)` first. If it returns `ValidationException`, fall back to individual `Describe<Type>` calls.

Known exceptions (skip Search on the resource type; go straight to fallback):

| Resource | Fallback |
|---|---|
| **TransformJob** | Search `ExperimentTrialComponent` filtered by `Source.SourceArn` (using the TransformJob ARN resolved in Step 3). TransformJobs are indexed as trial components. |
| **ProcessingJob** | Search `ExperimentTrialComponent` filtered by `Source.SourceArn` (using the ProcessingJob ARN resolved in Step 3). ProcessingJobs are also indexed as trial components. |
| **MLflow app** (an `MlflowResource` context whose source URI is the app ARN) | Not searchable — use `aws sagemaker describe-mlflow-app --arn <arn> --region <region>`. |

For everything else in the lineage graph (TrainingJob, Endpoint, Model, ModelPackage, Pipeline, HubContent, Experiment/ExperimentTrial/ExperimentTrialComponent, HyperParameterTuningJob, etc.), Search works directly and is the fastest path.

### "Access denied" during the provenance walk

The § *Result provenance* workflow reads further than project discovery does, so a role scoped to
discovery alone fails partway through. The execution role needs `sagemaker:QueryLineage` (Step 1),
`sagemaker:DescribeArtifact` (Step 2) and `sagemaker:ListHubContentVersions` (Step 4). Resolving a
non-Artifact vertex also needs `sagemaker:DescribeAction` or `sagemaker:DescribeContext` — an
`Action` covers a model package version's creation or a model deployment, a `Context` a model
package group or an endpoint — and `sagemaker:Search` covers the resource details in the
discovery workflow above. A denial on `ListHubContentVersions` alone still leaves Steps 1-3
answerable: report the version the run used and say the current-version comparison was not
permitted, rather than dropping the answer.

### Stale entries (resource was deleted)

QueryLineage may return entries for resources that have been deleted. When a Describe/Search call returns ResourceNotFoundException, skip that entry in the summary. Lineage associations are not automatically cleaned up on resource deletion.
