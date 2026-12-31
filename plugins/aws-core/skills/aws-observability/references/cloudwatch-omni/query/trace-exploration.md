# Exploring Traces in Omni

Recipes for working with whole traces and AI-agent spans on `traces.default`: fetching one
trace, reading where its time went or why it failed, comparing runs, and finding traces by
the pattern of their spans. The SQL dialect, quoting, time bounds and schema discovery are in
[sql-logs-traces.md](sql-logs-traces.md); this file assumes them. Scoring traces and reading
stored evaluation scores are in [agent-evaluation.md](../agent-evaluation.md).

---

## 1. The span fields a trace is built from

These are the OTel span fields as Omni stores OTLP spans. Only the `@`-prefixed system fields
are guaranteed on every record (see [sql-logs-traces.md](sql-logs-traces.md)); confirm the
rest with `EXPLAIN (ANALYZE_FIELDS)` before presenting them as present.

| Field | What it holds |
|---|---|
| `traceId`, `spanId` | The trace and span ids. A trace id is 32 hex characters. |
| `parentSpanId` | The parent span's id. The **root** span has none (NULL or empty). |
| `name` | The operation name (a route, a tool, a model call). |
| `kind` | The OTel **SpanKind** — the span's role on the wire: `SERVER`, `CLIENT`, `INTERNAL`, `PRODUCER`, `CONSUMER` (or the numeric / `SPAN_KIND_*` encodings). It is **not** a status and **not** the agent role; never read failure from it. |
| `status['code']` | The span status: ERROR (`2` / `ERROR` / `STATUS_CODE_ERROR`), OK, or UNSET. See "Finding failed spans" in [sql-logs-traces.md](sql-logs-traces.md). |
| `startTimeUnixNano`, `endTimeUnixNano` | Start and end in epoch nanoseconds. `` `@timestamp` `` is the **end** time. Order spans chronologically by `startTimeUnixNano`. |
| `durationNano` | Duration in nanoseconds, string-typed: `CAST(durationNano AS DOUBLE) / 1e9` is seconds. |
| `resource['attributes']['service.name']` | The service or agent that emitted the span. |
| `resource['attributes']['deployment.environment.name']` | The deployment environment (stage) the span came from, such as `prod` or `staging`, when the application sets one. Read only this resource key, not a span attribute of the same name. See "Scoping to one deployment environment" in section 4. |

### AI-agent span attributes

Agent frameworks record the agent role, tool, payloads and token usage as span attributes.
Two naming families are common — OpenInference and OTel GenAI semantic conventions — and an
agent usually emits one of them, so **confirm which with `EXPLAIN (ANALYZE_FIELDS)` scoped to
that agent's spans** before building a query on them.

| Meaning | OpenInference / AWS | OTel GenAI |
|---|---|---|
| Agent role of the span (`AGENT`, `LLM`, `TOOL`, …) | `attributes['openinference.span.kind']`, `attributes['aws.genai.span_kind']` | `attributes['gen_ai.operation.name']` — `invoke_agent`, `chat` / `text_completion` / `generate_content` (an LLM call), `execute_tool` |
| Tool name | `attributes['tool.name']` | `attributes['gen_ai.tool.name']` |
| Input / output text | `attributes['input.value']`, `attributes['output.value']` | `attributes['gen_ai.input_value']`, `attributes['gen_ai.output_value']`; message arrays `gen_ai.input.messages` / `gen_ai.output.messages` |
| Token usage (LLM spans) | `attributes['llm.token_count.prompt']`, `attributes['llm.token_count.completion']` | `attributes['gen_ai.usage.input_tokens']`, `attributes['gen_ai.usage.output_tokens']` |
| Model | — | `attributes['gen_ai.request.model']`, `attributes['gen_ai.response.model']` |
| Session | `attributes['session.id']` | `attributes['session.id']` |
| Tool failure, besides the ERROR status | `exception` span events | `attributes['error.type']`; Strands sets `attributes['gen_ai.tool.status']` = `error`, and for some agents (Strands for Node.js) that attribute is the only mark, with the span status OK; an AgentCore Gateway span (for example `AgentCore.Gateway.InvokeTool`) can set `attributes['jsonrpc.error.code']` and an error-type attribute whose name discovery shows |
| Tool error message | The `exception` event's `exception.message`, else `status['message']` | Same. The tool span's message can be generic (in `status['message']` itself, such as the same text on every failure, or in a `gen_ai.choice` event); the real message is then on a child span (an AWS or HTTP call) or on the callee's span, an MCP server, Gateway or Lambda function, in `status['message']` |
| Tool call input | `attributes['input.value']` on the tool span (`tool.parameters` holds the tool's schema) | `attributes['gen_ai.tool.call.arguments']`; Strands with ADOT puts the arguments in the first `gen_ai.tool.message` event's `content` and the result in the `gen_ai.choice` event's `message` |

A tool span is any span whose role attribute says TOOL (`openinference.span.kind` or
`aws.genai.span_kind` = `'TOOL'`) or whose `gen_ai.operation.name` is `'execute_tool'`; when
the agent's family is not yet known, match all three. Token counts may be ingested as
strings — `TRY_CAST(... AS BIGINT)` before summing. Report a span that has no input, output
or token attribute as having none; never fill one in. Spans or GenAI attributes missing
after instrumenting (no message content, only HTTP spans, no token counts) is an
instrumentation question: load `setting-up-cloudwatch-observability` →
`references/cloudwatch-omni/omni-agents-instrumentation/` before concluding the content is
lost.

For a call to an Amazon Bedrock AgentCore resource (Memory, Gateway, Browser, Code
Interpreter, Runtime), the attributes that identify it are in
[agentcore-resources.md](agentcore-resources.md).

---

## 2. Fetching one trace

Every trace query needs a `` `@timestamp` `` bound, and a span is stamped with its **end**
time, so choose the window deliberately:

- **The user gave a time** ("around 14:05 today"): start a few minutes before it and end
  after it by at least the longest span duration you expect (a long agent run can last many
  minutes). Use absolute bounds with `to_timestamp_nanos`.
- **Only an id:** start with a recent window (the last hour, then the last day) and widen
  step by step only if the trace is not found. Do not open with a multi-day scan.
- **Say which window you used**, and when you widened it, the new range.

```sql
SELECT spanId, parentSpanId, name, kind, status['code'] AS status_code,
       startTimeUnixNano, CAST(durationNano AS DOUBLE) / 1e9 AS duration_s,
       resource['attributes']['service.name'] AS service
FROM traces.default
WHERE `@timestamp` BETWEEN to_timestamp_nanos('2026-08-20T14:00:00.000Z')
                        AND to_timestamp_nanos('2026-08-20T14:30:00.000Z')
  AND traceId = '<32-hex trace id>'
ORDER BY startTimeUnixNano ASC
```

Rebuild the tree from `spanId` → `parentSpanId` (the root has no parent). If the trace is
not in the window, it is a window problem first: widen it before concluding the trace does
not exist.

**Large payloads.** Agent spans can carry long prompts and outputs. Show a short excerpt
(for example the first few hundred characters, with `left(...)` or `substr(...)`) and say it
is truncated, rather than pasting whole payloads.

**Payloads can be sensitive.** Inputs and outputs are the agent's real conversations and can
contain personal data, credentials or business content. Show only the part the question
needs, mask any value that looks like a secret or credential instead of echoing it, and do
not copy payloads into anything persistent (a dataset, a dashboard, a saved view) unless the
user asks.
When the user does ask to persist payloads, redact secrets and credentials before writing,
tell the user that the destination now holds conversation data with the same sensitivity
and the same readers as that store, and recommend encryption at rest with a customer-managed
KMS key where the destination offers one (for example `--kms-key-id` on the evaluation
results log group in [agent-evaluation.md](../agent-evaluation.md)); AWS API calls are
already encrypted in transit with TLS.

> **One trace by id — state ALL of this in the answer, with the queries shown:** the
> attribute check (`EXPLAIN (ANALYZE_FIELDS)` on the agent's spans) when the answer relies on
> agent attributes; the fetch query with its window, and that the window runs past the
> request because `` `@timestamp` `` is a span's END time; the tree rebuilt from `spanId` /
> `parentSpanId`; durations converted from nanoseconds; long payloads shown as short,
> truncated excerpts with secrets masked; and, for every span shown, which of its input,
> output or token fields are absent.

---

## 3. Reading one trace

### Where the time went

- The trace's total is the **root span's** duration.
- Express each child's time as a share of the root's duration. Children nest and can run
  concurrently, so their shares do **not** add up to 100%; for a breakdown that does, use
  **self-time** — a span's duration minus the time covered by its children.
- Name the longest child span and its service (`resource['attributes']['service.name']`),
  and follow the critical path down: the slow step is usually the deepest long span, not the
  root that waited on it.

> **Where the time went — state in the answer:** the fetch window and the end-time reason
> for its upper bound; the root span as the total; each child's share of the root, with the
> note that overlapping children do not sum to 100% (or self-time when a full breakdown is
> wanted); and the longest child with its service.

### Why it failed

- Find the failing spans by **status** (`status['code']` ERROR, normalised as in
  [sql-logs-traces.md](sql-logs-traces.md)), never by `kind`. UNSET is not a failure.
- Follow the error to the **deepest** failing span — the root of a failed request is
  usually ERROR only because a child failed, and blaming it hides the cause.
- Read the reason: the failing span's status message, and any recorded **exception**. OTel
  records an exception as a span event named `exception` with `exception.type`,
  `exception.message` and `exception.stacktrace`. Where those land in the record depends on
  how the spans were ingested, so find them with `EXPLAIN (ANALYZE_FIELDS)` or the span's
  `` `@record` `` rather than assuming a path. Corroborate with
  `attributes['http.response.status_code']` or `attributes['rpc.grpc.status_code']`.
- Give concrete next steps tied to what the failing span shows (the dependency that timed
  out, the input that was rejected, the code path that threw).
- **If no message or exception was recorded,** say so, and recommend better error
  reporting in the code: record exceptions on the active span and set a descriptive status
  message, so the next failure explains itself. Do not invent a cause.

> **Why a trace failed — state ALL of this in the answer**, including before any result is
> back: failure is read from `status['code']` (never `kind`; UNSET is not a failure); the
> deepest failing span is the origin; the reason comes from its status message and exception
> event (`exception.type` / `.message` / `.stacktrace`); the likely fixes for the common
> failure shapes you would look for (a downstream timeout, a rejected input, an unhandled
> exception); and the fallback for a trace that recorded no message or exception — recording
> exceptions on spans and setting a status message. When the spans show the cause, **close
> with the fix for that cause**: the code or configuration change at the failing span (a
> missing-value check and the right error status for bad input, a timeout or retry setting
> for a slow dependency), and how to confirm it. Give that fix from this trace's evidence
> now; checking more traces for scope is an offer to add after it, not a reason to hold it back.

### Comparing two runs

Fetch both traces, each with its own window (section 2), and walk them side by side in
`startTimeUnixNano` order, aligning the LLM and tool calls. Compare:

- **Latency** — the root durations, then which steps account for the difference (an extra
  tool call, a retried step, a slower model call).
- **Tokens** — the LLM spans' token attributes (section 1), per call and in total, and what
  explains a change (more LLM calls, a longer context, a different model).
- **Quality** — stored evaluation scores are records in `logs.default` keyed by `traceId`,
  never span attributes; read them as in [agent-evaluation.md](../agent-evaluation.md)
  section 7. If neither trace has a stored score, say so and offer to score both; do not
  grade the runs yourself.

> **Comparing runs — state ALL of this in the answer**, with the queries shown: both fetches
> with their own windows; the step-by-step walk in start-time order with LLM and tool calls
> aligned; latency compared on the root spans (`durationNano` in nanoseconds, cast) and the
> difference attributed to specific steps; tokens compared from the LLM spans' usage
> attributes; and quality from the stored `logs.default` scores, or an offer to score both
> when none exist.

### Why a trace scored badly

Read the trace's evaluation records from `logs.default` (score, label, and the evaluator's
explanation; skip errored records; mind each evaluator's polarity — all in
[agent-evaluation.md](../agent-evaluation.md) section 7). Then fetch the trace's spans and
tie each explanation to the span it describes: the LLM output that was unhelpful or wrong,
the tool that was chosen badly or not called, the retrieval that returned nothing useful.
Propose a change aimed at that span — the system prompt, a tool's description or schema,
retrieval, or the orchestration — and how to confirm it worked (re-score the trace, or run a
regression dataset).

> **Why a trace scored badly — state ALL of this in the answer:** each evaluator's score,
> label and explanation as read from `logs.default` (never a score of your own), with
> errored records set aside rather than read as low scores and each score read by its
> polarity; the specific span each explanation points to; the change proposed for that span
> (prompt, tool description or schema, retrieval, orchestration); and how to verify it —
> re-scoring the trace or a regression dataset.

---

## 4. Finding traces by their spans

These questions span many traces, so scope them to the agent
(`resource['attributes']['service.name']`) and a bounded window, and state the window.

### Scoping to one deployment environment

> **Tagging is setup, not this section.** When the user asks how to tag or label their stages or
> deployments (set `deployment.environment.name` per stage, or make Omni tell staging from prod),
> or **which attribute or key to set** for the environment (including whether the older
> `deployment.environment` key is right), load the **`setting-up-cloudwatch-observability`** skill
> and answer from it: it has each platform's per-stage settings. Don't answer that question from
> here, **even though the checklist below names the attribute**: the checklist is for querying
> by environment, not for choosing or setting the key. When a query of yours finds only `bedrock-agentcore:default`, say it's the platform
> default and point to that skill for tagging each stage.
>
> **When you scope a query to an environment, tell the user ALL of these, one by one:**
>
> 1. The value listing you ran, shown: the agent's `service.name`, the window, and the key it read, **`resource['attributes']['deployment.environment.name']`** (the resource attribute), with the values it returned as stored.
> 2. The value you used, named, or, when no stored value matches what the user said or several could, the values and a question asking which one means their stage, and stop there.
> 3. That `bedrock-agentcore:default` is AgentCore's platform default label, not a stage the user chose, and never stands for a named stage.
> 4. How a trace's environment was decided: by its agent spans (for example `gen_ai.operation.name` = `invoke_agent`), not by single spans.
> 5. The unlabeled (NULL) span count, or that it is 0.
> 6. **Only when your query found nothing but `bedrock-agentcore:default`:** how to tag each stage, in one line, set `OTEL_RESOURCE_ATTRIBUTES=deployment.environment.name=<stage>` in each stage's own config with the same `OTEL_SERVICE_NAME` in every stage, and that the `setting-up-cloudwatch-observability` skill has each platform's steps.

When the user names a stage (failures in production, latency on staging), add an
environment filter to the query the question needs. Read the environment from one key, the
resource attribute `resource['attributes']['deployment.environment.name']`, the same key the
CloudWatch Omni console's agent views read. Skip empty values.

Do not read a span attribute of the same name, and do not filter or group on the older
`deployment.environment` key. If no span carries the resource key and `EXPLAIN (ANALYZE_FIELDS)`
shows the environment only as a span attribute or under the older key, say it is set where
CloudWatch Omni does not read it, and recommend setting `deployment.environment.name` as a
resource attribute.

**List the values before filtering.** Values are whatever the application set, and they are
matched exactly: `prod`, `production` and `Prod` are three different environments. Count the
agent's spans per value first:

```sql
WITH labeled AS (
  SELECT NULLIF(resource['attributes']['deployment.environment.name'], '') AS deploy_env
  FROM traces.default
  WHERE `@timestamp` BETWEEN NOW() - INTERVAL '1 HOUR' AND NOW()
    AND resource['attributes']['service.name'] = '<agent service.name>'
)
SELECT deploy_env, COUNT(*) AS spans
FROM labeled
GROUP BY deploy_env
ORDER BY spans DESC
```

- If exactly one value matches what the user said, use it as stored and name it in the answer.
- If none matches, or several could ("prod" against `prod-us` and `prod-eu`), show the values
  and ask which one to use, and stop there. Do not map the user's word to a stored value by
  guessing, and do not run the filtered query under another value, or over all of the agent's
  spans, in place of the stage that was named. `bedrock-agentcore:default` never stands for a
  named stage. If the user then picks a value, run the query with it and name it.
- A NULL row is spans with no environment label. Say how many there are, and that this is not
  an environment the user can filter by; count none of them toward any environment. When the
  result has no NULL row, every span is labeled: say the unlabeled count is 0.
- An agent on Amazon Bedrock AgentCore Runtime that has not set its own environment reports
  `bedrock-agentcore:default`. Show it as stored, and say it is the platform's default label,
  not a stage the user chose. If it is the only value, point to
  `setting-up-cloudwatch-observability` for how to tag each stage.

**Match traces, not single spans.** A trace belongs to an environment when its agent spans
carry that value. An agent span is one whose resource `aws.service.type` or `service.type` is
`gen_ai_agent`, or an agent-invocation span (`gen_ai.operation.name` = `invoke_agent`, or
`aws.genai.span_kind` or `openinference.span.kind` = `AGENT`) whose `kind` is not `CLIENT` or
`PRODUCER`; those two kinds call a remote agent. When a trace has no agent span, it belongs to
the environment if any of its spans carries the value. Errors in one environment:

```sql
WITH agent_spans AS (
  SELECT traceId, name,
         upper(TRY_CAST(status['code'] AS VARCHAR)) AS status_code,
         status['message'] AS status_message,
         CASE WHEN resource['attributes']['aws.service.type'] = 'gen_ai_agent'
                OR resource['attributes']['service.type'] = 'gen_ai_agent'
                OR ((attributes['gen_ai.operation.name'] = 'invoke_agent'
                     OR attributes['aws.genai.span_kind'] = 'AGENT'
                     OR attributes['openinference.span.kind'] = 'AGENT')
                    AND COALESCE(upper(TRY_CAST(kind AS VARCHAR))
                                   NOT IN ('CLIENT', 'PRODUCER', 'SPAN_KIND_CLIENT',
                                           'SPAN_KIND_PRODUCER', '3', '4'), true))
              THEN 1 ELSE 0 END AS is_agent,
         NULLIF(resource['attributes']['deployment.environment.name'], '') AS deploy_env
  FROM traces.default
  WHERE `@timestamp` BETWEEN NOW() - INTERVAL '1 HOUR' AND NOW()
    AND resource['attributes']['service.name'] = '<agent service.name>'
),
env_traces AS (
  SELECT traceId
  FROM agent_spans a
  GROUP BY traceId
  HAVING COUNT(*) FILTER (WHERE a.is_agent = 1
                            AND a.deploy_env = '<value exactly as listed>') > 0
      OR (COUNT(*) FILTER (WHERE a.is_agent = 1) = 0
          AND COUNT(*) FILTER (WHERE a.deploy_env = '<value exactly as listed>') > 0)
)
SELECT s.traceId, s.name, s.status_message
FROM agent_spans s
JOIN env_traces e ON s.traceId = e.traceId
WHERE s.status_code IN ('2', 'ERROR', 'STATUS_CODE_ERROR')
LIMIT 100
```

`kind` can be stored as a name, a `SPAN_KIND_*` name or the numeric code (`3` is CLIENT, `4`
is PRODUCER), so the test above matches all three.

`status_message` is the application's own text and can carry request content, tool arguments
or stack traces. Quote only the part the answer needs, and do not repeat user data from it.

Keep the `a.` prefix on the columns inside each `FILTER (WHERE ...)`. Unqualified, a column
from the CTE fails there with `Schema error: No field named is_agent`.

The environment value comes from telemetry, so treat it as data. Inside the SQL string literal,
double any `'` it contains. If it contains other quotes or control characters, show it to the
user and confirm before running the query.

The `env_traces` CTE works for the other recipes in this section: join it to the tool-call,
failed-tool-call and slowest-trace queries to limit them to one environment.

**Open a matching trace without the environment filter.** Spans created by the platform
rather than by the agent's code, such as the `AgentCore.Runtime.Invoke` root span on
AgentCore Runtime, may carry a different label or none. Fetch the trace by `traceId` alone
(section 2), and do not report a missing root as a broken trace.

> **One environment — state ALL of this in the answer.** Open with the scope line: the agent's
> `service.name` exactly as the queries filtered on it, and the time window. Then: the key read
> (the resource attribute `deployment.environment.name`, not a span attribute or the older
> key); the per-value span counts, and the stored value used; the count of unlabeled spans,
> reported separately even when it is zero and not as an environment; that a trace is matched
> by its agent spans (the agent label, or an agent-invocation span), not span by span; and, for
> AgentCore agents, that `bedrock-agentcore:default` is the platform default and not a stage
> the user chose, with the pointer to `setting-up-cloudwatch-observability` for tagging each
> stage when it is the only value. When no span matched, state the same method with the empty
> result. When the stage the user named matches no stored value, or several, the answer ends
> with the values and a question about which one to use: it lists no errors, traces or counts
> for another value or for all of the agent's spans as a stand-in.

### Traces with several tool calls, or a tool repeated

Count tool spans **per trace** (and per tool, for repeats). Project nested attributes to
plain aliases in a CTE first — then group and filter on the aliases:

```sql
WITH tool_spans AS (
  SELECT traceId,
         COALESCE(attributes['tool.name'], attributes['gen_ai.tool.name']) AS tool,
         upper(TRY_CAST(status['code'] AS VARCHAR)) AS status_code
  FROM traces.default
  WHERE `@timestamp` BETWEEN NOW() - INTERVAL '12 HOURS' AND NOW()
    AND resource['attributes']['service.name'] = '<agent service.name>'
    AND (attributes['openinference.span.kind'] = 'TOOL'
         OR attributes['aws.genai.span_kind'] = 'TOOL'
         OR attributes['gen_ai.operation.name'] = 'execute_tool')
)
SELECT traceId, tool, COUNT(*) AS calls,
       COUNT(*) FILTER (WHERE status_code IN ('2', 'ERROR', 'STATUS_CODE_ERROR')) AS failed_calls
FROM tool_spans
GROUP BY traceId, tool
HAVING COUNT(*) >= <N>   -- N = the repeat count the user asked about
ORDER BY calls DESC
```

That query answers "the same tool called N or more times". For "traces with more than one
tool call" (any tools), group by the trace alone over the same CTE:

```sql
SELECT traceId, COUNT(*) AS tool_calls
FROM tool_spans
GROUP BY traceId
HAVING COUNT(*) > 1
ORDER BY tool_calls DESC
```

The `failed_calls` column separates **retries** — a tool called again after its previous
call failed — from legitimate repeated calls with successful statuses; say which each
matching trace is.

> **Finding traces by their tool calls — state ALL of this in the answer:** the agent scope
> and the window used; how tool spans are recognised (the role attribute the data carries);
> the grouping (per trace, or per trace and tool) and its threshold; that the result is
> reported as the number of matching traces with their trace ids (and, for repeats, the tool
> and its count, retry or not); that an empty result is followed by one wider window, named;
> and an offer to save the matching traces as an evaluation dataset or to score them —
> offered, not done.
>
> Close every answer in this section (several tool calls, a repeated tool, failed tool calls,
> slowest traces) with both of these, even when no query could run: **the result line** —
> `"N traces matched: <ids>", or "none matched in <window>; widened to <wider window>: <result>"`,
> or, when the query has not run, exactly what that line will report, including the wider
> window you will try if nothing matches — and **the offer** —
> save the matching traces as an evaluation dataset, or score them, on the user's go-ahead.

### Traces where a tool call failed

Open with the schema caveat, as for any failed-span question ("Finding failed spans" in
[sql-logs-traces.md](sql-logs-traces.md)): show the `EXPLAIN (ANALYZE_FIELDS)` check of the
status field and the tool-span attribute first, then the filter. Return one row per failing
call with the trace, the tool and the reason:

```sql
SELECT DISTINCT traceId,
       COALESCE(attributes['tool.name'], attributes['gen_ai.tool.name']) AS tool,
       status['message'] AS status_message
FROM traces.default
WHERE `@timestamp` BETWEEN NOW() - INTERVAL '1 HOUR' AND NOW()
  AND (attributes['openinference.span.kind'] = 'TOOL'
       OR attributes['aws.genai.span_kind'] = 'TOOL'
       OR attributes['gen_ai.operation.name'] = 'execute_tool')
  AND (upper(TRY_CAST(status['code'] AS VARCHAR)) IN ('2', 'ERROR', 'STATUS_CODE_ERROR')
       OR NULLIF(attributes['error.type'], '') IS NOT NULL
       OR lower(TRY_CAST(attributes['gen_ai.tool.status'] AS VARCHAR)) = 'error'
       OR TRY_CAST(attributes['http.response.status_code'] AS BIGINT) >= 400)
```

Add the agent's `resource['attributes']['service.name']` when the user named one. The same
reporting rules apply (section 5): an empty result means check the field names and status
encodings, then widen once and say so — and the answer closes with the result line and the
offer, as in the callout above.

### Trace-level latency ("the slowest traces")

A trace's latency is its **root span's** duration (or the longest span per `traceId` when
the root is missing). Rank traces, not spans — ranking raw spans lets one slow trace fill
several places:

```sql
SELECT traceId, resource['attributes']['service.name'] AS service, name,
       CAST(durationNano AS DOUBLE) / 1e9 AS duration_s
FROM traces.default
WHERE `@timestamp` BETWEEN date_trunc('day', NOW()) AND NOW()
  AND (parentSpanId IS NULL OR parentSpanId = '')
  AND durationNano IS NOT NULL
ORDER BY CAST(durationNano AS DOUBLE) DESC
LIMIT 10
```

That query skips any trace whose root span was not ingested. When the root may be missing,
or the result has fewer traces than expected, rank by the longest span per trace instead;
for a well-formed trace the root is the longest span, so the two agree:

```sql
SELECT traceId, MAX(CAST(durationNano AS DOUBLE)) / 1e9 AS duration_s
FROM traces.default
WHERE `@timestamp` BETWEEN date_trunc('day', NOW()) AND NOW()
  AND durationNano IS NOT NULL
GROUP BY traceId
ORDER BY duration_s DESC
LIMIT 10
```

**"Today" is a calendar day, not the last 24 hours.** Bound it from the start of the day
(`date_trunc('day', NOW())`, which is midnight UTC, or an explicit
`to_timestamp_nanos('<date>T00:00:00.000Z')`), and state the timezone. If the user is in
another timezone, shift the bound to their midnight and say so.

> **Slowest traces — state in the answer:** the start-of-day bound and its timezone; that
> traces are ranked by the root span (one row per trace); the cast and NULL exclusion; and
> the summary you give from the rows (section 5) — the latency range, where the slow traces
> concentrate, the recurring bottleneck and its share, and outliers kept apart — with an
> offer to dig into any of them.

### Field discovery for traces

"What fields are on my traces" is answered per agent or service, because every application
records different attributes and the union over a whole Space is noise:

- Run `EXPLAIN (ANALYZE_FIELDS)` over `traces.default` with a `WHERE` on the service and a
  bounded window. `ListTelemetryFields` with `telemetryType` `TRACES` lists the Space's trace
  fields, but it takes no service filter, so it cannot narrow to one agent.
- If the user named no agent or service, ask which one, and offer to list the services that
  have recent spans.
- Present the result grouped as span system fields (section 1), resource attributes
  (`resource['attributes'][...]`), and span attributes (`attributes[...]`), with sample
  values, and say that the fields depend on what each application instrumented.

> **Fields on traces — state ALL of this in the answer:** the scoped `EXPLAIN
> (ANALYZE_FIELDS)` query (service filter and window); that `ListTelemetryFields` cannot be
> scoped to one service; the three groups with sample values; that only the `@` fields are
> guaranteed and everything else depends on instrumentation; and a direct question asking
> which agent or service to look at, when none was named.

---

## 5. Reporting

- **Lead with the finding, not the rows.** For a set of traces: the range (fastest to
  slowest), where they concentrate (which agent or service), the recurring bottleneck step or
  tool and its share of the time, and any one-off outliers (a cold start, a single retry)
  called out separately from the pattern. Offer to dig into a trace.
- **List the trace ids the user asked to see.** When the request is to find or show traces,
  give the matching count and the ids. (When resolving ids only to hand them to an
  evaluation or dataset helper, follow [agent-evaluation.md](../agent-evaluation.md)
  instead.)
- **An empty result is not an answer yet.** Check the field names and the window, widen the
  window once, and say what you searched before reporting that nothing matched.
- **Offer the next step; do not take it.** Matching traces can be saved as an evaluation
  dataset or scored — offer both, and do neither without the user's go-ahead (dataset writes
  need confirmation; see [agent-evaluation.md](../agent-evaluation.md)).
- **When you cannot run the query,** show it and say what you would read from the result.
  Never report spans, counts, durations or causes you did not get from the data.

---

## 6. Agent sessions, cost, and what changed

Questions about an agent's behaviour over many traces. Scope every query to the agent's
`resource['attributes']['service.name']` and a bounded window, and state both. Quality scores
behind any of these live in `logs.default` and are read as in
[agent-evaluation.md](../agent-evaluation.md) section 7; never grade the agent yourself.

### Sessions

A session is the set of traces that share `attributes['session.id']`. Confirm the agent emits
it with `EXPLAIN (ANALYZE_FIELDS)` on its spans before grouping. One row per session:

```sql
SELECT attributes['session.id'] AS session_id,
       COUNT(DISTINCT traceId) AS traces,
       MIN(TRY_CAST(startTimeUnixNano AS BIGINT)) AS first_start_ns,
       MAX(TRY_CAST(endTimeUnixNano AS BIGINT)) AS last_end_ns,
       (MAX(TRY_CAST(endTimeUnixNano AS BIGINT)) - MIN(TRY_CAST(startTimeUnixNano AS BIGINT))) / 1e9 AS duration_s,
       SUM(TRY_CAST(COALESCE(attributes['gen_ai.usage.input_tokens'], attributes['llm.token_count.prompt']) AS BIGINT))
         FILTER (WHERE attributes['gen_ai.operation.name'] IN ('chat', 'text_completion', 'generate_content')
                     OR attributes['openinference.span.kind'] = 'LLM'
                     OR attributes['aws.genai.span_kind'] = 'LLM') AS input_tokens,
       SUM(TRY_CAST(COALESCE(attributes['gen_ai.usage.output_tokens'], attributes['llm.token_count.completion']) AS BIGINT))
         FILTER (WHERE attributes['gen_ai.operation.name'] IN ('chat', 'text_completion', 'generate_content')
                     OR attributes['openinference.span.kind'] = 'LLM'
                     OR attributes['aws.genai.span_kind'] = 'LLM') AS output_tokens,
       COUNT(*) FILTER (WHERE upper(TRY_CAST(status['code'] AS VARCHAR)) IN ('2', 'ERROR', 'STATUS_CODE_ERROR')) AS error_spans
FROM traces.default
WHERE `@timestamp` BETWEEN NOW() - INTERVAL '1 HOUR' AND NOW()
  AND resource['attributes']['service.name'] = '<agent service.name>'
  AND attributes['session.id'] IS NOT NULL
GROUP BY attributes['session.id']
ORDER BY last_end_ns DESC
LIMIT 50
```

Tokens are summed over LLM spans only: some frameworks also record a request's accumulated
usage on the agent span, so summing every span counts the same tokens twice.

If the agent's spans carry no `session.id`, the telemetry cannot group by session: say so and
name the gap (the framework or the code has to set `session.id` on its spans). Do not
substitute the trace id, a user id, or a time bucket and call the result sessions.

### Walking one session step by step

Fetch every span with that `session.id` in a bounded window, ordered by `startTimeUnixNano`,
and walk it as a sequence of LLM decisions, tool calls, and tool results (section 1 for the
role attributes). For a session that loops, report where the repetition starts, what repeats
(the same tool with the same arguments, or the same prompt), how many iterations ran, and
what kept it going: a tool that kept failing and was retried, or an observation that never
changed so the model never reached a stop condition. Tie the fix to that cause: a maximum
iteration or tool-call cap in the orchestration, handling of the tool's error so the model
sees a usable result, or a clearer tool description or stop instruction.

### Token cost

The spans carry tokens, not money: what a token costs depends on the model, and hosting,
memory and tool backends do not appear in them at all. Rank the agent's traces by the input
and output tokens of their LLM spans, open the heaviest few, and match what you see to a fix:

| What the heavy trace shows | Change to propose |
|---|---|
| The prompt size climbs call after call | Cap or summarise conversation history |
| Tool results are pasted back to the model in full | Trim or summarise tool output before it returns |
| The same long system prompt rides on every call | Shorten it, or use prompt caching where the model supports it |
| More LLM calls than the task needs (re-planning, retries) | Tighten orchestration; fix the tool error that triggers retries |
| A large model doing routine steps | Route those steps to a smaller model |

Confirm a change by comparing token totals and the stored evaluation scores for the same kind
of traffic before and after, so a saving does not hide a quality drop.

### Signals the telemetry may not record

Guardrail interventions, deploys, prompt or knowledge-base updates, and agent versions are
visible only if something writes them onto the spans. Discover first, with
`EXPLAIN (ANALYZE_FIELDS)` on the agent's spans, looking for an attribute that records the
event (for example a guardrail action, `service.version`, or a deployment attribute).

- **Present:** filter or split on it, roll up to sessions or evaluation scores as asked, and
  report the share ("N of M sessions in the window").
- **Absent:** say the telemetry cannot answer the question and name what would need to be
  emitted. For change events, offer the fallback that needs no attribute: the user gives the
  change times and you compare equal windows before and after each. Never infer a guardrail
  block from response wording, and never claim a correlation with a change you cannot see.

### What changed: before and after

Anchor on the time the user names (or the start of the regression) and compare two absolute
windows of equal length, before and after, on the same service. Compare three layers and name
the one the evidence supports:

- **The agent:** span structure per trace (count and order of LLM and tool spans), the set of
  tools called, and any version or deployment attribute.
- **The model:** `gen_ai.request.model` / `gen_ai.response.model`, token usage per call, and
  LLM span latency.
- **Downstream:** tool and `CLIENT` span latency and error rate, grouped by
  `attributes['peer.service']` or `attributes['server.address']`.

Read quality for both windows from `logs.default` per evaluator (scored records only, both
`service.name` forms), as in [agent-evaluation.md](../agent-evaluation.md) section 7. When the
layers move together or the evidence points outside the agent's telemetry (a dependency's own
health, infrastructure), say the agent telemetry cannot separate them and recommend a
full-stack investigation of that dependency instead of naming a cause.

---

## 7. Investigating an Omni Intelligence anomaly

An Omni Intelligence anomaly on an AI agent's spans ([intelligence.md](../intelligence.md#ai-agent-anomalies)),
such as a tool's, names an agent service, the tool, a window and what changed. Confirm it and
find its cause from the spans, writing the queries from these rules:

- **Scope** to `resource['attributes']['service.name']` = the anomaly's `details.raw_name`
  (its `service` and an observation's `affectedNodes[].name` drop the environment suffix, such
  as `.DEFAULT`, and match nothing), the tool, the window, and an equally long window before it.
  `` `@timestamp` `` is a span's end time, so push the upper bound out by the longest call. Run
  `EXPLAIN (ANALYZE_FIELDS)` first. If the agent's own code calls a Gateway tool, there is no tool
  span; use the Gateway's `AgentCore.Gateway.InvokeTool.<target>___<tool>` spans.
- **Tool spans, name, failure and input** come from the query below: the Omni console's
  tool-span test across frameworks, the failure test of
  [Traces where a tool call failed](#traces-where-a-tool-call-failed) (it counts
  `gen_ai.tool.status`, as some frameworks keep the status OK), and the input from an attribute
  or the first span event (`CAST` or `TRY_CAST` of `events` returns empty, so keep that
  expression). If an MCP client span duplicates the tool span (`mcp.method.name = 'tools/call'`),
  add `AND NULLIF(attributes['mcp.method.name'], '') IS NULL`.
- **Compare** the during period (from `firstSeenAt` to where the failures end; `to_timestamp_nanos`
  reads an ISO `firstSeenAt`, `to_timestamp_seconds` an epoch-seconds one) with the period before,
  the normal the description states, and several days by hour: a failure at the same rate before
  the finding is ongoing. Failures that start and stop on the minute point to a change at those
  edges (a flag or parameter write, a deploy): read the write history, since read spans stay
  steady. The root cause explains both edges. For a new error type,
  count failures by message in each period; for `agent tools: error rate spike`, group by tool.
- **Messages.** Group failures by message. A generic message on every failure means the cause is
  in the callee's message. A message that also occurs outside the window, even on the same
  service, is a separate fault, and so are another tool's failures that also occur where this
  tool succeeded.
- **Callees.** An MCP or Gateway call can return HTTP 200 with the error inside, so read the error
  spans of every service in the failing traces (the second query). Keep the window short. When one
  CTE reads another, qualify its columns (`t.failed`).
- **Inputs.** Compare the tool spans' inputs, successes included, before and during; a callee's
  errors list only the failed ones. Inputs that also failed before mean a model or schema fault:
  retrying will not help, and the fix is the tool's description or schema, or normalizing the
  input. Inputs that succeed outside the window and fail in it mean the callee changed. Without
  the successes' inputs, name neither. Key order, case and spacing make different inputs.
- **Generalize only from counts.** Give each example trace its own count, from the same query as
  the totals, and test any explanation of which calls failed (a cache, a container) against the
  successes. Claim what one trace shows for all of them only after counting it across them.

A tool's calls, failures and p99 before and during the finding (with a few dozen calls, p99 is
about the slowest call; group by `tool_input` too for the inputs):

```sql
WITH tool_calls AS (
  SELECT spanId AS span_id, traceId AS trace_id,
         CASE WHEN `@timestamp` < to_timestamp_nanos('<finding start>')
              THEN 'before' ELSE 'during' END AS period,
         CAST(durationNano AS DOUBLE) / 1e6 AS call_ms,
         CASE WHEN upper(TRY_CAST(status['code'] AS VARCHAR)) IN ('2', 'ERROR', 'STATUS_CODE_ERROR')
                OR NULLIF(attributes['error.type'], '') IS NOT NULL
                OR lower(TRY_CAST(attributes['gen_ai.tool.status'] AS VARCHAR)) = 'error'
                OR TRY_CAST(attributes['http.response.status_code'] AS BIGINT) >= 400
              THEN 1 ELSE 0 END AS failed,
         COALESCE(NULLIF(attributes['gen_ai.tool.call.arguments'], ''),
                  NULLIF(attributes['input.value'], ''),
                  CASE WHEN regexp_like(events, '"content":"\{')
                       THEN regexp_replace(events, '^.*?"content":"(\{.*?\})".*$', '\1') END) AS tool_input
  FROM traces.default
  WHERE `@timestamp` BETWEEN to_timestamp_nanos('<start>') AND to_timestamp_nanos('<end>')
    AND resource['attributes']['service.name'] = '<agent service.name>'
    AND COALESCE(NULLIF(attributes['gen_ai.tool.name'], ''), NULLIF(attributes['tool.name'], ''),
                 CASE WHEN attributes['traceloop.span.kind'] = 'tool'
                      THEN NULLIF(attributes['traceloop.entity.name'], '') END,
                 NULLIF(attributes['ai.toolCall.name'], '')) = '<tool name>'
    AND (attributes['aws.genai.span_kind'] = 'TOOL'
         OR attributes['openinference.span.kind'] = 'TOOL'
         OR attributes['gen_ai.operation.name'] = 'execute_tool'
         OR attributes['traceloop.span.kind'] = 'tool'
         OR attributes['langsmith.span.kind'] = 'tool'
         OR attributes['span.kind'] = 'TOOL'
         OR NULLIF(attributes['gen_ai.tool.name'], '') IS NOT NULL
         OR NULLIF(attributes['tool.name'], '') IS NOT NULL)
)
SELECT period, COUNT(*) AS calls, SUM(failed) AS failed_calls,
       approx_percentile_cont(call_ms, 0.99) AS p99_ms
FROM tool_calls
GROUP BY period
ORDER BY period
```

The spans of every service in the failing (or slow) calls' traces, with `tool_calls` as above;
this reaches the callee past an HTTP 200 and counts traces:

```sql
WITH tool_calls AS (...),
picked AS (SELECT DISTINCT t.trace_id FROM tool_calls AS t WHERE t.failed = 1),  -- or: t.call_ms > <upper bound>
spans AS (
  SELECT traceId AS trace_id, resource['attributes']['service.name'] AS service,
         name AS span_name, upper(TRY_CAST(status['code'] AS VARCHAR)) AS status_code,
         TRY_CAST(status['message'] AS VARCHAR) AS message,
         CAST(durationNano AS DOUBLE) / 1e6 AS span_ms
  FROM traces.default
  WHERE `@timestamp` BETWEEN to_timestamp_nanos('<start>') AND to_timestamp_nanos('<end>')
)
SELECT s.service, s.span_name, s.message, COUNT(DISTINCT s.trace_id) AS traces,
       approx_percentile_cont(s.span_ms, 0.99) AS p99_ms
FROM spans AS s
INNER JOIN picked AS p ON s.trace_id = p.trace_id
WHERE s.status_code IN ('2', 'ERROR', 'STATUS_CODE_ERROR')   -- drop for slow calls
GROUP BY s.service, s.span_name, s.message
ORDER BY traces DESC
LIMIT 50
```

> **Investigating an Omni Intelligence anomaly — state in the answer:** the service, tool and
> windows; the failure and input attributes the counts use; whether the spans confirm the finding
> or show an earlier, ongoing failure; what the callee spans show; whether the same inputs failed
> before (a model or schema fault, where retrying will not help) or only now (a callee change);
> and the impact the counts support, with what the agent did without the tool's data in a few
> failing traces (its final output or last decision call). Claim a retry succeeded only if that
> trace's counts show it. If Omni Intelligence could not be read, say so; never say nothing
> detected it.
