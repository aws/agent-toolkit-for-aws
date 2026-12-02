# Troubleshooting — Hub Registration

## Account and region

Use the verified SDK environment's account and region for every criteria command, against the default regional SageMaker endpoint.

Availability can differ by region/account; a failed operation follows the error table below rather than implying content is missing.

## Resolving the AI Registry `HubName`

The account's AI Registry hub has a generated name — an opaque 52-character token — so it is a
**lookup, not a derivation**: `ListHubs` returns `HubName` alongside `HubDisplayName`, so filter on
the display name and never compose the token (`evaluation-criteria-schema.md` § *Source of Truth*
covers why the entity is addressed by coordinates at all). **This section is the only place the
three ways that lookup misleads are explained** — both read sites, `registration.md` Step 6c and
`model-evaluation`'s Step A, point here rather than restating the reasoning. Step A normally already holds the hub in its recorded registration and needs no lookup.

- **Keep `--max-results 100`** (the maximum). The `--query` filter is client-side JMESPath over
  whatever one page returned, and `ListHubs` is not an auto-paginated operation for the CLI, so a
  small default page can hide a hub that is really there.
- **A `NextToken` in the response is benign.** It comes back even when every hub in the account was
  returned on the first page, because it pages into AWS-owned *shared* hubs. Its presence is not
  evidence of a missed hub, and its absence is not what tells you the search was complete.
- **`--name-contains` is not a shortcut.** `NameContains` filters `HubName`, and the AI Registry's
  `HubName` is the generated token — `AiRegistry` appears only in `HubDisplayName`, so
  `--name-contains AiRegistry` returns nothing but `SageMakerPublicHub`.

A lookup that resolves to nothing is a **stop-and-ask**, never a "not registered" — see the
`list-hubs` row below.

## Common errors

Use [registered-criteria-route.md](registered-criteria-route.md) § Read the registered version to establish absence. The AWS CLI exits `254` for every 4xx; read its parenthesized error code rather than inferring absence from the exit code. An example is:

```
aws: [ERROR]: An error occurred (ResourceNotFound) when calling the DescribeHubContent
operation: Hub content with name <name> does not exist.
```

| Error | Cause | Fix |
|---|---|---|
| `(ResourceNotFound)` from `describe-hub-content` immediately after a successful import | The read may have addressed a different account or region than the import | Re-run with the `HubName:` and `EndpointUrl:` values the import script echoed. Do not report the criteria as unregistered on this evidence |
| `ResourceInUse` on `ImportHubContent` | Hub content versions are immutable; the approved coordinates already exist | Return to Step 6a to compare the content. Reuse a matching hit; for a different hit, determine new coordinates and return to Step 5 for approval before another import |
| `(ResourceNotFound)` for a recorded registration in `model-evaluation`'s Step A | Wrong account, region or coordinates, or a removed version | Follow `registered-criteria-route.md` § Read the registered version for target verification and the failed-read response |
| No recorded registration in `model-evaluation`'s Step A | The criteria file has no verified Hub registration | Follow Step A's first-import branch: obtain overview Step 5 approval before Step 6 imports or verifies reuse |
| `ImportFailed` or `DeleteFailed` from `DescribeHubContent` | The service did not complete the operation | Report the exact status and returned failure reason, then stop. Ask before a separate recovery or deletion |
| `Importing`, `PendingImport`, `Deleting` or `PendingDelete` from `DescribeHubContent` | An operation is pending or in progress | Report the status, offer a later read and end the turn. Do not select the version or repeat the write |
| `AccessDeniedException` / `ExpiredTokenException` / `UnrecognizedClientException` on the describe | The status is *unknown* — access denied, or expired or wrong-account credentials. **Not** the same as unregistered | Refresh your AWS credentials for the verified account and retry. A fresh import fixes none of these and burns an immutable version, so ask the user before falling back to the criteria file |
| `list-hubs` prints nothing, or more than one name | The display name didn't match (wrong region or account in `AiRegistry-<region>-<account>`), the page was truncated, or the account has no AI Registry hub | See § *Resolving the AI Registry `HubName`* above, then stop and ask. Never guess or compose a `HubName`, and never read an unresolved hub as "not registered" |
| `Invalid choice: 'JsonDoc'` on `--hub-content-type` | The installed AWS CLI predates the `JsonDoc` enum value, which is validated client-side before any request is sent | Upgrade the AWS CLI (v2). Do not work around it by editing a local `service-2.json` — that silently patches every SDK call on the machine |
| `ValidationException` on import | The entity does not conform to schema v0.1.0 (a missing `SchemaVersion: "0.1.0"`, a field outside the schema, a name that is not an identifier or that no level can reference) | Fix it against `evaluation-criteria-schema.md` and `cel-expression-guide.md` per the error, then re-run the script |
| `ValidationException` on import naming a `MetricAggregations` entry | A custom entry does not match the schema: it carries a `MetricName`, or lacks `Aggregator.Reference` or `OutputMetrics`, or its `Reference` is not an `s3://<bucket>/<key>.py` URI; or a non-custom entry carries one of those fields. `CreateJob` rejects the same shape | A rejected import registered nothing and spent no version: fix the entry against `evaluation-criteria-schema.md` § *Fields* and re-run the import at the same coordinates |
| `ValidationException` on import naming a metric a `BenchmarkPassConditions` expression reads | The expression reads `<Name>.<metric>` for a metric the custom entry's `OutputMetrics` does not declare | Declare the metric the validated aggregator returns under that name (`custom-aggregation.md` Step 5, from the names Step 3 printed), or gate a declared one, then re-run the import at the same coordinates |
| A `CreateJob` rejection ending `is a custom aggregation (AggregationType custom), which isn't available yet` | The confirmed account and region do not run custom aggregations | Report the service response verbatim and offer to check another account or region or to author a criteria version whose bar uses the built-in aggregations; the criteria version in Hub is unchanged |
| `ValidationException` naming a scorer's `OutputMetrics` | The scorer `Evaluator` declares no `OutputMetrics`: it is not an `AWS/Evaluator` v2.1.0 document | Register a version of the evaluator with `output_metrics` (`../../model-evaluation/references/create-reward-function.md` Step 2), put that ARN in the scorer, and re-run with a new criteria version |
| `ValidationException` naming a scorer in another hub | The scorer `Evaluator` is in a different hub from the one the criteria is imported into | Import the criteria into the evaluator's hub — the AI Registry hub for an evaluator from `Evaluator.create` — by setting `[HUB_NAME_OVERRIDE]` to it or leaving it `""`; do not copy the evaluator |
| The import response says the subtype is unavailable | This subtype is unavailable on the confirmed account and region | Report the service response and offer to check access or another account or region; retain the criteria file and do not silently change region |
| A support module is not importable, or is not the approved artifact copy | The bundle is missing beside the artifact, or the process imported another project's support module | Apply [Portable Artifact Support](../../directory-management/references/artifact-support.md) § Execute the artifact |
| `ValueError` from the criteria helper's ARN/coordinate check | The ARN is unversioned, outside the verified account/region, or not JsonDoc content | Read the full selected `EvalCriteria`, confirm its exact version through `registered-criteria-route.md`, and correct the input before a write |
| A criteria read returns different coordinates | The response does not confirm the requested version | Re-check account, region, hub, name and version; use no document until the exact returned ARN matches |
| An evaluation's or training's decoded document is not `SchemaVersion` `0.1.0` | This workflow's supported input shape for evaluation is not met | Report its schema version and benchmark kind, and offer to author a supported v0.1.0 criteria file |
| A monitoring configuration's decoded document is not a monitoring criteria (`monitoring-criteria-schema.md` § Definition) | It is an evaluation criteria, a document with no `SchemaVersion`, or another document | Report what the document holds. In a turn-on, a criteria switch or a quality-bar change, Step 1 of `../../model-deployment/references/model-monitoring/create-workflow.md` collects a monitoring criteria instead; monitoring with the document as it is has no validated workflow (`../../model-deployment/overview.md` § Out of Scope) |
| The describe succeeds but `SubType` is not `AWS/EvaluationCriteria` | The `HubContentName` is taken by content of another kind | Pick a different `HubContentName`; do not overwrite the other entity |

## What Hub checks about the scorer

On import, Hub reads every scorer `Evaluator` the criteria names and rejects one that declares
no `OutputMetrics`, or one in a different hub from the criteria. It does not check that a
`BuiltInEvaluator` identifier or a `PublicBenchmark` id is one the evaluation job runs; the
job reports that. The ARN must still be captured from an **executed** `Evaluator.create` and
never composed by hand — see `evaluator-resolution.md`. To confirm a reused ARN and read its
`OutputMetrics`, describe it first:

`aws sagemaker describe-hub-content --hub-name <hub> --hub-content-type JsonDoc --hub-content-name <scorer> --hub-content-version <v> --region <region>`
