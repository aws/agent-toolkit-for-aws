# Read Monitoring Results

Read-only sub-workflow of the deployment reference, entered from its Step 7E. It reports what the scheduled runs of a monitoring configuration found: per run, how many traces were read, sampled, and scored and what share passed the criteria; across runs, the trend; and per trace, the lowest scores with the judge's explanation.

## Prerequisites

- The SDK environment has been verified. If not done, activate `sdk-getting-started` first. Carry its `REGION` from conversation context exactly as Step 4 of [its setup reference](../../../sdk-getting-started/references/sagemaker-python-sdk-setup.md) says; results live in CloudWatch.
- AWS credentials with the permissions in [minimum_iam_policy.md](minimum_iam_policy.md) § Reading monitoring results (and § Reading monitoring configurations for that lookup); the CloudWatch Omni read of § Named traces also needs that section's optional Omni statements, and falls back to the Logs grants without them.
- For the CloudWatch Omni read, an AWS CLI that has the `cloudwatchomni` command. A CLI without it falls back to CloudWatch Logs.

## Principles

1. **Numbers come from the records.** Every count, rate, and score in the report is a value a record carries, or a count or a mean a query takes over result events; sort and count in the query, estimate nothing, and round nothing into a verdict. A run that scored nothing says nothing about the model, so it is reported as unscored, never as passing or failing.
2. **Nothing is changed here.** No configuration, endpoint, or role is touched; a run that did not score is explained by Step 7C of the deployment overview.
3. **Traces are named, not shown.** A result event carries the trace id, the score, and the judge's explanation, not the prompt or the response: those are in the endpoint's trace stream and in the judge spans a run adds to the results stream (`name` starting with `chat` and a space), which no query here selects. Name the trace id and say where the trace is; quote an explanation only for a trace the report names, since it can echo customer text.
4. **Capture is read from the endpoint, never inferred from the logs**, as principle 4 of [diagnosis-workflow.md](diagnosis-workflow.md) says: a log group or stream that is missing shows only that nothing has landed there. This file recommends no change to the endpoint.

## Requirements

- **Endpoint** and **AWS region**: the endpoint whose traces are scored, and the region it is deployed in; results belong to the endpoint's log groups, also for traces an inference component on it served
- **Configuration name**: optional; narrows the report to one configuration when several monitor the endpoint
- **Time range** and **how many low-scoring traces**: default to the last 24 hours and the 10 lowest unless the user says otherwise
- **Named traces**: optional; the trace ids the request names, as principle 1 of [trace-dataset-workflow.md](trace-dataset-workflow.md) defines them. When the request names traces, its own window is the time range and § Named traces below is the whole read

## Step 1: Collect Inputs

Look for them where Step 1 of [status-workflow.md](status-workflow.md) looks: the conversation, then project files, then the user; an inference component the user names is read for its endpoint as that step says. When no endpoint is known, find the monitored ones as Step 2 of that file does and offer them; when several configurations monitor the endpoint, list them the same way and ask which. A status check earlier in the conversation already names them and their schedule, and the schedule says how many runs the range should hold.

⏸ Wait for user response if any values are missing.

## Step 2: Query the Records

Each run writes to an `sm-eval-results` stream one summary, the only line there that carries `traces_read`, and each scored trace's results as `gen_ai.evaluation.result` events (§ Result events). The stream is in either of the endpoint's log groups, `/aws/sagemaker/Endpoints/<endpoint-name>` or `/aws/sagemaker/Endpoints/<endpoint-name>/traces`, and runs of one endpoint can have written to both; each run summary names its group as `destination_log_group`. Read them with CloudWatch Logs Insights, adapting the queries below to the question asked; they are starting points, not a fixed report. The summary line, and the metric names and dimensions it declares, are what the service writes (this may change): result events in a range with no summary are reported as that, never as a range without runs, and a run whose summary counts scored traces while no result event of its window is found is reported as that, never as traces without a result or without a failed condition. First find the groups, because a query over a missing group fails and an empty result cannot tell "no results yet" from "none in the range":

- `aws logs describe-log-groups --log-group-name-prefix /aws/sagemaker/Endpoints/<endpoint-name> --region <region>` lists both names when they exist (keep exact matches only) with each group's `creationTime`
- `aws logs describe-log-streams --log-group-name <log-group> --log-stream-name-prefix sm-eval-results --region <region>` for each group found says whether it holds the stream; its `lastEventTimestamp` is the last write, updated usually within an hour of it

Run each query over every group that holds the stream with `aws logs start-query --log-group-names <results-log-groups> --start-time <range-start-s> --end-time <range-end-s> --query-string '<query>' --region <region>` (epoch seconds; one query covers the groups together; leave out a group whose `creationTime`, in milliseconds, is after the range end, since the query is rejected for it, and when that leaves none, start no query: the no-rows row below applies) and read it with `aws logs get-query-results --query-id <query-id> --region <region>` until `status` is `Complete`. Every field name that contains a dot, a nested path or a flattened key alike, goes in backticks. The configuration name is the top-level `aws.sagemaker.model_monitor.config_name` on a summary and `attributes.aws.sagemaker.model_monitor.config_name` on a result event: when a configuration is named, append ``and `aws.sagemaker.model_monitor.config_name` = "<configuration-name>"`` to the filter of each query over summaries; the queries over result events already filter on theirs.

### Named traces

When the request names traces, read only their result events: skip the other sections of this step, which read whole runs, and the group lookup above, which only the Logs fallback below uses. The ids take the form the `[TRACE_IDS]` row of [trace-dataset-workflow.md](trace-dataset-workflow.md) gives, and each query below names at most 100 of them, as that sub-workflow's template does (`TRACES_PER_QUERY`). Both reads below run from the request's start to one minute after its end, which covers a request that gives its end rounded down to the minute. Read the events first through CloudWatch Omni, which needs no log-group lookup, in a session of its own, unless an earlier Omni read in this conversation found no `cloudwatchomni` command or was denied and nothing has changed since:

1. Open the session with `aws cloudwatchomni start-telemetry-query-session --region <region>` and keep its `sessionId`.
2. Start the query below with `aws cloudwatchomni start-telemetry-query --session-id <session-id> --query-string '<sql>' --region <region>`, each single quote of the statement written as `'\''` inside those quotes, one query per batch of ids, all in this session.
3. Read each query with `aws cloudwatchomni get-telemetry-query-results --query-id <query-id> --region <region>` until it reports `Complete` (the CLI pages through the rows itself; an SDK call follows `nextToken` until it is absent); `Failed`, `Cancelled`, or no `Complete` after about two minutes is a read that did not happen.
4. Stop the session after the last batch with `aws cloudwatchomni stop-telemetry-query-session --session-id <session-id> --region <region>`, whatever the queries' outcome, since open sessions count against a per-region quota (Service Quotas code `L-B78F8A6D`).

```sql
SELECT traceId, attributes['aws.sagemaker.model_monitor.config_name'] AS config, attributes['aws.sagemaker.evaluation.role'] AS role, attributes['gen_ai.evaluation.name'] AS eval_name,
       attributes['gen_ai.evaluation.score.value'] AS score, attributes['gen_ai.evaluation.score.label'] AS label, attributes['aws.sagemaker.evaluation.expression'] AS expression,
       attributes['gen_ai.evaluation.explanation'] AS explanation, attributes['aws.sagemaker.evaluation.status'] AS eval_status, attributes['error.type'] AS error_type
FROM logs.default WHERE eventName = 'gen_ai.evaluation.result' AND `aws.sagemaker.endpoint.name` = '<endpoint-name>'
  AND traceId IN ('<trace-id>', '<trace-id>') AND `@timestamp` BETWEEN to_timestamp_nanos(<start-epoch-ms> * 1000000) AND to_timestamp_nanos(<end-epoch-ms> * 1000000)
```

`logs.default` holds every log record the account forwards, whatever its log group, so the endpoint predicate keeps the read to the endpoint the Logs fallback reads. Add `AND attributes['aws.sagemaker.model_monitor.config_name'] = '<configuration-name>'` when a configuration is named; without it, a trace several configurations score has rows from each. A row is one scorer output or one pass condition of a trace (§ Result events). Every value comes back as a string, an empty one for an attribute the event does not carry.

**When Omni cannot answer.** Read from CloudWatch Logs instead, and say which source each answer came from, when:

- the CLI has no `cloudwatchomni` command;
- a call is denied;
- opening the session is refused with `ServiceQuotaExceededException` (the account's open sessions are at their quota, so a retry cannot succeed);
- a call fails in any other way (a `ValidationException`, a server error, an endpoint that cannot be reached);
- a query ends `Failed` or `Cancelled`, or does not complete in about two minutes;
- a result reports `partialResults` with `partialResultsDetected` true, so some rows may be missing;
- a named trace has no row;
- a named trace's rows lack a configuration or a condition that the request names.

The last two cases send only that trace to Logs; the others send every named trace, since the Omni read did not happen. A `ThrottlingException` is retried once, a few seconds later, before it counts as a failed call; a stop that fails after the rows were read is reported and leaves them as read.

**Fallback: CloudWatch Logs Insights.** Find the groups and run the query as the opening of this step says, over the same range:

```text
fields @timestamp, @message
| filter @logStream = "sm-eval-results" and eventName = "gen_ai.evaluation.result" and traceId in ["<trace-id>", "<trace-id>"]
```

When a configuration is named, the filter also takes ``and `attributes.aws.sagemaker.model_monitor.config_name` = "<configuration-name>"``. Read a named trace that has no row again, with the end moved as § Result events says for results stored late. Report one that has no row there either as having no result in the range, never as passing; when the range ended within the last hour, add that a scoring run may not have reached it yet, since runs write their results minutes after the traces they score. When Logs returns, over the same range, events that a completed Omni read did not return, say that the Omni read did not return them. Omni returns only what the account's CloudWatch Dataset integration had forwarded when it was read: results from before forwarding started may be missing, and a run's events reach it shortly after they are written. Whether forwarding is set up is Step 7C of the deployment overview.

Step 3 reads the runs, which this read does not return, so a named-traces read goes from here straight to the named-traces paragraph of Step 4.

### Summary metric contract

For metric namespace, dimension names and units, query `fields @message | filter @logStream = "sm-eval-results" and ispresent(traces_read) | sort @timestamp desc | limit 1` with the configuration filter above. Use a range covering that configuration's last run; widen an empty short range before reporting that its contract cannot be read.

Read `metric_namespace` and the raw summary's `_aws.CloudWatchMetrics` metadata. Match each dimension name to its value in the same row to identify the endpoint-only set and the endpoint/configuration pair. Metric definitions there supply names and units. Missing or ambiguous metadata leaves the metric contract unverified; report it rather than constructing dimension names. An absent or null pass rate supplies no quality verdict.

### Runs, newest first

```text
fields @timestamp, `aws.sagemaker.model_monitor.config_name` as config_name, status, reason, window_start, window_end, traces_read, traces_sampled, samples_scored, samples_unscored, traces_parse_errors, `criterion_verdict.pass_rate`, `criterion_verdict.passed`, `criterion_verdict.failed`, `criterion_verdict.unevaluable`, `criterion_verdict.expression`, `criteria.name`, `criteria.version`, metric_namespace, source_log_group, destination_log_group
| filter @logStream = "sm-eval-results" and ispresent(traces_read)
| sort @timestamp desc
| limit 50
```

When the endpoint serves several models, the summary lists each model's verdict itself, as `criterion_verdict_by_model`: read it from the raw summary (`fields @message` with this query's filter).

### Result events

A run decides each trace by the criteria's pass conditions: a trace failed when one of its conditions failed. Its results for a trace are `gen_ai.evaluation.result` events: one `METRIC` event per scorer output and one `PASS_CONDITION` event per condition, told apart by `attributes.aws.sagemaker.evaluation.role`. `attributes.gen_ai.evaluation.name` names the event, and `attributes.aws.sagemaker.evaluation.output` the output or the condition alone. A numeric output scores in `attributes.gen_ai.evaluation.score.value` and a categorical one in `attributes.gen_ai.evaluation.score.label`, where a condition's verdict is `pass` or `fail`, with its rule in `attributes.aws.sagemaker.evaluation.expression`; a scored `METRIC` event carries the judge's `attributes.gen_ai.evaluation.explanation`; and every event of a trace lists its failed conditions as `attributes.aws.sagemaker.evaluation.failed_conditions.0`, `.1`, and so on.

An output or a condition that was not decided says so in `attributes.aws.sagemaker.evaluation.status`:

- `NOT_APPLICABLE`: on an output, the scorer did not apply to the trace; on a condition, it reads such an output, and counts neither as passed nor as failed.
- `ERROR`, with the error type in `attributes.error.type`: on an output, the scorer failed, and wrote one `METRIC` event named after the scorer alone (its type is, for example, `JUDGE_OUTPUT_UNPARSABLE`, `InvokeFailed` or `REFERENCE_REQUIRED`); on a condition, the type says why it was not decided, most often `missingMetric`: no scorer emitted an output it reads (a failed scorer's, for example), so a trace no other condition failed is not counted as passed.

Every event names its configuration, in `attributes.aws.sagemaker.model_monitor.config_name`, and its run, by the `window_start` and `window_end` of that run's summary, in `attributes.aws.sagemaker.evaluation.window_start` and `.window_end`. When an event is stored is observed service behaviour (this may change). A run stores a trace's events at the time the trace began, which can be shortly before the run's `window_start`; for a trace served more than 23 hours before the run wrote, at the time it scored the trace, after `window_end` and before its summary. So a read over a stretch of traffic finds the events of the traces served in it, except the ones stored late; a read that ends 25 hours after the stretch finds those too, on a schedule of up to a day. Run the two queries below from ten minutes before the `window_start` of the earliest run the runs query returned to the range's end: that holds every event of the runs returned, and each row's `window_start` names its run. Report an event stored outside these bounds (after its run's summary, or more than ten minutes before its `window_start`) with both times, since a read here would miss others like it. Splice a name read from an event into a query only when it is letters, digits and `_ . : / -`; report any other value instead of querying with it.

Each run's conditions and outputs: for a condition, the traces under each verdict and the ones not decided; for a numeric output, the mean, in a row for each label where a built-in judge's output carries its label too; for a categorical one, the traces under each value; and the scorers that failed or did not apply:

```text
fields `attributes.aws.sagemaker.evaluation.window_start` as window_start, `attributes.aws.sagemaker.evaluation.role` as role, `attributes.gen_ai.evaluation.name` as eval_name, `attributes.aws.sagemaker.evaluation.output` as output_name, `attributes.aws.sagemaker.evaluation.expression` as expression, `attributes.gen_ai.evaluation.score.label` as label, `attributes.gen_ai.evaluation.score.value` as score, `attributes.aws.sagemaker.evaluation.status` as eval_status, `attributes.error.type` as error_type
| filter @logStream = "sm-eval-results" and eventName = "gen_ai.evaluation.result" and `attributes.aws.sagemaker.model_monitor.config_name` = "<configuration-name>"
| stats count(*) as traces, avg(score) as mean by window_start, role, eval_name, output_name, expression, label, eval_status, error_type
```

The lowest-scoring traces for one numeric output, `<eval-name>` being its `eval_name` above, with a failed condition of each and the judge's explanation:

```text
fields @timestamp, traceId, `attributes.gen_ai.request.model` as model, `attributes.gen_ai.evaluation.score.value` as score, `attributes.aws.sagemaker.evaluation.failed_conditions.0` as failed_condition, `attributes.gen_ai.evaluation.explanation` as explanation, `attributes.aws.sagemaker.evaluation.window_start` as window_start
| filter @logStream = "sm-eval-results" and eventName = "gen_ai.evaluation.result" and `attributes.aws.sagemaker.model_monitor.config_name` = "<configuration-name>" and `attributes.gen_ai.evaluation.name` = "<eval-name>" and ispresent(`attributes.gen_ai.evaluation.score.value`)
| sort score asc
| limit 10
```

### Longer trends

For a trend longer than the rows cover, `aws cloudwatch get-metric-statistics --namespace <metric_namespace> --metric-name <verified-pass-rate-metric> --dimensions Name=<endpoint-dimension-name>,Value=<endpoint-name> --statistics Average --period 3600 --start-time <range-start> --end-time <range-end> --region <region>`. Use only the namespace and dimension names verified by § Summary metric contract for these result reads. Add `Name=<configuration-dimension-name>,Value=<config-name>` for one configuration; the endpoint-only series blends its configurations. Creating an alarm while publication is unverified follows the separate confirmed fallback in [quality-alarm-details.md](quality-alarm-details.md).

A command that fails is a read that did not happen: report it as missing information, never as a finding, and point an `AccessDenied` message at [minimum_iam_policy.md](minimum_iam_policy.md) § Reading monitoring results.

In this report, a denied `logs:DescribeLogStreams`, `logs:StartQuery` or `logs:GetQueryResults` usually means the caller's policy lacks the `QueryResultRecords` or `ReadQueryResultsAndMetrics` statement of [minimum_iam_policy.md](minimum_iam_policy.md) § Reading monitoring results, or scopes `QueryResultRecords` to other log groups: quote the denial, give the user both statements with what each exposes (the queries need both; `QueryResultRecords` narrowed to this endpoint's two log groups as the Scoping Notes say; `REGION` from the context, `ACCOUNT_ID` from the context or `aws sts get-caller-identity --query Account --output text`), report what the lookups already showed, and stop there. A caller holding both is usually denied by a permissions boundary, a service control policy, a session policy, a condition on its statements or an explicit deny, which the user checks. A page-by-page read of the results stream has no validated workflow in this reference; if the user asks for one, say so and proceed with best-effort guidance.

## Step 3: Read the Facts

A named-traces read skips this step, as § Named traces says. The first two rows are about the whole result; the rest apply to each run. Take the first row that matches; it decides what the report can say. A `status` no row names is reported verbatim with the run's counts and no statement about quality.

| Fact                                                                     | What it means                                                                                                                                                                                                                   | What to do                                                                                                                                                                                                                                                                                                                                                                                                |
| ------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| No group holds an `sm-eval-results` stream, or none of the groups exists | No run has written results yet; this shows nothing about trace capture (principle 4)                                                                                                                                            | Say so, name no cause and no remedy, and enter the diagnosis sub-workflow (Step 7C of the deployment overview): its script reads the endpoint's capture settings and the log groups, and its Step 4 finds the cause                                                                                                                                                                                       |
| The runs query returns no rows                                           | Runs have written results, but none inside the range                                                                                                                                                                            | Report the newest stream's `lastEventTimestamp` as the last write and offer to query a range that includes it                                                                                                                                                                                                                                                                                             |
| A run's `status` is `INSUFFICIENT_DATA`                                  | That run found no scorable trace in `source_log_group` during its window: `traces_read` 0 means none at all, otherwise every trace read was incomplete or fell outside the sample; `reason` says which when the run carries one | Report the counts, `reason`, and `source_log_group`, and make no statement about quality; when every run in the range says this, why they found nothing to score is Step 7C of the deployment overview, whose script says where the endpoint's traces are                                                                                                                                                 |
| A run's `status` is `TRACE_FORMAT_NOT_SUPPORTED`                         | Every record the run read in `source_log_group` failed to parse as a trace (`traces_parse_errors`)                                                                                                                              | Report it as a run that could not read its traces, with the count and `source_log_group`; whether the traces are elsewhere is Step 7C of the deployment overview                                                                                                                                                                                                                                          |
| `criterion_verdict.pass_rate` is absent on a `SCORED` run                | The run has no rate for its window: `criterion_verdict.unevaluable` counts the traces it could not decide, and its passed and failed counts, when it has any, do not make one                                                   | Report that the run has no rate, never one worked out from the counts, and leave it out of the trend. Quote, where the run has them, its `reason`, the `criterion_verdict.diagnostics` entries of its raw summary, which say what could not be decided, and the rows § Result events' first query returns for outputs and conditions not decided. Finding the cause is Step 7C of the deployment overview |
| `criterion_verdict.pass_rate` is a number                                | The fraction of evaluable traces that met `criterion_verdict.expression`: passed / (passed + failed)                                                                                                                            | Continue to Step 4                                                                                                                                                                                                                                                                                                                                                                                        |

When the runs query returns as many rows as its `limit`, say the report covers the newest runs only and offer a shorter range; the metric query covers available points for the verified series within the requested range, subject to retention and publication gaps.

## Step 4: Present Results

For named traces, lead with each trace: its id and, for each configuration that scored it, each output's score or label with the judge's explanation and each condition's verdict against its `expression` (an undecided one gives its status and error type instead), then offer the run-level report below (each run's pass rate and the traces it read, sampled, and scored) rather than giving it. Where the prompt and response are, and the dataset offer, follow as the last paragraph of this step says.

Otherwise, lead with the newest run: when its window ended, how many traces it read, sampled, and scored, and the pass rate as "N of M evaluable traces met `<expression>`", naming the criteria and reporting unevaluable traces separately; add each condition with its `expression` and its pass and fail counts. Then the trend over the range: how many runs, and the lowest and highest pass rates with their window ends. When the summary lists several models, give each model's rate, since the blended rate can hide the model that dropped.

Then the lowest-scoring traces: for each, the trace id, the score, when it was served, the model, a failed condition, and the explanation; then the outputs and conditions not decided, by status and error type, which count the traces a scorer did not score. The prompt and response behind a trace id are in the endpoint's trace stream (`../../../data-discovery/cloudwatch-extraction/references/log-group-resolution.md` says where it is). If the user wants to act on what failed, offer to put the traces this report named into a dataset with their prompts, responses, and scores: that is Step 7F of the deployment overview, which takes the named traces by default and offers every trace that failed only as a counted choice.

Quote `expression`, counts, rates, and explanations as read. Do not add a judgement the records do not carry: a high pass rate is a high pass rate on the sampled traces, not an endorsement, and a low one is a reason to look at the traces, not a diagnosis.
