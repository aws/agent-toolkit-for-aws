# PromQL Query Patterns for DSQL Diagnostics

Reusable PromQL templates for diagnosing Aurora DSQL via `db.active_sessions.avg`. Replace `CLUSTER_ID` with the actual `@resource.aws.auroradsql.cluster_id` value.

**Important:** The `get_promql_label_values` tool requires a `match` parameter (series selector) to find DSQL metrics. Without it, queries may return empty results. Always include a match filter when discovering labels.

**Running the templates.** The calls below are CloudWatch MCP server tools. Without that server
(see Prerequisites in [workflow.md](workflow.md)), give the user the string inside `query='...'`
to run in [CloudWatch Query Studio](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-PromQL-QueryStudio.html)
(PromQL, Editor mode) with the time picker set to the `start`/`end` window, and ask them to paste
the table view. For discovery, run `{"db.active_sessions.avg"}` as a query and read the label set
on each returned series. CloudWatch commit and OCC metrics come from `aws cloudwatch get-metric-data`
(see [Commit analysis](#commit-analysis--volume-vs-conflicts)).

**`sum by` vs `avg by`.** These templates aggregate with `sum by`, which adds up every series in a
group; the AWS docs examples for load by wait event and top SQL use `avg by`, which returns the
mean per series. The workflow compares each group's share of total AAS, so use `sum by`
consistently across every period being compared.

## Table of Contents

1. [Discovery Queries](#discovery-queries)
2. [Instant Queries](#instant-queries)
3. [Range Queries](#range-queries)
4. [Temporal Comparison Patterns](#temporal-comparison-patterns)
5. [Diagnostic Scenarios](#diagnostic-scenarios) — including [Commit analysis](#commit-analysis--volume-vs-conflicts)

---

## Discovery Queries

> `get_promql_label_values` defaults to a window ending "now". For a paused, sporadic, or
> lightly-used cluster whose most recent data is older than that default, it returns an empty
> list even though the cluster and labels exist. When the data you care about is not recent,
> **also pass explicit `start`/`end` RFC 3339 timestamps** (as shown in the first template
> below) covering the period you intend to analyze — an empty result then means "no data in
> that window", not "no such cluster/label".

### List available clusters

```promql
get_promql_label_values(
  label_name="@resource.aws.auroradsql.cluster_id",
  match=["{__name__=\"db.active_sessions.avg\"}"],
  start="WINDOW_START", end="WINDOW_END"
)
```

### List wait events on a cluster

```promql
get_promql_label_values(
  label_name="db.wait.event",
  match=["{__name__=\"db.active_sessions.avg\", \"@resource.aws.auroradsql.cluster_id\"=\"CLUSTER_ID\"}"],
  start="WINDOW_START", end="WINDOW_END"
)
```

### List applications connecting

```promql
get_promql_label_values(
  label_name="application.name",
  match=["{__name__=\"db.active_sessions.avg\", \"@resource.aws.auroradsql.cluster_id\"=\"CLUSTER_ID\"}"],
  start="WINDOW_START", end="WINDOW_END"
)
```

### List IAM roles connecting

```promql
get_promql_label_values(
  label_name="aws.auroradsql.session.role.arn",
  match=["{__name__=\"db.active_sessions.avg\", \"@resource.aws.auroradsql.cluster_id\"=\"CLUSTER_ID\"}"],
  start="WINDOW_START", end="WINDOW_END"
)
```

---

## Instant Queries

These return the latest one-minute sample, evaluated at "now" — use them for the current state.
For a period, wrap the selector in `sum_over_time(...[WINDOW])`, divide by the window's minutes,
and pass `time` as the window's end. `topk` results come back unordered, so sort by value.

### Top 5 SQL averaged over an hour

```promql
execute_promql_query(
  query='topk(5, sum by ("db.query.normalized_text", "db.query.id")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}[1h])) / 60)',
  time="WINDOW_END"
)
```

### Total AAS

```promql
execute_promql_query(query='sum({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"})')
```

### AAS by wait event

```promql
execute_promql_query(query='sum by ("db.wait.event")({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"})')
```

### Top 5 SQL by AAS

```promql
execute_promql_query(query='topk(5, sum by ("db.query.normalized_text", "db.query.id")({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}))')
```

### Top 5 SQL for a specific wait event

```promql
execute_promql_query(query='topk(5, sum by ("db.query.normalized_text", "db.query.id")({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID", "db.wait.event"="WAIT_EVENT"}))')
```

### Top 5 IAM roles

```promql
execute_promql_query(query='topk(5, sum by ("aws.auroradsql.session.role.arn")({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}))')
```

### Top 5 applications

```promql
execute_promql_query(query='topk(5, sum by ("application.name")({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}))')
```

### AAS for a specific query ID

```promql
execute_promql_query(query='sum by ("db.wait.event")({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID", "db.query.id"="QUERY_ID"})')
```

### Cross-cluster comparison

```promql
execute_promql_query(query='sum by ("@resource.aws.auroradsql.cluster_id")({__name__="db.active_sessions.avg"})')
```

---

## Range Queries

**Step guidelines** (SHOULD, matching workflow.md): 60s (< 1h), 300s (1–6h), 900s (6–24h), 3600s (> 24h).

**MUST** wrap the selector in `sum_over_time(...[STEP])` and divide by the step's minutes —
`[1m]` for `step="60s"`, `[5m]` and `/ 5` for `step="300s"`. A plain selector repeats a series'
last sample for up to 5 minutes, overcounting sporadic queries and wait events, and at longer
steps reads only one minute per step.

`START_TIME`/`END_TIME` (and the `*_HOUR_START` placeholders below) **MUST** be concrete RFC 3339
timestamps — e.g. `2026-07-13T15:00:00Z` — not `NOW`-relative expressions, which the API rejects.
Compute the window first (e.g. `date -u -v-1H +%Y-%m-%dT%H:%M:%SZ`), then substitute.

### AAS by wait event over time

```promql
execute_promql_range_query(
  query='sum by ("db.wait.event")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}[1m]))',
  start="START_TIME", end="END_TIME", step="60s"
)
```

### Total AAS over time

```promql
execute_promql_range_query(
  query='sum(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}[1m]))',
  start="START_TIME", end="END_TIME", step="60s"
)
```

### Top SQL over time

```promql
execute_promql_range_query(
  query='topk(5, sum by ("db.query.normalized_text", "db.query.id")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}[5m])) / 5)',
  start="START_TIME", end="END_TIME", step="300s"
)
```

### Commit wait trend

```promql
execute_promql_range_query(
  query='sum(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID", "db.wait.event"="Commit"}[1m]))',
  start="START_TIME", end="END_TIME", step="60s"
)
```

---

## Temporal Comparison Patterns

### Current hour vs same hour yesterday vs same hour last week

```promql
# Current hour
execute_promql_range_query(
  query='sum by ("db.wait.event")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}[1m]))',
  start="CURRENT_HOUR_START", end="CURRENT_HOUR_END", step="60s"
)

# Same hour yesterday (24h ago)
execute_promql_range_query(
  query='sum by ("db.wait.event")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}[1m]))',
  start="YESTERDAY_HOUR_START", end="YESTERDAY_HOUR_END", step="60s"
)

# Same hour last week (168h ago)
execute_promql_range_query(
  query='sum by ("db.wait.event")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}[1m]))',
  start="LAST_WEEK_HOUR_START", end="LAST_WEEK_HOUR_END", step="60s"
)
```

### Deployment regression detection

```promql
# Compare wait event distribution before and after deploy
execute_promql_range_query(
  query='sum by ("db.wait.event")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}[1m]))',
  start="BEFORE_DEPLOY", end="AFTER_DEPLOY", step="60s"
)
```

---

## Diagnostic Scenarios

### Has the cluster's behavior changed?

Compare the wait event distribution across temporal baselines. Flag any wait event where
the proportion of total AAS changed by >30% vs either baseline.

### Which workload drives an anomaly?

```promql
execute_promql_query(
  query='sum by ("aws.auroradsql.session.role.arn", "db.wait.event")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"}[1h])) / 60',
  time="WINDOW_END"
)
```

### Commit analysis — volume vs conflicts

Use standard CloudWatch metrics alongside PromQL:

```
# PromQL: Commit wait AAS trend
execute_promql_range_query(
  query='sum(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID", "db.wait.event"="Commit"}[1m]))',
  start="START_TIME", end="END_TIME", step="60s"
)
```

```bash
# CW Metrics: TotalTransactions and OccConflicts (detect conflict rate vs volume)
# MUST use namespace "AWS/AuroraDSQL" (bare "AuroraDSQL" returns no data), Stat "Sum"
# (Average reports 1.0 per sample), and a start/end matching the AAS window under investigation.
aws cloudwatch get-metric-data --region REGION --start-time START_TIME --end-time END_TIME \
  --metric-data-queries '[{"Id":"tx","MetricStat":{"Metric":{"Namespace":"AWS/AuroraDSQL","MetricName":"TotalTransactions","Dimensions":[{"Name":"ClusterId","Value":"CLUSTER_ID"}]},"Period":60,"Stat":"Sum"}},{"Id":"occ","MetricStat":{"Metric":{"Namespace":"AWS/AuroraDSQL","MetricName":"OccConflicts","Dimensions":[{"Name":"ClusterId","Value":"CLUSTER_ID"}]},"Period":60,"Stat":"Sum"}}]'
```

With the CloudWatch MCP server, its `get_metric_data` tool takes the same values
(`namespace`, `metric_name`, `dimensions`, `statistic="Sum"`) and MUST get explicit
`start_time`/`end_time` — it otherwise defaults to the last 3 hours, which will not align with the
multi-day baselines this analysis compares.

### SequentialScanRead growth — identify query

Run once at the window's end and once at the baseline's end, then compare.

```promql
execute_promql_query(
  query='topk(5, sum by ("db.query.normalized_text", "db.query.id")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID", "db.wait.event"="SequentialScanRead"}[1h])) / 60)',
  time="WINDOW_END"
)
```

### Client-side bottleneck (idle in transaction)

```promql
execute_promql_query(
  query='sum by ("application.name", "aws.auroradsql.session.role.arn")(sum_over_time({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID", "db.wait.event"="ClientRead"}[1h])) / 60',
  time="WINDOW_END"
)
```

### Idle or sporadic cluster detection

```promql
# Look for gaps in the time series — missing timestamps indicate no active sessions.
# start/end MUST be concrete RFC 3339 timestamps (not NOW-relative); compute a trailing
# 24h window first, then substitute.
execute_promql_range_query(
  query='sum({__name__="db.active_sessions.avg", "@resource.aws.auroradsql.cluster_id"="CLUSTER_ID"})',
  start="WINDOW_START", end="WINDOW_END", step="300s"
)
```
