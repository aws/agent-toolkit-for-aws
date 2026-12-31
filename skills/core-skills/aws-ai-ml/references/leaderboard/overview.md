# Leaderboard

A leaderboard ranks the models a project has evaluated with SageMaker AI Model Evaluation, so the user can decide which model to deploy to a SageMaker endpoint. This reference reads the project's Customer Model Leaderboard using documented SageMaker APIs. Returns the leaderboard's required metrics and its candidates, with the latest value per metric and whether it has every required metric, for the agent to rank, explain, and hand off to deployment.

## Prerequisites

- **LeaderboardArn** — the project's leaderboard (`arn:aws:sagemaker:<region>:<account>:leaderboard/<name>`). You do not need it up front: Step 1 of the workflow resolves it from conversation context or `DescribeProject`, and only asks the user as a last resort.
- AWS credentials configured with permissions described in [minimum_iam_policy.md](references/minimum_iam_policy.md)
- The SDK environment has been verified (SDK version, region, execution role). If not done, activate the `sdk-getting-started` reference first.
- The SageMaker Python SDK's `sagemaker-core` package, which provides `Leaderboard` and `Candidate` and the `GetLeaderboard`, `ListCandidates`, `GetCandidate` and `AddCandidate` operations. When one of them is missing, the installed SDK is too old: upgrade it.
- Region: the leaderboard is available in a limited set of regions — see [Supported Regions and Quotas](https://docs.aws.amazon.com/sagemaker/latest/dg/regions-quotas.html) for the list.

## Principles

1. **Read by default; two confirmed writes**: the write exceptions are _Recover failed ingestion_ and _Add self-scored results_, each run only after the user approves its request (the request digest for recovery, the commands as shown for self-scored results). Never `DeleteCandidate`, `CreateLeaderboard`, or `DeleteLeaderboard`.
2. **Deterministic**: ranking, required-metrics coverage and the metric direction are computed by the script from the API responses and the metric names; state what it used. No scoring of your own.
3. **Client-side completeness**: `ListCandidates` returns every stored result and does not flag or drop incomplete candidates. The script compares each candidate against the leaderboard's `RequiredMetrics` and marks it `required_metrics_met: false` when any required metric is missing.
4. **Latest value wins**: a candidate can carry several results for the same criterion. The script keeps the value with the latest `RecordedAt` per (criterion, metric); the full history is available via `GetCandidate`.
5. **Shortlist, not the leaderboard**: `shortlist_table` caps the shortlist it returns. Show the candidates the user is choosing between; summarize the rest in one sentence. The full table lives in the leaderboard UI.
6. **Agent interprets**: the script collects facts; you explain why a candidate ranks where it does and what is missing.
7. **Use the SageMaker Python SDK**: `Leaderboard` and `Candidate` own API serialization and validation. The bundled scripts normalize their resource data for ranking and reporting; they do not compose SageMaker requests. The one exception is _Add self-scored results_, a single `aws sagemaker add-candidate` call per model. The Knowledge Base check reads Bedrock with boto3, because the SDK has no Bedrock Knowledge Base resources.

## Trigger

Routing lives in the skill's `SKILL.md` row for this reference (positive triggers and the "NOT for" cases). If the agent is reading this file, the reference is already active.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Adding arbitrary or external scores to the leaderboard (`AddCandidate`), such as scores the user pastes or another tool produced — supported writes are recovering one failed MLflow auto-ingestion (_Recover failed ingestion_) and adding results this conversation scored itself outside a SageMaker evaluation job (_Add self-scored results_)
- Showing the full leaderboard table in chat — the chat table is a shortlist; the full leaderboard lives in the leaderboard UI
- Notifying the user when an evaluation finishes or a candidate changes
- Deploying the selected candidate — this reference only selects; hand off to `model-deployment` per the handoff bullet in _Step 3: Present the shortlist_

## Workflow

### Step 1: Resolve the leaderboard

1. Use the `LeaderboardArn` from conversation context: the `projects` reference stores it there when it creates or describes the project (the PLAN.md header carries it too, so a resumed session has it).
2. Otherwise run `aws sagemaker describe-project --project-name <Project>` with the `Project` field of the PLAN.md header and read `ProjectConfigDetails.LeaderboardArn`. If it is empty, tell the user the project has no leaderboard and stop — never create one.
3. Only if there is no active project, ask the user for the leaderboard ARN, then proceed once you have it.

### Step 2: Read the leaderboard

Run the script directly — do not create a notebook:

```python
from list_candidates import get_leaderboard_snapshot, rank_candidates, shortlist_table
snapshot = get_leaderboard_snapshot(leaderboard_arn="arn:aws:sagemaker:us-west-2:123456789012:leaderboard/my-leaderboard", region="us-west-2")
ranking = rank_candidates(snapshot["candidates"], sort_metric=snapshot["default_sort_metric"])
table = shortlist_table(ranking["candidates"], snapshot["required_metrics"], sort_metric=ranking["sort_metric"])
```

`snapshot` contains `leaderboard` (name, required metrics), `candidates` (one entry per candidate with `latest_metrics`, `missing_required`, `required_metrics_met`, `model_ref`, and `dimensions`), `dimensions_readable`, and `errors`. Check `errors` first; an empty `candidates` list with an error is a setup problem, not an empty leaderboard.

`dimensions` is the candidate's Dimensions as a `{Key: Value}` map. A candidate evaluated with a Bedrock Knowledge Base (RAG) carries `RAG_KNOWLEDGE_BASE_ARN`, `RAG_NUMBER_OF_RESULTS`, usually `RAG_KNOWLEDGE_BASE_LAST_MODIFIED_TIME`, and `RAG_PROMPT_TEMPLATE_ARN` unless the default RAG prompt template was used. It has the same `model_ref`, dataset and criteria as the same model evaluated without retrieval; the `RAG_` dimensions are what make it a separate candidate. When `dimensions_readable` is `False`, the installed SDK drops Dimensions, so RAG candidates cannot be told apart from their baselines: say so and ask the user to upgrade the SageMaker Python SDK before comparing them.

`ranking` carries the ordered `candidates` (candidates with every required metric first, then the sort metric, then `CandidateId`), the `sort_metric`, and the `direction` it ranked by — `higher_is_better` or `lower_is_better` — with its `direction_source` (`heuristic` or `explicit`). When no explicit direction is given, the script infers one from the metric and criterion names using word-prefix hint lists (`LOWER_IS_BETTER_HINTS` / `HIGHER_IS_BETTER_HINTS` in `list_candidates.py`, which is authoritative — do not restate the words here); everything unmatched is higher-is-better, and `direction_source` reports `heuristic` versus `explicit`. When the user says which way a metric goes, pass `lower_is_better={"<metric>"}` (an empty set means every metric is higher-is-better); an explicit set replaces the heuristic.

`table["widget"]` holds the shortlist as `columns` and `rows` (string cells) — the data to render. `table["omitted_rows"]` and `table["omitted_columns"]` are for your prose.

**Which metric, and which way.** Decide the sort metric here, before you present: the default is an accuracy metric when the leaderboard requires one, otherwise the first required metric (`snapshot["default_sort_metric"]`) — but the user picks, so re-run `rank_candidates` with their choice when they name another metric. Direction follows `ranking["direction"]`; flip it with `lower_is_better` (above) when the user disagrees with the one the heuristic chose.

### Step 3: Present the shortlist

- Show the shortlist rows from `table["widget"]`; the decision columns are Required metrics met and the sort metric, which comes first after Candidate and Required metrics met. A RAG candidate's Candidate cell carries its usual label plus RAG, e.g. `llama-3-1-8b-ft (SFT + RAG)` or `Qwen3 14B (Baseline + RAG)`; say which Knowledge Base it used when the user compares it with the same model without retrieval. Two RAG rows of one model can read the same when they differ only in their Knowledge Base state or number of results; tell them apart by their `dimensions`. Let the host render it with whatever table control it provides — pass `table["widget"]`'s `columns` and `rows` plus your own `widget_id`, `label` and `name`, nothing else, since the host may reject unknown props; fall back to a markdown table where no such control exists. With fewer than two candidates, summarize in prose; no table.
- **Gate any comparison on having something to compare.** A comparison (base vs fine-tuned, or candidate vs candidate) needs at least two candidates on the leaderboard. When `candidates` is empty — an empty leaderboard — say there are no candidates yet, so there is nothing to rank or compare, and do not offer or suggest a comparison. When exactly one candidate is present, report that single candidate and say a comparison needs a second one; name the one still missing (e.g. the base model has not been scored on this leaderboard) rather than offering to compare against a candidate that is not there. In both cases, offer `model-evaluation` to score the missing model(s) so a comparison becomes possible — never fabricate the absent side or compare from partial data. (`candidates` empty with an `errors` entry is a setup problem, not an empty leaderboard — see Step 2.)
- State the sort metric and the direction you ranked by (`ranking["direction"]`), and why (the metric was chosen in Step 2). "Best" depends on the metric and its direction, so offer to re-sort when the user names another metric and to flip the direction when they disagree with the one used.
- Name every candidate that lacks a required metric, and the metrics it is missing. It ranks below all candidates that have every required metric, regardless of its scores; say so if it would otherwise lead.
- When `required_metrics` is empty, say the leaderboard defines no required metrics, so `required_metrics_met` is `n/a` for every candidate, and that required metrics can be set on the leaderboard. Do not offer to set them yourself.
- The leaderboard's `RequiredMetrics` is a coverage check (which metrics a candidate has been scored on), not the `EvaluationCriteria` bar authored with `eval-criteria`; say so rather than implying the bar was enforced.
- If the user asks why a candidate ranks where it does, call `get_candidate_details(leaderboard_arn, candidate_id, region)` and explain from its result `history`: which criterion, producer and `recorded_at` produced each latest value, and which required metrics never arrived.
- When you describe a RAG candidate, show its RAG settings from `dimensions`: the Knowledge Base (`RAG_KNOWLEDGE_BASE_ARN`), the number of results (`RAG_NUMBER_OF_RESULTS`), the RAG prompt template (`RAG_PROMPT_TEMPLATE_ARN`, or the default template when absent), and the Knowledge Base's last-modified time when it was evaluated (`RAG_KNOWLEDGE_BASE_LAST_MODIFIED_TIME`, or that none was recorded).
- **Knowledge Base changed since evaluation.** When the user views or compares a RAG candidate, check its Knowledge Base before presenting it as current: `from knowledge_base_freshness import check_knowledge_base_freshness`, then `freshness = check_knowledge_base_freshness(candidate["dimensions"])`, which reads the Knowledge Base in the region its ARN names. It recomputes the Knowledge Base's last-modified time now and compares it with the one recorded at evaluation; the rule and what it cannot detect are in the script's docstring. When `changed` is `True`, say the Knowledge Base's settings or synced documents changed after this candidate was evaluated (give both times), so its scores describe an earlier state, and offer `model-evaluation` to score it again; a new evaluation becomes a new candidate and this one keeps its scores. When `changed` is `None`, say why from the result: no time was recorded, a sync is running (`sync_in_progress`), or `errors` (an `AccessDeniedException` means the caller lacks the Bedrock reads in [minimum_iam_policy.md](references/minimum_iam_policy.md)). Never call a candidate current or stale without this result.
- If the leaderboard has no candidate for the one the user names, say so and offer `model-evaluation` (to score it) or _Verify ingestion_ (if they expected it there); do not compare from partial data.
- If more candidates or metrics exist than the table shows (`omitted_rows`, `omitted_columns`), say how many and where the full leaderboard is.
- If the user picks a candidate to deploy, confirm the pick and hand off to `model-deployment` by name, passing the candidate's full `model_ref` verbatim (never shortened with `...`) and its `EvalCriteriaArn`, then wait for the user before anything deploys. For a RAG candidate, also pass its RAG settings verbatim: `RAG_KNOWLEDGE_BASE_ARN`, `RAG_NUMBER_OF_RESULTS`, `RAG_PROMPT_TEMPLATE_ARN` (or that the default template was used) and `RAG_KNOWLEDGE_BASE_LAST_MODIFIED_TIME`. `model-deployment` deploys the model and gives the retrieval wiring and a snippet that builds the evaluated prompts. Do not deploy from this reference and do not call any `Create*` API — handing off the model reference is the action.

## Verify ingestion

Results normally reach the leaderboard through the MLflow auto-ingestion plugin: it calls `AddCandidate` and records the outcome on the run. First verify that path. When it failed and the run carries every input needed to recover it, _Recover failed ingestion_ may publish that run's metrics once with the execution role, after explicit user confirmation.

> **Run-specific presence check.** `verify_candidate_ingested` reads the run's `mlflow.sagemaker.leaderboard.candidate_id` tag first. A valid value is the service-issued CandidateId and is verified with `Candidate.get`; a present but empty tag reports ingestion failure, and the separate `candidate_id.error_message` tag supplies details when available. Legacy error-valued candidate-id tags also report failure. An absent outcome remains pending while the run carries the leaderboard ARN. This ordering prevents a candidate from an earlier run with the same model, dataset, and criteria from being reported as proof that the current run was ingested.

**Trigger:** when the user asks whether an evaluation reached the leaderboard — "did my results land on the leaderboard?", "why isn't my new candidate on the leaderboard?", "is the evaluation on the leaderboard yet?". This does not fire on its own when an evaluation finishes (this reference may not be loaded then); it runs when the user asks.

### Step 1: Collect the inputs

1. The leaderboard ARN (Step 1 of the workflow above).
2. The evaluation's `ModelRef`, `DatasetArn` and `EvalCriteriaArn` from that MLflow run's leaderboard tags. `ModelRef` is the evaluated endpoint ARN, model-package ARN, or model id. `DatasetArn` may be absent; pass an empty string then.
3. All of the MLflow run's tags, read with the MLflow client already in use by `model-evaluation`, passed as a plain dict. Three tags matter below, named by constants in `list_candidates.py` (the authority for the exact names, so a rename updates one home): the **ARN tag** (`INGESTION_TAG_ARN`), which the evaluation service stamps when the job was given a leaderboard ARN and which opts the run in; the **candidate-id tag** (`INGESTION_TAG_CANDIDATE_ID`), whose service-issued CandidateId means success and whose empty value means failure; and the **error tag** (`INGESTION_TAG_ERROR`), which carries failure details when available. A run evaluated with a Knowledge Base also carries its RAG settings (`INGESTION_RAG_TAGS`), which the check compares with the candidate's `RAG_` dimensions.

If any of these ARNs cannot be resolved from context, ask the user for them, then proceed once you have them.

### Step 2: Check the leaderboard

```python
from list_candidates import verify_candidate_ingested
check = verify_candidate_ingested(leaderboard_arn, model_ref, dataset_arn, eval_criteria_arn, region, run_tags=run.data.tags)
```

`check["present"]` is `True` only when the CandidateId recorded on this run resolves to a candidate whose model, dataset, criteria, prompt template and `RAG_` dimensions match the evaluation, so a RAG run is never confirmed by the same model's candidate without retrieval, or the reverse. It is `False` when the run records a failed, pending, mismatched, or absent ingestion outcome, and `None` when the candidate read could not establish presence. `check["candidate_id"]` is the value recorded on the run when it is a valid CandidateId. `check["status"]` names the cause and `check["diagnosis"]` carries the explanation to quote verbatim; the action to take per status:

| `status`                | `present` | Meaning                                       | Action |
| ----------------------- | --------- | --------------------------------------------- | ------ |
| `ingestion_failed`      | `False`   | The candidate-id tag is empty or the run carries an ingestion error | Quote `check["diagnosis"]`. When `check["hint"]` is set, the error both names `AddCandidate` and indicates `AccessDenied` / `not authorized`, so the typical cause is that the MLflow app role lacks `sagemaker:AddCandidate`. Reason from the complete error: an explicit deny, permissions boundary or SCP cannot be lifted by a grant; for an ordinary missing allow, offer the Grant in [minimum_iam_policy.md](references/minimum_iam_policy.md) § MLflow app role for future runs, or offer _Recover failed ingestion_ to publish this run's metrics with the execution role. The user decides. When no error detail is available, do not invent a cause. |
| `pending`               | `False`   | The recorded CandidateId is not visible yet, or the candidate-id tag is absent while the ARN tag is set | Retry the read in a moment. After three reads about 30 seconds apart, this statement replaces the diagnosis' retry advice: with the id in the tag, say the plugin recorded that candidate id and this check found no matching candidate; with only the ARN tag, read the run's status with the MLflow client: a run still `RUNNING` has no outcome yet (wait for it to finish), a `FAILED` or `KILLED` run is never ingested, and a `FINISHED` run with no outcome was skipped or failed without a tag; a diagnosis naming another leaderboard means the job was given that leaderboard's ARN. |
| `id_mismatch`           | `False`   | The recorded CandidateId resolves to another evaluation | Quote the CandidateId and confirm the run's model, dataset, criteria, prompt template and RAG tags. |
| `not_tagged`            | `False`   | No ARN tag and no outcome on the run          | Auto-ingestion never ran; the results exist only in MLflow. Offer to re-run the evaluation with the leaderboard ARN (`../model-evaluation/references/tag-propagation.md` § Leaderboard ARN Tag Propagation), a new job that costs like the first; the user decides. |
| `unknown`               | `False`   | `run_tags` not supplied                       | Fetch the run's tags and call again. |
| `leaderboard_not_found` | `None`    | `GetCandidate` says the leaderboard is absent | Confirm the leaderboard ARN and region, then call again. |
| `error`                 | `None`    | Throttling, a botocore error, or no operation | Retry after a throttle; upgrade the SageMaker Python SDK when the code is `OperationNotInModel` or `DimensionsNotInModel` (a RAG run whose candidate's Dimensions the installed SDK cannot read). Do not report the candidate as present or absent. |

### Step 3: Report

- When `present` is `True`, state plainly that the candidate is on the leaderboard, naming the `CandidateId` and the number of results ingested.
- When `present` is `False`, state plainly that it is not, then quote `check["diagnosis"]` verbatim (after the `pending` row's three reads, its statement replaces the diagnosis' retry advice) and give the single next action the table lists for that status. For `ingestion_failed`, retrying the read does not fix it (reserve retry for `pending`); offer _Recover failed ingestion_ only when its prerequisites are met. Never improvise another `AddCandidate` payload.
- When `present` is `None`, say that presence is unknown; do not assert that the candidate is present or absent. Give `check["diagnosis"]` and the next action from the table (confirm the ARN and region, retry, or re-run the setup).
- When it is present, continue with _Step 3: Present the shortlist_ if the user wants to know how the new candidate ranks.

## Recover failed ingestion

Use this only after `verify_candidate_ingested` returns `ingestion_failed` for a specific MLflow run. It recovers that run's failed auto-ingestion; it is not a general way to add or edit leaderboard scores. The portable template uses the SageMaker Python SDK's typed `Candidate.create` API and imports no implementation from the installed skill.

1. Read `code_templates/recover-ingestion.py` and copy it to the user's project as a `.py` script. This recovery has a validated script-mode path only; notebook mode has no validated workflow. Its dependencies are `mlflow`, `sagemaker-mlflow`, and the SageMaker Python SDK.
2. Fill these placeholders from the completed evaluation:
   - `[MLFLOW_TRACKING_URI]`: the SageMaker MLflow app ARN already used by the evaluation, such as `arn:aws:sagemaker:us-west-2:123456789012:mlflow-app/evaluations`.
   - `[RUN_ID]`: the 32-character hexadecimal MLflow run id found by searching that tracking server for `mlflow.sagemaker.leaderboard.reference.evaluation_job_arn` equal to the evaluation job ARN.
   - `[REGION]`: the region recorded for the evaluation, such as `us-west-2`.
   - `[APPROVED_REQUEST_SHA256]`: leave this placeholder unchanged on the first run.
3. Run the template once. It reads the run, constructs typed `LeaderboardCandidateConfig` and `LeaderboardEvaluationResult` values, and asks `Candidate.create` to own request serialization and validation. A run evaluated with a Knowledge Base also sends its RAG settings as the candidate's `Dimensions`, so the metrics reach the RAG candidate, not the same model's candidate without retrieval; with a SageMaker Python SDK that cannot send Dimensions, the script stops before writing and asks the user to upgrade the SDK. It prints the execution role, candidate inputs, metrics, two writes, and request digest without writing.
4. Present that summary to the user. The approval covers using the execution role's `sagemaker:AddCandidate` permission to append the run's metrics and then replacing the run's empty `candidate_id` tag with the returned CandidateId. The candidate append is not reversible through this workflow; `DeleteCandidate` could remove the whole same-subject candidate and earlier results. Recovery does not rerun evaluation or model inference, though ordinary service storage/API charges may apply.
5. ⏸ Wait for explicit approval of that digest. No answer, rejection, timeout, or changed request means no write.
6. After approval, replace `[APPROVED_REQUEST_SHA256]` with the approved digest and rerun the same script. `Candidate.create` calls `AddCandidate` and reads the returned candidate; the script then updates the MLflow tag and verifies this run's `SourceId` and metrics. A tag-write failure or history mismatch reports `written_unverified` with the CandidateId and must not trigger another `Candidate.create`. A `ClientError` from the SDK's immediate `GetCandidate` read-back reports `written_unverified` without a CandidateId. A transport-level `BotoCoreError` cannot identify whether `AddCandidate` or the read-back failed, so it reports `write_status_unknown`; do not retry until the leaderboard is checked for this run's `SourceId`.
7. The stable `ClientToken` is derived from the MLflow run id and end time, matching automatic ingestion. Never submit a changed payload for the same approved digest or claim that recovery replaced an earlier append.

## Add self-scored results

Use this when this conversation scored models outside a SageMaker evaluation job: you sent the test rows to each model yourself and scored the outputs with a local script, because the user asked for that instead of a SageMaker evaluation job. Those results never reach the leaderboard on their own, since only the MLflow run of a SageMaker evaluation job is auto-ingested. Each model is added with one `aws sagemaker add-candidate` call, which records its result with `Producer` `EXTERNAL`.

**Trigger:** the user accepts an offer to add those results to the leaderboard, or asks directly ("add the results to the leaderboard", "put v2 on the leaderboard").

### Step 1: Collect the inputs

1. The leaderboard ARN, resolved as in Step 1 of the workflow above. When the project has no leaderboard, say so and stop; never create one.
2. A registered `EvaluationCriteria` hub-content ARN that describes the scoring, verified with `aws sagemaker describe-hub-content`. `AddCandidate` requires one. When the conversation has none, say the leaderboard needs a registered criteria to file these results under and offer `eval-criteria` to register one that matches the scoring script (for an exact-match script, the metric it computes). Never invent an ARN, and never reuse a criteria whose metrics the script did not compute.
3. The versioned hub-content DataSet ARN of the test rows, when they are a registered DataSet. Otherwise leave `[DATASET_ARN]` unfilled; the candidate then carries no dataset.
4. For each scored model: its `model_ref` (the endpoint ARN for an endpoint, the same form a SageMaker evaluation job uses, so the result joins that model's candidate from a managed evaluation with the same dataset and criteria), a `display_name`, the metrics the script produced, and `scored_at`, the UTC time the scoring finished.

### Step 2: Check coverage

Read the leaderboard with Step 2 of the workflow above and compare each model's metric names with `snapshot["required_metrics"]`. Results are filed under the criterion name `default`, the name automatic ingestion uses. When a model lacks a required metric, say which ones, and that the candidate will rank below candidates that have every required metric, before asking for approval.

### Step 3: Write, after approval

Build one `add-candidate` command per scored model from the Step 1 values and show them all, filled in, with the SageMaker execution role (`ROLE_ARN` from `sdk-getting-started`). The commands run as that role: the session's credentials are the execution role, so they need no `--profile` or assumed role. Do not run any of them yet.

When `sdk-getting-started` could not detect the role and the user typed `ROLE_ARN` in, the session is not running as that role. Say so, do not run the commands, and give them to the user to run with that role's credentials.

```bash
SOURCE_ID="self-scored-$(python3 -c 'import hashlib,sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest()[:48])' '<model-ref>|<dataset-arn or empty>|<eval-criteria-arn>|<metrics-json>|<scored-at>')"
aws sagemaker add-candidate --leaderboard-arn <leaderboard-arn> --display-name <display-name> --region <region> --query CandidateId --output text \
  --candidate-config '{"CustomerModelConfig":{"ModelRef":"<model-ref>","DatasetArn":"<dataset-arn>","EvalCriteriaArn":"<eval-criteria-arn>"}}' \
  --evaluation-results '[{"CriterionName":"default","Metrics":<metrics-json>,"Producer":"EXTERNAL","SourceId":"'"$SOURCE_ID"'","RecordedAt":"<scored-at>"}]' \
  --client-token "${SOURCE_ID#self-scored-}"
```

- `<model-ref>` and `<display-name>` are the model's Step 1 values. `<scored-at>` is the UTC scoring time as `2026-11-21T19:41:00Z`.
- `<metrics-json>` holds every metric the script computed, as numbers, in one canonical form: `json.dumps(metrics, sort_keys=True, separators=(",", ":"))`, for example `{"exact_match":0.8}`. Use that exact text in both places, because a different key order, spacing or number format (`0.80`) changes `SOURCE_ID` and the result would be appended twice.
- `SOURCE_ID` follows the model, dataset, criteria, metrics and scoring time, so rerunning the same command does not append the result twice. `<scored-at>` is the same text in it and in `RecordedAt`.
- `CriterionName` is always `default`, the name automatic ingestion uses, so the leaderboard's required metrics count.
- Leave `"DatasetArn"` out of the JSON, and the `|` field of the identity string empty, when the rows are not a registered DataSet. Never send an empty string.

⏸ Wait for explicit approval of the commands as shown. The approval covers using the SageMaker execution role's `sagemaker:AddCandidate` permission to append each listed model's metrics to the leaderboard, marked as externally produced. The append is not reversible through this workflow; `DeleteCandidate` could remove the whole candidate and earlier results. It does not rerun inference or scoring, though ordinary service storage/API charges may apply. No answer, rejection, timeout, or a changed value means no write; a changed value needs its own approval.

After approval, run only the approved commands, one model at a time, in the order shown. Each prints the `CandidateId` on success. Read it back before reporting it: `aws sagemaker get-candidate --leaderboard-arn <leaderboard-arn> --candidate-id <candidate-id> --region <region> --query "EvaluationResults[?SourceId=='<source-id>'].Metrics"` must return the metrics that were written. An empty result means the write is unverified: report the `CandidateId` and do not run the command again.

| Outcome of the command | Action |
| ---------------------- | ------ |
| `CandidateId` printed, read-back matches | Report the `CandidateId` |
| `AccessDeniedException` | Quote the error verbatim and stop before the next model. The execution role lacks the grant in [minimum_iam_policy.md](references/minimum_iam_policy.md) § AddCandidate grant; the user applies it |
| Another service error (`ConflictException`, `ResourceNotFound`, `ValidationException`) | Quote the error verbatim and stop before the next model. Do not change the payload to get past it |
| A connection error or timeout | The write may or may not have happened. Stop, and do not run the command again until `aws sagemaker list-candidates --leaderboard-arn <leaderboard-arn>` and `get-candidate` show whether this `SourceId` is there |
| `invalid choice` for `add-candidate` | The installed AWS CLI has no leaderboard commands. Upgrade it (see Troubleshooting) |

Say which models were not attempted after a stop, and rerun only those once the cause is resolved.

### Step 4: Report

Name each model's `CandidateId` and status. Say that these results were scored outside a SageMaker evaluation job and are recorded as externally produced. Then offer _Step 3: Present the shortlist_ to show how they rank.

## Troubleshooting

### The script reports `OperationNotInModel`, or the CLI says `invalid choice` for a leaderboard command

The installed SageMaker Python SDK or AWS CLI has no leaderboard operations, so it is too old. Upgrade it, then start a fresh Python process.

### `AccessDeniedException` on `GetLeaderboard`, `ListCandidates` or `GetCandidate`

The caller's role lacks `sagemaker:GetLeaderboard`, `sagemaker:ListCandidates` or `sagemaker:GetCandidate` on the leaderboard ARN — or `sagemaker:DescribeProject` on the project, when Step 1 resolves the ARN from it. Attach the policy in [minimum_iam_policy.md](references/minimum_iam_policy.md); `AmazonSageMakerFullAccess` also covers these actions.

### `ResourceNotFound` for the leaderboard

One of three causes: the leaderboard was deleted (it persists after `DeleteProject`, so re-check the ARN with the user); the leaderboard was created in another region or account, so the client's region and credentials must match where it was created; or the region in the ARN and the client's region differ.

### `ResourceLimitExceeded` when adding a candidate

The leaderboard or the account has reached a service quota, so `AddCandidate` refused the append. Tell the user, and do not rerun the script or the command, or delete candidates to make room. Quota changes go through Service Quotas or AWS Support.

## References

- [Minimum IAM Policy](references/minimum_iam_policy.md)
- `projects` reference — where `LeaderboardArn` comes from
- `sdk-getting-started` reference — verifies the SDK environment (SDK version, region, execution role)
- `model-deployment` reference — where a selected candidate goes
