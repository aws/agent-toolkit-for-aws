# Register Evaluation Criteria in Hub

Every criteria type is registered in Hub via `ImportHubContent`, regardless of
whether its benchmark is a `CustomBenchmark` whose scorer is an `Evaluator` ARN (custom
scorer) or a `BuiltInEvaluator` (built-in LLM-as-Judge), or a `PublicBenchmark`. The entity
imported is the `AWS/EvaluationCriteria` v0.1.0 document itself (see `evaluator-resolution.md`);
a monitoring criteria is one too (`monitoring-criteria-schema.md`).

**Register it in this step** for the resolved criteria. Registration is an API call you
make and verify, not a snippet you hand over. Writing the code is not registering.

## Step 6a: Check for an existing registration

Never infer registration from conversation history or generated code. Run 6c's describe at the approved coordinates, dropping `--query` so the response includes the document.

- **An `Available` hit:** use `registered-criteria-route.md` § Read the registered version to decode it. Compare its `SchemaVersion`, its benchmark (every scorer's `Evaluator` or `BuiltInEvaluator`, or the `PublicBenchmark.BenchmarkId`), every `PerSamplePassConditions` and `BenchmarkPassConditions` entry (`Name` and `Value`), every field of each `MetricAggregations` entry (`Name`, `AggregationType`, `Direction`, the fields its type reads: `MetricName`, or `Average`, `PositiveLabel`, `Labels`, `LabelType`, `PredictionMetricName` or the `Prediction` selector, `ReferenceMetricName` or the `Reference` selector, `ScoreMetricName` and each `ClassScoreMetrics` entry, or a custom aggregation's `Aggregator.Reference` and `OutputMetrics`, and, on every type but `custom`, `Where`, `GroupBy` and `GroupAverage`), every `DerivedMetrics` entry (`Name`, `Value` and `Direction`), and the description/prompt condition with the approved criteria file. Each condition level is optional: two absent levels match, and present versus absent differs.
- **A matching hit:** only its returned ARN justifies "already registered"; reuse proves adoption, not authorship. Skip 6b, record `--kind artifact --step <registration-step> --iteration 0 --status reused --arn <returned ARN> --field document=<criteria-file>` through the shared writer, and continue at 6c. The registration step is `register-monitoring-criteria` for a criteria authored or changed for a monitoring configuration (overview Step 0, or the registered-criteria route's Monitoring only scope), and `register-evaluation-criteria` otherwise.
- **A different hit:** for ordinary authoring, the agent derives another name under [overview Step 5](../overview.md#step-5-name-confirm-and-write-the-criteria-file)'s naming rule, shows it on the card and waits for a fresh approval; registered-criteria changes follow that route's § Registration collisions. The AI Registry hub is shared, so a same-name hit is not proof of ownership.
- **Another status or read failure:** follow [registered-criteria-route.md](registered-criteria-route.md) § Read the registered version and [troubleshooting.md](troubleshooting.md) § Common errors. Only that route's verified absence permits the already approved import.

## Step 6b: Execute the import

Emit the import and make sure it runs. Read
`../code_templates/import_evaluation_criteria.py`, substitute the placeholders below, and write it
in whichever mode the session is already using per `../../code_output_guide.md` — the template is
valid in both (`# Cell N:` markers), so this step does not override a
choice the user already made. What it does require is **execution**: writing the code is not
registering the criteria, so the step isn't finished until the import has run and 6c has
confirmed the result.

- **Script Mode** → `<project-dir>/scripts/NN_import_evaluation_criteria.py`, then run it
  yourself: `python3 <project-dir>/scripts/NN_import_evaluation_criteria.py` (Script Mode
  option 2, "run it and wait").
- **Notebook Mode** → `<project-dir>/notebooks/<project-name>.ipynb`, then **execute the
  cells** with an available notebook execution tool and read the printed output. If
  no such tool is available, say so and offer to emit the same template as a script and run
  that instead; if the user would rather run the cells themselves, wait for them to report the
  printed `HubContentArn` before continuing. **A notebook whose cells never ran registers
  nothing** — do not move on to 6c, and do not call the criteria registered, on the strength of
  the file existing.

Before emission, prepare its adjacent modules under [Portable Artifact Support](../../directory-management/references/artifact-support.md). Use the template's `import_hub_content` call and `HubName` derivation as written; its comments explain the JsonDoc/SubType and AIRHub distinction.

| Placeholder                                                                      | Value                                                                                                                                                                                                                                                                                                       |
| -------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[REGION]`                                                                       | AWS region, e.g. `us-west-2`                                                                                                                                                                                                                                                                                |
| `[ACCOUNT_ID]`                                                                   | 12-digit account id                                                                                                                                                                                                                                                                                         |
| `[HUB_NAME_OVERRIDE]`                                                            | `""` for the account's AI Registry hub (default), or a user's own hub, e.g. `project-hub`; the registered-criteria route's § Choose coordinates and local output supplies it for a change. It must be the hub of every scorer `Evaluator`: Hub rejects a scorer in another hub, and `Evaluator.create` writes to the AI Registry hub |
| `[HUB_CONTENT_NAME]`                                                             | the criteria name from overview Step 5, which the entity carries as `DisplayName`, e.g. `clinical-triage-bar`; for a new version use the route's chosen content name, the criteria's fixed `HubContentName`                                                                                     |
| `[HUB_CONTENT_VERSION]`                                                          | the version matching the file suffix, e.g. `1.0.0`                                                                                                                                                                                                                                                          |
| `[EVALUATION_CRITERIA_PATH]`                                                     | absolute path to the criteria file, e.g. `/work/projects/claims/specs/evaluation_criteria_v1.0.0.json`                                                                                                                                                                                                      |
| `[PROJECT_DIR]`, `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` | see `../../directory-management/overview.md` § _Run Log_; the step is the registration step of Step 6a. An accepted import records a `submitted` artifact entry; Step 6c records `registered` only after `Available` |
| `PROJECT_ID`                                                                     | the active `ProjectId` in quotes (`p-` plus 12 characters, e.g. `"p-1a2b3c4d5e6f"`), or `None`; the registered route's § Choose coordinates and local output determines the value for a change                                                                                                                                 |

**Project Tag Propagation.** For a project evaluation bar, you MUST set the active `PROJECT_ID` in the template so `ImportHubContent` tags the criteria with `sagemaker:project-id`
and Lineage associates it to the project. Lineage reads a hub content's project from its
**versionless name**, not from the version this import creates, so the attribution covers the
criteria rather than the single version string — see
`../../projects/references/resource-association.md` § _Which ARN carries the tag_. Tag at import: a
tag added afterwards associates only if the content emits a further update event after it lands,
so a criteria imported without one may need manual AddAssociation. If no project is active, leave
`PROJECT_ID = None`. The registered route owns the monitoring-only exception.

A custom scorer's `Evaluator` is already a real `AWS/Evaluator` v2.1.0 ARN that declares the
plan's metrics the scorer emits (resolved in Step 4), so the import can proceed directly.

## Step 6c: Verify the returned ARN

Success is the returned ARN confirmed by a describe. After import, require the literal `HubContentArn: arn:aws:sagemaker:...` line and use its echoed environment. When resuming a `submitted` entry, use its recorded ARN and the verified environment; the entry does not prove availability. After reuse, use 6a's returned ARN and the verified environment; no import output exists. Confirm the content is readable from the same coordinates.

Use the `HubName` already in hand: the import's echoed environment, or the registered route's ARN hub. Only when no hub is known, resolve it. The account's AI Registry hub has a generated name — an opaque
52-character token — so **look it up by its display name rather than composing it**:

```bash
aws sagemaker list-hubs --region [REGION] --max-results 100 \
  --query "HubSummaries[?HubDisplayName=='AiRegistry-[REGION]-[ACCOUNT_ID]'].HubName" \
  --output text
```

Keep `--max-results 100` on the command, and ignore any `NextToken` in the response — both
mislead by default, and `troubleshooting.md` § _Resolving the AI Registry `HubName`_
explains why, and why the server-side name filter is no substitute.

Use `[HUB_NAME_OVERRIDE]` directly instead if the criteria lives in a hub other than the
account's AI Registry; on the registered-criteria route, see its § Choose coordinates and local output. If the lookup
prints nothing, or prints more than one name, **stop and
ask** — never guess a `HubName`, and never read an unresolved hub as "not registered".

Then describe the content:

```bash
aws sagemaker describe-hub-content --region [REGION] \
  --hub-name [HUB_NAME] --hub-content-type JsonDoc \
  --hub-content-name [HUB_CONTENT_NAME] --hub-content-version [HUB_CONTENT_VERSION] \
  --query '[HubContentArn, HubContentStatus]' --output json
```

`--hub-content-type` is the literal `JsonDoc`; `AWS/EvaluationCriteria` is the SubType inside
the document, not the wire type.

Report the ARN **verbatim from that output** — never a remembered, reconstructed, or truncated
one.

Branch on the describe's outcome and on nothing else:

- **It returns an ARN with status `Available`:** after an import, append a new entry with `python3 <skill-root>/references/directory-management/scripts/run_log.py write --project-dir <project-dir> --kind artifact --step <registration-step> --iteration <registration-iteration> --status registered --arn <returned ARN> --field document=<criteria-file>`, using the template's step and iteration (`../../directory-management/overview.md` § Run Log). Keep the `submitted` entry unchanged; reuse keeps its `reused` entry and does not establish authorship. Report that ARN as the registered criteria, and say that Hub is now the
  authoritative copy — the criteria file `specs/evaluation_criteria_v*.json` is advisory from here on
  (`evaluation-criteria-schema.md` § _Source of Truth_).
- **It returns another status:** report it and follow `troubleshooting.md` for pending, failed or deleting statuses. Do not hand off a version that is not `Available`.
- **The describe fails:** apply [registered-criteria-route.md](registered-criteria-route.md) § Read the registered version; [troubleshooting.md](troubleshooting.md) § Common errors supplies recovery. Report no registration success until the exact version is verified. Surface the error and ask whether to fix and retry or keep the criteria file. If the user keeps the file, record outstanding registration with the writer's `--kind incident --step <registration-step> --iteration 0 --status recorded` and the error as `evidence`; do not re-import or retry without approval.
- **The import itself failed with a `ValidationException`:** the entity doesn't conform — fix it
  against `evaluation-criteria-schema.md` / `cel-expression-guide.md` per
  the error, then re-run the import script.

  `../../model-evaluation/references/eval-criteria-input.md` Step A owns the evaluation handoff when registration is still unverified.

A monitoring configuration that names an earlier version of this criteria is repointed only when
the user asks, by Step 7D of `../../model-deployment/overview.md`.
